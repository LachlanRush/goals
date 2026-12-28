"""A stand-in for idle-code: its two calls, over real HTTP. By itself, for looking at the pages: python tests/fake_idle.py 8780"""
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs


class FakeIdle:
    def __init__(self, port=0):
        self.posts, self.threads, self.how, self.port = [], {}, "", port   # how it answers a new ticket: '' | hangs up | 422 | 500 | slow

    def start(self):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def answer(self, code, body):
                raw = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self):
                form = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode(), keep_blank_values=True)
                if fake.how in ("422", "500"):
                    return self.answer(int(fake.how), {"detail": "No project called that"})
                fake.posts.append((self.path, form))
                n = 40 + len(fake.posts)
                fake.threads[n] = {"thread": {"state": "triage", "mode": "build", "summary": "", "ask": "Build the decision"},
                                   "messages": [{"author": "me", "text": form["text"][0]}], "commits": []}
                if fake.how == "slow":
                    time.sleep(.3)
                if fake.how == "hangs up":
                    return self.connection.close()
                self.answer(200, {"id": n})

            def do_GET(self):
                t = fake.threads.get(int(self.path.rsplit("/", 1)[1]))
                self.answer(200 if t else 404, t or {"detail": "Not found"})

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    def now(self, n, state, *says):
        self.threads[n]["thread"]["state"] = state
        self.threads[n]["messages"] += [{"author": a, "text": t} for a, t in says]


if __name__ == "__main__":
    f = FakeIdle(int(sys.argv[1]))
    f.start()
    threading.Event().wait()
