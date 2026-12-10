"""`tab-rescue review`: serve the review page locally and save every answer to disk as you go.

The page talks only to this process, on 127.0.0.1. There are no downloads to find and no browser
storage to fill: decisions live in <out>/state.sqlite, exports are written under <out>/exports/,
apply, verification and the star-sort handoff run here, and a snapshot is taken before each.

Security: the server listens on loopback only, every API call must carry a per-run token that is
only embedded in the page it serves, and the Host header must be the loopback address (so another
website cannot reach the API through DNS rebinding). Nothing is ever sent elsewhere.
"""

from __future__ import annotations

import datetime as _dt
import json
import secrets
import sys
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import starsort, pipeline, report, status, store as store_mod
from .route import load_config, read_json

MAX_BODY = 64 * 1024 * 1024


class App:
    """State shared by the request handlers."""

    def __init__(self, out_dir: Path, log=print):
        self.out_dir = out_dir
        self.token = secrets.token_urlsafe(24)
        self.store = store_mod.Store(out_dir)
        self.lock = threading.Lock()        # one write step (apply / verify / handoff) at a time
        self.log = log
        self._inv: tuple[float, dict] | None = None
        self.port = 0

    def inv(self) -> dict:
        p = self.out_dir / "inventory.json"
        m = p.stat().st_mtime
        if not self._inv or self._inv[0] != m:
            self._inv = (m, json.loads(p.read_text(encoding="utf-8")))
        return self._inv[1]

    def page(self) -> str:
        from .cli import _context
        payload = report.page_payload(self.out_dir, _context(required=False)[2], self.inv())
        payload["server"] = {"token": self.token}
        return report.render_html(payload)

    def migrate(self) -> int:
        """Take over edits from the newest browser 'Backup progress' file of this scan, once."""
        inv = self.inv()
        if self.store.get(inv["scan_id"])["revision"]:
            return 0
        prints = _fingerprints(inv)
        files = sorted((Path.home() / "Downloads").glob("tab-rescue-progress*.json"), key=lambda p: p.stat().st_mtime)
        for f in reversed(files):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if data.get("scanId") == inv["scan_id"]:
                n = store_mod.import_progress(self.store, inv["scan_id"], data, prints)
                if n:
                    self.log(f"took over {n} review edits from {f}")
                return n
        return 0


