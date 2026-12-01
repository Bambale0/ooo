"""Replay actual test-account HTML and contract responses captured by pytest."""
import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


FRONTEND = Path(__file__).resolve().parents[1]
FIXTURES = Path(os.environ["CULT_FIXTURES_DIR"]).resolve()
STATIC = FRONTEND.parent / "app" / "api" / "static"
FONT_NAMES = ("inter", "playfair-display", "jetbrains-mono")


class Handler(SimpleHTTPRequestHandler):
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
