"""Web server: runs the game loop in a thread and serves the viewer plus a JSON API.

Standard library only. The viewer polls ``/api/state``; the host controls the game
(start / pause / new game / speed) from a browser on the same machine.
"""

import copy
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .cli import collect_packages, new_match

VIEWER_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "viewer")
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}
LOCAL_HOSTS = ("localhost", "127.0.0.1", "[::1]", "::1")
# Only our own script and stylesheet may run; ship pictures arrive as data: images.
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; object-src 'none'; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


class GameServer:
    def __init__(self, cfg, args):
        self.base_cfg = cfg
        self.args = args
        self.lock = threading.Lock()
        self.tick_ms = max(50, min(5000, args.tick_ms))
        self.mode = "lobby"
        self.game_id = 0
        self.pending = None
        self.match = None
        self.break_until = 0.0
        self.problems = []
        self.setup_json = b"{}"
        self.state_json = b"{}"
        self._new_match(cfg.seed)
        if args.autostart:
            self.mode = "running"
            self._publish()

    @property
    def game(self):
        return self.match.game

    def _new_match(self, seed):
        if self.match is not None:
            self.match.close()
        cfg = copy.deepcopy(self.base_cfg)
        cfg.seed = seed
        packages, problems = collect_packages(self.args.dir, include_examples=self.args.examples)
        for problem in problems:
            print("PROBLEM:", problem, flush=True)
        for package in packages:
            for warning in package.warnings:
                print(f"note: {package.name}: {warning}", flush=True)
        self.match = new_match(cfg, packages, self.args)
        for ship in self.game.ships:
            if ship.controller.load_error:
                problems.append(f"{ship.name}: {ship.controller.load_error}")
                print(f"PROBLEM: {ship.name}: {ship.controller.load_error}", flush=True)
        self.problems = problems
        self.game_id += 1
        goal = f", {self.match.goal}" if self.match.series else ""
        print(f"Match {self.game_id}: seed {seed}{goal}, ships: "
              f"{', '.join(p.name for p in packages) or '(none)'}", flush=True)
        self._publish(setup=True)

    def _next_round(self):
        self.match.start_round()
        self.game_id += 1
        print(f"Round {self.match.round}: seed {self.game.cfg.seed}", flush=True)
        self._publish(setup=True)

    def _publish(self, setup=False):
        snapshot = self.game.snapshot()
        break_left = max(0.0, self.break_until - time.monotonic()) if self.mode == "intermission" else 0
        state = json.dumps({"game_id": self.game_id, "mode": self.mode, "tick_ms": self.tick_ms,
                            "break_left": round(break_left, 1), "snapshot": snapshot}).encode()
        setup_json = None
        if setup:
            setup_json = json.dumps({"game_id": self.game_id, "setup": self.game.setup_info(),
                                     "problems": self.problems}).encode()
        with self.lock:
            self.state_json = state
            if setup_json is not None:
                self.setup_json = setup_json

    def command(self, cmd, payload):
        with self.lock:
            if cmd == "speed":
                self.tick_ms = max(50, min(5000, int(payload.get("tick_ms", self.tick_ms))))
            else:
                self.pending = cmd
        return True

    def run(self):
        while True:
            started = time.monotonic()
            with self.lock:
                pending, self.pending = self.pending, None
            if pending == "restart":
                self.mode = "running" if self.args.autostart else "lobby"
                self._new_match(self.game.cfg.seed + 1)
            elif pending == "start" and self.mode == "lobby":
                self.mode = "running"
            elif pending == "pause" and self.mode == "running":
                self.mode = "paused"
            elif pending == "resume" and self.mode == "paused":
                self.mode = "running"
            if self.mode == "running":
                self.game.step()
                if self.game.finished:
                    if self.match.finish_round():
                        self.mode = "finished"
                    else:
                        self.mode = "intermission"
                        self.break_until = time.monotonic() + getattr(self.args, "break_secs", 8)
            elif self.mode == "intermission" and time.monotonic() >= self.break_until:
                self._next_round()
                self.mode = "running"
            self._publish()
            delay = self.tick_ms / 1000 - (time.monotonic() - started)
            time.sleep(max(0.05, delay) if self.mode == "running" else 0.1)


def make_handler(server):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send(self, body, content_type, status=200):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", CSP)
            self.end_headers()
            self.wfile.write(body)

        def _is_local(self):
            host = self.headers.get("Host") or ""
            if ":" in host and not host.endswith("]"):
                host = host[:host.rfind(":")]
            return self.client_address[0] in ("127.0.0.1", "::1") and host in LOCAL_HOSTS

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path in STATIC:
                name, content_type = STATIC[path]
                with open(os.path.join(VIEWER_DIR, name), "rb") as handle:
                    self._send(handle.read(), content_type)
            elif path == "/api/state":
                with server.lock:
                    body = server.state_json
                self._send(body, "application/json")
            elif path == "/api/setup":
                with server.lock:
                    body = server.setup_json
                payload = json.loads(body)
                payload["controls"] = self._is_local()
                self._send(json.dumps(payload).encode(), "application/json")
            else:
                self._send(b"not found", "text/plain", 404)

        def do_POST(self):
            if self.path != "/api/control" or not self._is_local():
                self._send(b"forbidden", "text/plain", 403)
                return
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                self._send(b"expected JSON", "text/plain", 415)
                return
            try:
                length = min(int(self.headers.get("Content-Length", "0")), 1000)
                payload = json.loads(self.rfile.read(length) or b"{}")
                cmd = payload["cmd"]
                if cmd not in ("start", "pause", "resume", "restart", "speed"):
                    raise ValueError(cmd)
                server.command(cmd, payload)
            except (ValueError, KeyError, TypeError):
                self._send(b"bad request", "text/plain", 400)
                return
            self._send(b"{}", "application/json")

    return Handler


def serve(cfg, args):
    server = GameServer(cfg, args)
    threading.Thread(target=server.run, daemon=True).start()
    httpd = ThreadingHTTPServer((args.host, args.port), make_handler(server))
    httpd.daemon_threads = True
    shown = "localhost" if args.host in ("0.0.0.0", "127.0.0.1") else args.host
    print(f"\nViewer: http://{shown}:{args.port}/   (Ctrl-C to stop)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")
