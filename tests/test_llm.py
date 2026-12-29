"""The local model's client."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from goals import llm


class Model(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode())

    def log_message(self, *a):
        pass


def test_it_waits_for_a_model_that_comes_back(monkeypatch):
    server = HTTPServer(("127.0.0.1", 0), Model, bind_and_activate=False)
    server.server_bind()                     # its port is taken, but nothing listens there yet
    monkeypatch.setattr(llm, "URL", f"http://127.0.0.1:{server.server_port}")
    with pytest.raises(llm.Unavailable):     # on the PC itself: no waiting
        llm.answer([{"role": "user", "content": "hi"}])
    monkeypatch.setattr(llm, "WAIT", 10)

    def back():
        time.sleep(0.5)
        server.server_activate()
        server.handle_request()

    t = threading.Thread(target=back)
    t.start()
    assert llm.answer([{"role": "user", "content": "hi"}]) == "ok"
    t.join()
    server.server_close()