def _fingerprints(inv: dict) -> dict[str, str]:
    from . import reconcile
    provenance = reconcile.sources(inv["items"])
    prints = {norm: reconcile.fingerprint(entries) for norm, entries in provenance.items()}
    return {it["id"]: prints[it["norm_url"]] for it in inv["items"]}


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = "tab-rescue"

        def log_message(self, fmt, *args):      # quiet: the terminal shows our own lines
            return

        # ---- plumbing -------------------------------------------------------------------
        def _host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").lower()
            return host in (f"127.0.0.1:{app.port}", f"localhost:{app.port}")

        def _send(self, code: int, body, ctype="application/json; charset=utf-8", extra=None):
            data = body if isinstance(body, bytes) else (
                body.encode() if isinstance(body, str) else json.dumps(body, ensure_ascii=False).encode())
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                raise ValueError("request too large")
            return json.loads(self.rfile.read(n) or b"{}")

        def _guard(self) -> bool:
            if not self._host_ok():
                self._send(HTTPStatus.FORBIDDEN, {"error": "wrong host"})
                return False
            if self.path.startswith("/api/") and not secrets.compare_digest(
                    self.headers.get("X-Tab-Rescue-Token", ""), app.token):
                self._send(HTTPStatus.FORBIDDEN, {"error": "missing or wrong token"})
                return False
            return True

        # ---- routes ---------------------------------------------------------------------
        def do_GET(self):
            if not self._guard():
                return
            path = self.path.split("?", 1)[0]
            try:
                if path in ("/", "/index.html"):
                    return self._send(200, app.page(), "text/html; charset=utf-8",
                                      {"Content-Security-Policy": "default-src 'self' 'unsafe-inline'; "
                                       "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'"})
                if path == "/api/state":
                    return self._send(200, app.store.get(app.inv()["scan_id"]))
                if path == "/api/status":
                    inv = app.inv()
                    return self._send(200, status.summary(app.out_dir, load_config(), inv,
                                                          app.store.get(inv["scan_id"])))
                if path == "/api/verification":
                    return self._send(200, read_json(app.out_dir / "verification.json"))
                return self._send(404, {"error": "not found"})
            except Exception as exc:     # report, don't kill the server
                return self._send(500, {"error": f"{type(exc).__name__}: {exc}"})

        def do_PUT(self):
            if not self._guard():
                return
            if self.path != "/api/state":
                return self._send(404, {"error": "not found"})
            try:
                body = self._body()
                scan = app.inv()["scan_id"]
                if body.get("scanId") != scan:
                    return self._send(409, {"error": "This page belongs to an older scan. Reload it.",
                                            "reload": True})
                saved = app.store.put(scan, int(body.get("base", -1)), body.get("state"), body.get("skipped", []),
                                      body.get("meta", {}), bool(body.get("checkpoint")))
                return self._send(200, saved)
            except store_mod.Conflict as exc:
                return self._send(409, {"error": "Saved from another tab or an older page. Reload to continue.",
                                        "revision": exc.revision, "reload": True})
            except (ValueError, TypeError) as exc:
                return self._send(400, {"error": str(exc)})

        def do_POST(self):
            if not self._guard():
                return
            path = self.path.split("?", 1)[0]
            try:
                body = self._body()
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            inv = app.inv()
            lines: list[str] = []
            log = lambda m: lines.append(str(m))  # noqa: E731
            try:
                if path == "/api/undo":
                    got = app.store.undo(inv["scan_id"])
                    return self._send(200 if got else 404, got or {"error": "nothing to undo"})
                with app.lock:
                    if path == "/api/apply":
                        result = pipeline.apply(app.out_dir, inv, body.get("decisions") or {},
                                                dry=bool(body.get("dry", True)), log=log, store=app.store)
                        if not result["dry"]:
                            report.rebuild(app.out_dir, None, inv)
                            app.log(f"applied {result['decisions']} decisions · saved {result['export']}")
                        return self._send(200, {**result, "log": lines})
                    if path == "/api/verify":
                        v = pipeline.verify_now(app.out_dir, inv, log)
                        app.log(f"verified: {v['summary']}")
                        return self._send(200, {"summary": v["summary"], "reference": v["reference"]["mode"],
                                                "log": lines})
                    if path == "/api/github":
                        packet = body.get("packet") or {}
                        if packet.get("format") != "tab-rescue-star-sort" or packet.get("scanId") != inv["scan_id"]:
                            return self._send(400, {"error": "Not a star-sort packet for this scan."})
                        norms = {it["id"]: it["norm_url"] for it in inv["items"]}
                        from . import snapshot
                        snapshot.take(app.out_dir, "before-star-sort", None, app.store)
                        result = starsort.send(app.out_dir, load_config(), packet, norms)
                        app.log(f"star-sort: {result['message'] or result['file']}")
                        return self._send(200 if result["ok"] else 502, result)
                    if path == "/api/missing":
                        keys = [k for k in body.get("keys", []) if isinstance(k, str)]
                        if body.get("action") == "handled":
                            from . import verify
                            n = verify.mark_handled(app.out_dir, keys)
                            pipeline.verify_now(app.out_dir, inv, log)
                            return self._send(200, {"handled": n})
                        if body.get("action") == "rewrite":
                            r = pipeline.rewrite_missing(app.out_dir, inv, keys, log, app.store)
                            app.log(f"wrote {r['rewritten']} missing links back")
                            return self._send(200, {**r, "log": lines})
                        return self._send(400, {"error": "action must be handled or rewrite"})
                    if path == "/api/github-retry":
                        result = starsort.retry(app.out_dir, load_config(), inv)
                        return self._send(200 if result["ok"] else 502, result)
                    if path == "/api/feedback":
                        exports = app.out_dir / "exports"
                        exports.mkdir(parents=True, exist_ok=True)
                        f = exports / f"feedback-{_dt.datetime.now().strftime('%Y%m%dT%H%M%S%f')}.json"
                        f.write_text(json.dumps(body.get("feedback") or {}, ensure_ascii=False, indent=1), encoding="utf-8")
                        from . import handoff
                        from .cli import _context
                        cfg, _, ctx = _context(required=True)
                        try:
                            req = handoff.export_batch(inv, ctx, cfg, app.out_dir, feedback=f)
                        except ValueError as exc:
                            return self._send(409, {"error": str(exc), "file": str(f)})
                        if req is None:
                            return self._send(200, {"file": str(f), "request": None, "count": 0})
                        n = len((body.get("feedback") or {}).get("candidates") or [])
                        app.log(f"routing feedback saved; request waiting for Claude: {req}")
                        return self._send(200, {"file": str(f), "request": str(req), "count": n,
                                                "cmd": status.cmd("route-export")})
                return self._send(404, {"error": "not found"})
            except pipeline.Rejected as exc:
                return self._send(409, {"error": str(exc), "log": lines})
            except Exception as exc:
                return self._send(500, {"error": f"{type(exc).__name__}: {exc}", "log": lines})

    return Handler


def serve(out_dir: Path, port: int = 8765, open_browser: bool = True, log=None) -> int:
    log = log or (lambda m: print(m, flush=True))
    app = App(out_dir, log)
    httpd = None
    for p in range(port, port + 20) if port else [0]:
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", p), make_handler(app))
            break
        except OSError:
            continue
    if httpd is None:
        print(f"No free port between {port} and {port + 19}.", file=sys.stderr)
        return 2
    app.port = httpd.server_address[1]
    app.migrate()
    url = f"http://127.0.0.1:{app.port}/"
    log(f"Review: {url}\nEvery answer is saved to {app.store.path}. Ctrl+C stops the server; your work stays saved.")
    if open_browser:
        threading.Timer(0.3, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        log("\nstopped; review state is saved")
    finally:
        httpd.server_close()
        app.store.close()
    return 0
