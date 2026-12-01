"""Serve the exported site at its deployed base path for browser tests."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class Handler(SimpleHTTPRequestHandler):
    def translate_path(self, path):
        if path.startswith("/cabinet-ui/"):
            path = path.removeprefix("/cabinet-ui")
        return super().translate_path(path)


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1] / "out"
    ThreadingHTTPServer(("127.0.0.1", 4173), partial(Handler, directory=root)).serve_forever()
