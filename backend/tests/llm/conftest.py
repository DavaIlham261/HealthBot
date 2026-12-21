"""Server HTTP palsu bergaya OpenAI untuk menguji provider dengan SDK asli (tanpa jaringan luar).

Perilaku dipilih lewat nama model di body request:
ok, stream, limited (429 + Retry-After: 7), auth (401), bad (400), gone (404),
boom (500), empty (200 tanpa isi), slow (tidur 2 detik), cut (stream putus di tengah).
"""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest


def _completion(content: str) -> dict:
    return {
        "id": "x",
        "object": "chat.completion",
        "created": 0,
        "model": "m",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7},
    }


def _chunk(content: str | None) -> dict:
    delta = {"content": content} if content is not None else {}
    return {
        "id": "x",
        "object": "chat.completion.chunk",
        "created": 0,
        "model": "m",
        "choices": [{"index": 0, "delta": delta, "finish_reason": None}],
    }


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:  # diamkan log server
        pass

    def _json(self, status: int, body: dict, headers: dict | None = None) -> None:
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def _sse(self, pieces: list[str], finish: bool) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for p in pieces:
            self.wfile.write(f"data: {json.dumps(_chunk(p))}\n\n".encode())
            self.wfile.flush()
        if finish:
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        mode = body.get("model", "ok")
        streaming = bool(body.get("stream"))

        if mode == "limited":
            self._json(429, {"error": {"message": "quota"}}, {"Retry-After": "7"})
        elif mode == "auth":
            self._json(401, {"error": {"message": "bad key"}})
        elif mode == "bad":
            self._json(400, {"error": {"message": "bad request"}})
        elif mode == "gone":
            self._json(404, {"error": {"message": "no such model"}})
        elif mode == "boom":
            self._json(500, {"error": {"message": "internal"}})
        elif mode == "slow":
            time.sleep(2)
            self._json(200, _completion("terlambat"))
        elif mode == "empty":
            if streaming:
                self._sse([], finish=True)
            else:
                self._json(200, _completion(""))
        elif mode == "cut":
            self._sse(["Ha", "lo"], finish=False)  # putus tanpa [DONE]
        elif streaming:
            self._sse(["Ha", "lo ", "dunia"], finish=True)
        else:
            self._json(200, _completion("Halo dunia"))


@pytest.fixture(scope="session")
def fake_openai_url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}/v1"
    server.shutdown()
