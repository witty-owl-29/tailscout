"""Web UI + JSON API (stdlib http.server — zero dependencies).

Endpoints:
  GET  /                  static UI
  GET  /api/status        mode + attribution
  POST /api/scout         run a scout (JSON body: {"limit": 8})
  POST /api/check         {"query": "<mint or ticker>"} -> memo JSON
  GET  /api/watchlist     list + last snapshots
  POST /api/watchlist     {"mint": "..."} add; {"remove": "..."} remove
  POST /api/watch/run     re-check watchlist -> alerts
"""

from __future__ import annotations

import json
import mimetypes
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .__main__ import build_clients, resolve_token
from .config import Config
from .dossier import assemble_dossier
from .memo import memo_dict
from .scoring import score_dossier
from .scout import StateStore, detect_changes, run_scout

STATIC_DIR = Path(__file__).parent / "static"
_scout_lock = threading.Lock()
_last_scout: dict | None = None


class Handler(BaseHTTPRequestHandler):
    cfg: Config = None  # set by serve()

    # -- helpers ---------------------------------------------------------
    def _json(self, obj, status: int = 200) -> None:
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return {}

    def log_message(self, fmt, *args):  # quieter logs
        pass

    # -- routes ----------------------------------------------------------
    def do_GET(self):
        if self.path == "/api/status":
            return self._json({
                "app": "TailScout",
                "mode": self.cfg.mode_label,
                "attribution": "Data by CoinGecko API",
                "has_scout": _last_scout is not None,
            })
        if self.path == "/api/scout":
            return self._json(_last_scout or {"entries": [], "vetoed": [], "empty": True})
        if self.path == "/api/watchlist":
            store = StateStore(self.cfg.state_path)
            items = []
            for item in store.watch_list():
                snap = store.last_snapshot(item["mint"])
                items.append({**item, "last": snap})
            return self._json({"items": items})
        return self._static()

    def do_POST(self):
        body = self._body()
        try:
            if self.path == "/api/scout":
                return self._api_scout(body)
            if self.path == "/api/check":
                return self._api_check(body)
            if self.path == "/api/watchlist":
                return self._api_watchlist(body)
            if self.path == "/api/watch/run":
                return self._api_watch_run()
        except Exception as exc:  # never drop the connection on a bug
            return self._json({"error": f"internal error: {exc}"}, 500)
        return self._json({"error": "not found"}, 404)

    def _api_scout(self, body: dict):
        global _last_scout
        if not _scout_lock.acquire(blocking=False):
            return self._json({"error": "a scout run is already in progress"}, 409)
        try:
            cg, rpc, jup, http = build_clients(self.cfg)
            store = StateStore(self.cfg.state_path)
            run = run_scout(cg, rpc, jup, store, self.cfg.mode_label,
                            deep_limit=int(body.get("limit") or 8))
            _last_scout = run.to_dict()
            return self._json(_last_scout)
        finally:
            _scout_lock.release()

    def _api_check(self, body: dict):
        query = (body.get("query") or "").strip()
        if not query:
            return self._json({"error": "query is required"}, 400)
        cg, rpc, jup, http = build_clients(self.cfg)
        mint, label = resolve_token(cg, query)
        if not mint:
            return self._json({"error": f"Could not resolve '{query}': {label}"}, 404)
        cats, _ = cg.categories()
        trending, _ = cg.trending_search()
        dossier = assemble_dossier(cg, rpc, jup, mint, categories_cache=cats, trending_cache=trending)
        report = score_dossier(dossier)
        return self._json(memo_dict(dossier, report))

    def _api_watchlist(self, body: dict):
        store = StateStore(self.cfg.state_path)
        if body.get("remove"):
            return self._json({"removed": store.watch_remove(body["remove"])})
        query = (body.get("mint") or body.get("query") or "").strip()
        if not query:
            return self._json({"error": "mint is required"}, 400)
        cg, rpc, jup, http = build_clients(self.cfg)
        mint, label = resolve_token(cg, query)
        if not mint:
            return self._json({"error": f"Could not resolve '{query}': {label}"}, 404)
        store.watch_add(mint, note=body.get("note") or "")
        return self._json({"added": mint, "label": label})

    def _api_watch_run(self):
        cg, rpc, jup, http = build_clients(self.cfg)
        store = StateStore(self.cfg.state_path)
        cats, _ = cg.categories()
        trending, _ = cg.trending_search()
        results = []
        for item in store.watch_list():
            mint = item["mint"]
            dossier = assemble_dossier(cg, rpc, jup, mint, categories_cache=cats, trending_cache=trending)
            report = score_dossier(dossier)
            store.save_snapshot(mint, "watch", dossier, report)
            results.append({
                "mint": mint, "name": dossier.name, "symbol": dossier.symbol,
                "score": report.total, "verdict": report.verdict,
                "alerts": detect_changes(store, mint, dossier, report),
                "memo": memo_dict(dossier, report),
            })
        return self._json({"results": results})

    def _static(self):
        rel = "index.html" if self.path in ("/", "") else self.path.lstrip("/")
        target = (STATIC_DIR / rel).resolve()
        if STATIC_DIR.resolve() not in target.parents and target != STATIC_DIR.resolve():
            return self._json({"error": "not found"}, 404)
        if not target.is_file():
            return self._json({"error": "not found"}, 404)
        data = target.read_bytes()
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def serve(cfg: Config, host: str = "127.0.0.1", port: int = 8765) -> None:
    Handler.cfg = cfg
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"TailScout web UI: http://{host}:{port}  ({cfg.mode_label})")
    print("Data by CoinGecko API · Ctrl+C to stop")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
