"""Replay actual test-account HTML and contract responses captured by pytest."""
import os
import re
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

FRONTEND = Path(__file__).resolve().parents[1]
FIXTURES = Path(os.environ["CULT_FIXTURES_DIR"]).resolve()
STATIC = FRONTEND.parent / "app" / "api" / "static"
FONT_NAMES = ("inter", "playfair-display", "jetbrains-mono")


class Handler(SimpleHTTPRequestHandler):
    def send_head(self):
        self._remaining = None
        path = Path(self.translate_path(self.path))
        requested = self.headers.get("Range", "")
        match = re.fullmatch(r"bytes=(\d+)-(\d*)", requested)
        if path.suffix == ".mp4" and path.is_file() and match:
            size = path.stat().st_size
            start = int(match[1])
            end = min(int(match[2]) if match[2] else size - 1, size - 1)
            if start >= size or end < start:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return None
            stream = path.open("rb")
            stream.seek(start)
            self._remaining = end - start + 1
            self.send_response(206)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Content-Length", str(self._remaining))
            self.end_headers()
            return stream
        return super().send_head()

    def copyfile(self, source, outputfile):
        if self._remaining is None:
            return super().copyfile(source, outputfile)
        while self._remaining:
            chunk = source.read(min(self._remaining, 65536))
            if not chunk:
                break
            outputfile.write(chunk)
            self._remaining -= len(chunk)

    def translate_path(self, path):
        pathname = urlsplit(path).path
        if pathname == "/cabinet/playground/catalog":
            return str(FIXTURES / "playground-catalog.json")
        if pathname.startswith("/ui/"):
            asset = pathname.removeprefix("/ui/")
            if "/" not in asset:
                for family in FONT_NAMES:
                    if asset in (f"{family}-latin-wght-normal.woff2", f"{family}-cyrillic-wght-normal.woff2"):
                        return str(FRONTEND / "node_modules" / "@fontsource-variable" / family / "files" / asset)
                return str(STATIC / asset)
        return super().translate_path(path)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 4174), partial(Handler, directory=FIXTURES)).serve_forever()
