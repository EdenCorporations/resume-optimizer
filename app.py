"""Resume Optimizer: Flask application.

The server keeps no resumes. Each stage endpoint takes the text it needs, and
the browser holds the file, the results and the history.
"""

from __future__ import annotations

import io
import json
import logging
import re
import secrets
from dataclasses import dataclass
from functools import wraps
from typing import Callable

import httpx
from flask import Flask, current_app, jsonify, render_template, request, send_file
from werkzeug.exceptions import HTTPException

from config import Settings
from src import ats, documents, exports, models, research, stages
from src.documents import MIME, DocumentError
from src.donations import KEY_FORMAT, DonationError, Donations
from src.keypool import KeyPool
from src.llm import LLMBusy, LLMClient, LLMError, SessionKeyRejected
from src.ratelimit import RateLimiter
from src.storage import Store, StoreError, make_store
from src.vault import Vault

logger = logging.getLogger("resume_optimizer")

MAX_JSON_BYTES = 400_000
MAX_EDITS = 40
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; "
        "form-action 'self'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


class RedactKeys(logging.Filter):
    """Last line of defence: no Groq key or removal token reaches a log line."""

    _secret = re.compile(r"(gsk_|remove_)[A-Za-z0-9_-]{6,}")

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if self._secret.search(message):
            record.msg, record.args = self._secret.sub(r"\1[redacted]", message), ()
        return True


