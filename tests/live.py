"""The real app on a local port, with a mocked model and no outside network."""

from __future__ import annotations

import json
import threading
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from unittest import mock

import httpx
from werkzeug.serving import WSGIRequestHandler, make_server

from app import create_app
from config import Settings
from src import research
from tests import fake_providers, mock_groq

FOUND = [{"title": "About the grocer", "url": "https://grocer.test/about", "snippet": "A grocery delivery company with its own warehouses."}]


class Providers(httpx.BaseTransport):
    """Groq is the local mock. Every other provider answers from ``tests/fake_providers.py``, and nothing else is reachable."""

    def __init__(self):
        self.local = httpx.HTTPTransport()
        self.fakes = {name: fake_providers.Fake(name) for name in fake_providers.HOSTS.values()}

    def handle_request(self, request):
        if request.url.host == "127.0.0.1":
            return self.local.handle_request(request)
        name = fake_providers.HOSTS[request.url.host]
        if request.method == "GET":
            return self.fakes[name].list(request)
        payload = json.loads(request.read())
        return self.fakes[name].answer(fake_providers.model_in(name, request, payload), payload)


class Quiet(WSGIRequestHandler):
    def log(self, *args):
        pass


class Site(str):
    """The app's address. ``mock`` holds the settings of the fake model behind it, and can be changed mid-test."""

    mock: dict
    app: object


@contextmanager
def running(delay: str = "0.05", busy: str = "", fail: str = "", retry: str = "40", answers: dict | None = None, **settings):
    """Yields the address of a fresh app. ``busy`` and ``fail`` name stages for the mock."""
    with mock.patch.object(research, "_duckduckgo", lambda *a, **k: FOUND):
        groq = ThreadingHTTPServer(("127.0.0.1", 0), mock_groq.Handler)
        groq.mock = {"delay": delay, "busy": busy, "fail": fail, "retry": retry, "answers": answers or {}}
        app = create_app(
            Settings(groq_api_key="gsk_local", groq_base_url=f"http://127.0.0.1:{groq.server_port}", **settings), http=httpx.Client(transport=Providers()),
        )
        web = make_server("127.0.0.1", 0, app, threaded=True, request_handler=Quiet)
        for server in (groq, web):
            threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            site = Site(f"http://127.0.0.1:{web.server_port}")
            site.mock, site.app = groq.mock, app
            yield site
        finally:
            for server in (web, groq):
                server.shutdown()
                server.server_close()
