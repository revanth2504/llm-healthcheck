"""Runs the checks against a fake chat-completions server and confirms each fault is caught at the right level.
Run: python -m unittest discover -s tests"""
import json, os, sys, tempfile, threading, time, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from llm_healthcheck import checks, cli  # noqa: E402

STATE = {"mode": "healthy"}
FP = "A lighthouse stands on the rocks. Its beam guides ships home."


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        m = STATE["mode"]
        if m == "down":
            self.send_response(503); self.end_headers(); return
        if self.path.endswith("/embeddings"):
            vec = [1.0, 2.0, 3.0, 4.0]
            if m == "embed_size": vec = vec + [5.0]
            if m == "embed_space": vec = vec[::-1]
            out = {"data": [{"embedding": vec}]}
        else:
            prompt = body["messages"][0]["content"]
            if m == "slow": time.sleep(1.2)
            if "17 + 25" in prompt: text = "" if m == "empty" else "42"
            elif "code word" in prompt: text = "I don't know" if m == "short_context" else "MAPLE"
            else: text = FP + (" Extra." if m == "same_name_other_model" else "")
            out = {"model": "chat-v2" if m == "wrong_model" else "chat-v1", "choices": [{"message": {"content": text}}]}
        data = json.dumps(out).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(data)


class ChecksTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{cls.srv.server_port}"
        cls.dir = tempfile.mkdtemp()
        cls.cfg_path = os.path.join(cls.dir, "c.json")
        with open(cls.cfg_path, "w") as f:
            json.dump({"base_url": url, "chat_model": "chat-v1", "embed_model": "embed", "timeout_s": 3, "latency_budget_s": 1,
                       "replicas": [{"name": "a", "base_url": url}]}, f)
        cls.cfg = checks.load_config(cls.cfg_path)
        STATE["mode"] = "healthy"
        checks.snapshot(cls.cfg)

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def level_of_first_failure(self, mode):
        STATE["mode"] = mode
        try:
            for lvl in checks.LEVELS:
                r = checks.run(self.cfg, lvl)
                if not r.ok:
                    return lvl
            return None
        finally:
            STATE["mode"] = "healthy"

    def test_healthy_passes_every_level(self):
        self.assertTrue(checks.run(self.cfg, "extended").ok)

    def test_detection_levels(self):
        expected = {"down": "status", "wrong_model": "verified", "empty": "verified", "slow": "verified",
                    "embed_size": "verified", "embed_space": "verified",
                    "same_name_other_model": "extended", "short_context": "extended"}
        for mode, lvl in expected.items():
            with self.subTest(mode=mode):
                self.assertEqual(self.level_of_first_failure(mode), lvl)

    def test_cli_exit_codes(self):
        self.assertEqual(cli.main(["check", "-c", self.cfg_path, "--level", "extended"]), 0)
        STATE["mode"] = "wrong_model"
        try:
            self.assertEqual(cli.main(["check", "-c", self.cfg_path, "--json"]), 2)
        finally:
            STATE["mode"] = "healthy"
        self.assertEqual(cli.main(["check", "-c", os.path.join(self.dir, "missing.json")]), 3)

    def test_tcp_failure(self):
        cfg = dict(self.cfg, base_url="http://127.0.0.1:9", replicas=[])
        self.assertEqual(checks.run(cfg, "tcp").failures[0].level, "tcp")


if __name__ == "__main__":
    unittest.main()