def configure_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    for handler in logging.getLogger().handlers:
        handler.addFilter(RedactKeys())
    for noisy in ("httpx", "httpcore", "ddgs", "primp"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


class ApiError(Exception):
    def __init__(self, message: str, code: str = "bad_request", status: int = 400, retry_after: int | None = None):
        super().__init__(message)
        self.message, self.code, self.status, self.retry_after = message, code, status, retry_after


@dataclass
class Services:
    settings: Settings
    vault: Vault
    pool: KeyPool
    llm: LLMClient
    donations: Donations
    limiter: RateLimiter
    http: httpx.Client


def build_services(settings: Settings, store: Store | None = None, http: httpx.Client | None = None) -> Services:
    store = store or make_store(settings.redis_url, settings.redis_token)
    http = http or httpx.Client(follow_redirects=False)
    # Without a configured secret, donations are off in production and this random
    # one only serves local runs and the hashing of rate-limit identifiers.
    vault = Vault(settings.key_encryption_secret or settings.redis_token or secrets.token_hex(32))
    pool = KeyPool(store, vault, settings.groq_api_key)
    llm = LLMClient(settings, pool, http)
    donations = Donations(
        store, vault, llm.check_key, settings.groq_api_key,
        settings.max_donated_keys, settings.donations_blocked_reason,
    )
    return Services(settings, vault, pool, llm, donations, RateLimiter(store), http)


def services() -> Services:
    return current_app.extensions["resume_optimizer"]


def _client() -> str:
    svc = services()
    address = request.remote_addr or "unknown"
    if svc.settings.on_vercel:
        # Vercel sets this header itself, so visitors cannot forge it.
        address = request.headers.get("x-vercel-forwarded-for", address).split(",")[0].strip()
    return svc.vault.client_id(address)


def limited(bucket: str) -> Callable:
    def decorate(view: Callable) -> Callable:
        @wraps(view)
        def wrapper(*args, **kwargs):
            delay = services().limiter.check(bucket, _client())
            if delay:
                raise ApiError("Too many requests from your connection. Please wait a little.", "rate_limited", 429, delay)
            return view(*args, **kwargs)
        return wrapper
    return decorate


# -- input helpers ---------------------------------------------------------


def _json_body() -> dict:
    if (request.content_length or 0) > MAX_JSON_BYTES:
        raise ApiError("This request is too large.", "too_large", 413)
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise ApiError("Expected a JSON object.")
    return body


def _text(body: dict, name: str, label: str, limit: int, required: bool = True) -> str:
    value = body.get(name, "")
    if not isinstance(value, str):
        raise ApiError(f"{label} must be text.")
    value = value.replace("\r\n", "\n").replace("\x00", "").strip()
    if required and not value:
        raise ApiError(f"{label} is required.", "missing_field")
    if len(value) > limit:
        raise ApiError(f"{label} is too long. The limit is {limit:,} characters.", "too_long")
    return value


def _application(body: dict) -> dict:
    settings = services().settings
    resume = _text(body, "resume_text", "Resume text", settings.max_resume_chars)
    if len(resume) < 100:
        raise ApiError("The resume text is too short to analyse.", "too_short")
    return {
        "resume": resume,
        "job_title": _text(body, "job_title", "Job title", 150),
        "job_description": _text(body, "job_description", "Job description", settings.max_jd_chars),
    }


def _session_key() -> str | None:
    key = request.headers.get("X-Groq-Key", "").strip()
    if key and not KEY_FORMAT.fullmatch(key):
        raise ApiError("Your session key does not look like a Groq key.", "session_key_rejected", 400)
    return key or None


def _layout(body: dict) -> tuple[dict, int | None]:
    raw = body.get("layout") if isinstance(body.get("layout"), dict) else {}
    layout = {name: bool(raw.get(name)) for name in ("images", "columns", "tables", "text_boxes", "scanned")}
    pages = body.get("pages")
    return layout, pages if isinstance(pages, int) and 0 < pages < 100 else None


def _upload() -> tuple[bytes, str]:
    upload = request.files.get("resume")
    if upload is None or not upload.filename:
        raise ApiError("Choose a resume to upload.", "missing_file")
    limit = services().settings.max_upload_bytes
    data = upload.stream.read(limit + 1)
    if len(data) > limit:
        raise ApiError(f"This file is larger than {limit // (1024 * 1024)} MB.", "too_large", 413)
    return data, upload.filename


def _download_name(filename: str, suffix: str, extension: str) -> str:
    stem = re.sub(r"[^\w .-]", "", filename.rsplit(".", 1)[0]).strip(" .")[:80] or "resume"
    return f"{stem}{suffix}.{extension}"


def _send(data: bytes, kind: str, name: str):
    return send_file(io.BytesIO(data), mimetype=MIME[kind], as_attachment=True, download_name=name)


# -- application -----------------------------------------------------------


def create_app(settings: Settings | None = None, store: Store | None = None, http: httpx.Client | None = None) -> Flask:
    settings = settings or Settings.load()
    app = Flask(__name__, static_folder="public/static", static_url_path="/static")
    app.config["MAX_CONTENT_LENGTH"] = settings.max_upload_bytes + MAX_JSON_BYTES
    app.config["MAX_FORM_MEMORY_SIZE"] = MAX_JSON_BYTES
    app.json.sort_keys = False
    app.extensions["resume_optimizer"] = build_services(settings, store, http)

    @app.after_request
    def harden(response):
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    # -- errors --

    def failure(message: str, code: str, status: int, retry_after: int | None = None):
        response = jsonify({"error": {"code": code, "message": message, "retry_after": retry_after}})
        response.status_code = status
        if retry_after:
            response.headers["Retry-After"] = str(retry_after)
        return response

    @app.errorhandler(ApiError)
    def on_api_error(error: ApiError):
        return failure(error.message, error.code, error.status, error.retry_after)

    @app.errorhandler(DocumentError)
    def on_document_error(error: DocumentError):
        return failure(str(error), "bad_document", 422)

    @app.errorhandler(DonationError)
    def on_donation_error(error: DonationError):
        return failure(str(error), error.code, error.status)

    @app.errorhandler(LLMError)
    def on_llm_error(error: LLMError):
        status = 503 if isinstance(error, LLMBusy) else 400 if isinstance(error, SessionKeyRejected) else 502
        return failure(str(error), error.code, status, error.retry_after)

    @app.errorhandler(StoreError)
    def on_store_error(error: StoreError):
        logger.error("Store failure: %s", error)
        return failure("Shared storage is not reachable right now. Nothing was changed.", "store_unavailable", 503)

    @app.errorhandler(HTTPException)
    def on_http_error(error: HTTPException):
        if request.path.startswith("/api/"):
            message = "This file is too large." if error.code == 413 else error.name
            return failure(message, "http_error", error.code or 500)
        return error

    @app.errorhandler(Exception)
    def on_unexpected(error: Exception):
        # Type and location only: messages and tracebacks can carry resume text.
        frame = error.__traceback__
        while frame and frame.tb_next:
            frame = frame.tb_next
        where = f"{frame.tb_frame.f_code.co_name}:{frame.tb_lineno}" if frame else "unknown"
        logger.error("Unhandled %s in %s at %s", type(error).__name__, request.endpoint, where)
        return failure("Something went wrong on our side. Please try again.", "internal", 500)

    # -- pages --

    @app.get("/")
    def index():
        limits = {
            "max_upload_mb": settings.max_upload_bytes // (1024 * 1024),
            "max_pages": settings.max_pages,
            "max_jd_chars": settings.max_jd_chars,
        }
        return render_template("index.html", limits=limits, tones=list(stages.TONES))

    @app.get("/keys")
    def keys():
        return render_template(
            "keys.html",
            blocked_reason=settings.donations_blocked_reason,
            temporary=not settings.production and not settings.redis_configured,
        )

    # -- analysis --

    @app.post("/api/parse")
    @limited("parse")
    def parse():
        data, filename = _upload()
        session_key = _session_key()
        svc = services()
        parsed = documents.parse(
            data, filename, svc.settings, lambda images: svc.llm.read_images(images, session_key)
        )
        return jsonify({
            "text": parsed.text, "file_type": parsed.file_type, "pages": parsed.pages,
            "editable": parsed.editable, "notes": parsed.notes, "layout": parsed.layout,
        })

    @app.post("/api/stage/ats")
    @limited("analyze")
    def stage_ats():
        body = _json_body()
        inputs = _application(body)
        layout, pages = _layout(body)
        return jsonify(ats.run(inputs["resume"], inputs["job_description"], layout, pages))

    @app.post("/api/stage/research")
    @limited("analyze")
    def stage_research():
        body = _json_body()
        svc = services()
        return jsonify(research.run(
            _text(body, "job_title", "Job title", 150),
            _text(body, "company", "Company", 120, required=False), svc.settings, svc.http,
        ))

    @app.post("/api/stage/score")
    @limited("analyze")
    def stage_score():
        return jsonify(stages.score(services().llm, **_application(_json_body()), session_key=_session_key()))

    @app.post("/api/stage/gaps")
    @limited("analyze")
    def stage_gaps():
        return jsonify(stages.gaps(services().llm, **_application(_json_body()), session_key=_session_key()))

    @app.post("/api/stage/suggestions")
    @limited("analyze")
    def stage_suggestions():
        return jsonify(stages.suggestions(services().llm, **_application(_json_body()), session_key=_session_key()))

    @app.post("/api/stage/cover-letter")
    @limited("analyze")
    def stage_cover_letter():
        body = _json_body()
        tone = body.get("tone", "plain")
        if tone not in stages.TONES:
            raise ApiError("Unknown tone.")
        findings = [
            {"title": str(row.get("title", ""))[:140], "snippet": str(row.get("snippet", ""))[:320]}
            for row in (body.get("research") or [])[:6] if isinstance(row, dict)
        ] if isinstance(body.get("research"), list) else []
        return jsonify(stages.cover_letter(
            services().llm, **_application(body), tone=tone, research=findings,
            company=_text(body, "company", "Company", 120, required=False), session_key=_session_key(),
        ))

    @app.post("/api/stage/interview")
    @limited("analyze")
    def stage_interview():
        return jsonify(stages.interview(services().llm, **_application(_json_body()), session_key=_session_key()))

    # -- documents --

    @app.post("/api/generate")
    @limited("generate")
    def generate():
        """Apply accepted edits to the original upload and return the file."""
        data, filename = _upload()
        try:
            raw = json.loads(request.form.get("edits", ""))
            edits = [
                {"id": str(e["id"])[:20], "original": str(e["original"]), "replacement": str(e["replacement"])}
                for e in raw
            ]
        except (ValueError, KeyError, TypeError):
            raise ApiError("The list of accepted edits is not valid.") from None
        if not edits:
            raise ApiError("Accept at least one edit first.", "no_edits")
        if len(edits) > MAX_EDITS or any(len(e["original"]) > 2000 or len(e["replacement"]) > 2000 for e in edits):
            raise ApiError("There are too many edits, or one of them is too long.", "too_long")
        output, kind, results = documents.apply_edits(data, filename, edits, services().settings)
        response = _send(output, kind, _download_name(filename, " (edited)", kind))
        failed = [{"id": row["id"], "reason": row["reason"]} for row in results if not row["applied"]]
        response.headers["X-Edit-Results"] = json.dumps({"applied": len(results) - len(failed), "failed": failed})
        return response

    @app.post("/api/export")
    @limited("generate")
    def export():
        """Build a new DOCX or PDF from text the browser already has."""
        body = _json_body()
        kind, target = body.get("format"), body.get("kind")
        if kind not in MIME:
            raise ApiError("Choose DOCX or PDF.")
        title = _text(body, "job_title", "Job title", 150, required=False)
        if target == "resume":
            blocks = exports.resume_blocks(_text(body, "text", "Resume text", settings.max_resume_chars))
            name = "resume-plain"
        elif target == "cover-letter":
            blocks, name = exports.letter_blocks(_text(body, "text", "Cover letter", 12_000)), "cover-letter"
        elif target == "interview":
            rows = body.get("questions")
            if not isinstance(rows, list) or not rows:
                raise ApiError("There are no questions to export.")
            questions = [
                {
                    "question": str(row.get("question", ""))[:600], "why": str(row.get("why", ""))[:600],
                    "talking_points": [str(point)[:600] for point in (row.get("talking_points") or [])[:6]],
                }
                for row in rows[:20] if isinstance(row, dict)
            ]
            blocks, name = exports.interview_blocks(questions, title), "interview-preparation"
        else:
            raise ApiError("Unknown document.")
        if kind == "docx":
            return _send(exports.to_docx(blocks), "docx", f"{name}.docx")
        try:
            return _send(exports.to_pdf(blocks, name.replace("-", " ").capitalize()), "pdf", f"{name}.pdf")
        except exports.UnprintableText:
            raise ApiError(
                "This text uses characters the PDF fonts do not cover. Download it as DOCX instead.", "unprintable", 422
            ) from None

    # -- key pool --

    @app.get("/api/pool/health")
    @limited("health")
    def pool_health():
        svc = services()
        health = svc.pool.health(models.groq_text_models())
        return jsonify({**health, "donations_open": not svc.donations.blocked_reason})

    @app.post("/api/keys/donate")
    @limited("donate")
    def donate():
        body = _json_body()
        key = body.get("key")
        result = services().donations.donate(key.strip() if isinstance(key, str) else "", body.get("consent") is True)
        return jsonify(result), 201

    @app.post("/api/keys/remove")
    @limited("remove")
    def remove():
        token = _json_body().get("token")
        return jsonify(services().donations.remove(token.strip() if isinstance(token, str) else ""))

    return app


configure_logging()
app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5001)
