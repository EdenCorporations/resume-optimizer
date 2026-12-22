"""The real app on a local port, with a mocked model and no outside network."""

from __future__ import annotations

import threading
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from unittest import mock

from werkzeug.serving import WSGIRequestHandler, make_server

from app import create_app
from config import Settings
from src import research
from tests import mock_groq

FOUND = [{"title": "About the grocer", "url": "https://grocer.test/about", "snippet": "A grocery delivery company with its own warehouses."}]


class Quiet(WSGIRequestHandler):
    def log(self, *args):
        pass


@contextmanager
def running(delay: str = "0.05", busy: str = "", fail: str = "", **settings):
    """Yields the address of a fresh app. ``busy`` and ``fail`` name stages for the mock."""
    with mock.patch.dict("os.environ", {"MOCK_DELAY": delay, "MOCK_BUSY": busy, "MOCK_FAIL": fail}), \
            mock.patch.object(research, "_duckduckgo", lambda *a, **k: FOUND):
        groq = ThreadingHTTPServer(("127.0.0.1", 0), mock_groq.Handler)
        app = create_app(Settings(groq_api_key="gsk_local", groq_base_url=f"http://127.0.0.1:{groq.server_port}", **settings))
        web = make_server("127.0.0.1", 0, app, threaded=True, request_handler=Quiet)
        for server in (groq, web):
            threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{web.server_port}"
        finally:
            web.shutdown()
            groq.shutdown()
