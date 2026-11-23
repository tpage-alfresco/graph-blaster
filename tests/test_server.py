import json
import os
import sys
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from graphblaster.cli import EXAMPLES  # noqa: E402
from graphblaster.config import Config  # noqa: E402
from graphblaster.server import GameServer, make_handler  # noqa: E402


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        args = SimpleNamespace(dir=[EXAMPLES], examples=False, tick_ms=50, autostart=False)
        cls.game_server = GameServer(Config(max_ticks=30, isolate_ships=False), args)
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(cls.game_server))
        cls.httpd.daemon_threads = True
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        threading.Thread(target=cls.game_server.run, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def get(self, path):
        with urllib.request.urlopen(self.base + path) as response:
            return response.read()

    def post(self, cmd, **extra):
        request = urllib.request.Request(
            self.base + "/api/control", data=json.dumps({"cmd": cmd, **extra}).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        return urllib.request.urlopen(request)

    def test_viewer_files_are_served(self):
        self.assertIn(b"GRAPH", self.get("/"))
        self.assertIn(b"use strict", self.get("/app.js"))
        self.assertIn(b"--bg", self.get("/style.css"))

    def test_setup_lists_ships_and_graph(self):
        setup = json.loads(self.get("/api/setup"))
        self.assertEqual({s["name"] for s in setup["setup"]["ships"]}, {"Drifter", "Postie", "Boomer", "Shopper", "Grudge", "Gambler", "Hunter", "Decoy"})
        self.assertTrue(setup["controls"])
        self.assertGreater(len(setup["setup"]["edges"]), 50)

    def test_lobby_start_play_to_end(self):
        self.assertEqual(json.loads(self.get("/api/state"))["mode"], "lobby")
        self.post("start")
        for _ in range(100):
            state = json.loads(self.get("/api/state"))
            if state["mode"] == "finished":
                break
            threading.Event().wait(0.1)
        self.assertEqual(state["mode"], "finished")
        self.assertEqual(state["snapshot"]["tick"], 30)

    def test_the_tick_option_sets_the_starting_speed_within_limits(self):
        self.assertEqual(json.loads(self.get("/api/state"))["tick_ms"], 50)
        for asked, expected in ((300, 300), (10, 50), (99999, 5000)):
            args = SimpleNamespace(dir=[EXAMPLES], examples=False, tick_ms=asked, autostart=False)
            server = GameServer(Config(max_ticks=5, isolate_ships=False), args)
            self.assertEqual(json.loads(server.state_json)["tick_ms"], expected)
            server.match.close()

    def test_unknown_path_and_bad_command(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.get("/etc/passwd")
        self.assertEqual(ctx.exception.code, 404)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.post("shutdown")
        self.assertEqual(ctx.exception.code, 400)


if __name__ == "__main__":
    unittest.main()
