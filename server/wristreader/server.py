"""The HTTP API the watch app talks to. Every route is a GET, because Garmin's phone relay
drops some POSTs. See docs/API.md."""
from __future__ import annotations

import json
import logging
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from .config import Config
from .library import Library
from .store import Store
from .text import fold

log = logging.getLogger(__name__)


def make_handler(token: str, lib: Library):
    class Handler(BaseHTTPRequestHandler):
        server_version = "WristReader"

        def log_message(self, fmt, *args):            # quieter than the default
            pass

        def _send(self, code: int, body: dict) -> None:
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            log.info("%s -> %s in %.2fs", self.path.split("?")[0], code, time.time() - self._t0)

        def do_GET(self):
            self._t0 = time.time()
            parts = urlsplit(self.path)
            path = parts.path
            if path == "/health":
                return self._send(200, {"ok": True})
            if path not in ("/books", "/read", "/toc", "/mark"):
                return self._send(404, {"error": "not found"})
            if not secrets.compare_digest(self.headers.get("Authorization", ""), f"Bearer {token}"):
                return self._send(401, {"error": "bad token"})
            q = {k: v[0] for k, v in parse_qs(parts.query).items()}
            try:
                if path == "/books":
                    return self._send(200, lib.shelf_or_wait())
                book = int(q.get("book", ""))
                if path == "/read":
                    pos = int(q["pos"]) if "pos" in q else None
                    return self._send(200, lib.read(book, pos, q.get("back") == "1"))
                if path == "/toc":
                    return self._send(200, lib.toc(book))
                return self._send(200, lib.mark(book, int(q.get("pos", "0"))))
            except ValueError:
                return self._send(400, {"error": "bad book or pos"})
            except LookupError as exc:
                return self._send(200, {"error": fold(str(exc))[:120]})
            except Exception as exc:
                log.exception("%s failed", path)
                return self._send(200, {"error": fold(str(exc))[:120]})

    return Handler


def build(cfg: Config, lib: Library | None = None) -> tuple[ThreadingHTTPServer, Library]:
    if not cfg.server.token:
        raise RuntimeError("no [server] token set: run `wristreader token` to make one")
    if lib is None:
        lib = Library(cfg, Store(cfg.data_path / "state.db"))
        if not lib.sources:
            raise RuntimeError("no books: set [folder] path or [calibre] url in the config")
    srv = ThreadingHTTPServer((cfg.server.host, cfg.server.port), make_handler(cfg.server.token, lib))
    return srv, lib


def serve(cfg: Config) -> None:
    srv, lib = build(cfg)
    threading.Thread(target=lib.catalogue, daemon=True).start()       # warm the catalogue
    if lib.bf:
        lib.refresh_bookfusion()
        threading.Thread(target=lib.poll_forever, daemon=True).start()
    log.info("WristReader on http://%s:%s (%s)", cfg.server.host, cfg.server.port,
             ", ".join(s.name for s in lib.sources) + (" + BookFusion" if lib.bf else ""))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
