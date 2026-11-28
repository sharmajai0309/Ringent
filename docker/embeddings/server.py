"""A small local embedding model behind an OpenAI-style /v1/embeddings address."""

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fastembed import TextEmbedding

MODEL = os.environ["EMBEDDING_MODEL"]
# The database column has 1536 dimensions. Zeros at the end change no cosine similarity,
# so this model (384) needs no migration, and OpenAI can replace it by re-processing.
COLUMN_SIZE = 1536
MAX_BODY_BYTES = int(os.getenv("MAX_BODY_BYTES", str(2 * 1024 * 1024)))
MAX_TEXTS = int(os.getenv("MAX_TEXTS", "128"))
MAX_TEXT_CHARS = int(os.getenv("MAX_TEXT_CHARS", "8000"))
# Optional shared secret; when set, callers send it as a bearer token.
TOKEN = os.getenv("EMBEDDINGS_TOKEN", "")

model = TextEmbedding(MODEL, cache_dir="/models", threads=int(os.getenv("THREADS", "2")))


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        self._send(200, {"status": "ok", "model": MODEL})

    def do_POST(self) -> None:
        # Reachable only inside the compose network, but still bounded and checked: no size, count or
        # shape of input should be able to stop the model that every knowledge base search depends on.
        if TOKEN and self.headers.get("Authorization") != f"Bearer {TOKEN}":
            return self._send(401, {"error": "unauthorized"})
        try:
            length = int(self.headers.get("Content-Length", "-1"))
        except ValueError:
            length = -1
        if length < 0 or length > MAX_BODY_BYTES:
            return self._send(413, {"error": "request too large"})
        try:
            request = json.loads(self.rfile.read(length))
            given = request["input"]
            texts = given if isinstance(given, list) else [given]
            if not texts or len(texts) > MAX_TEXTS or not all(isinstance(t, str) for t in texts):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            return self._send(400, {"error": "input must be a string or a list of up to %d strings" % MAX_TEXTS})
        texts = [t[:MAX_TEXT_CHARS] for t in texts]
        data = [
            {
                "object": "embedding",
                "index": i,
                "embedding": v.tolist() + [0.0] * (COLUMN_SIZE - len(v)),
            }
            for i, v in enumerate(model.embed(texts))
        ]
        self._send(
            200,
            {
                "object": "list",
                "model": MODEL,
                "data": data,
                "usage": {"prompt_tokens": 0, "total_tokens": 0},
            },
        )

    def log_message(self, *args) -> None:
        pass


ThreadingHTTPServer(("0.0.0.0", 8020), Handler).serve_forever()
