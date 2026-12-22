"""Temporary build-only containment of CVE-2026-137940. Remove with the upstream update."""

import argparse
import importlib
from datetime import UTC, datetime
from importlib.util import find_spec
from pathlib import Path

import PIL

# 2027-01-10 00:00 Europe/Moscow. Never enforce a release deadline at service startup.
EXPIRY = datetime(2027, 1, 9, 21, tzinfo=UTC)


def validate(version: str, now: datetime) -> None:
    if now >= EXPIRY:
        raise SystemExit("Pillow mitigation expired: review upstream release and both lock files")
    if version != "13.0.0":
        raise SystemExit("Unexpected Pillow version: remove or review temporary mitigation")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--strip", action="store_true", help="only for a disposable CI install or image builder")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    validate(PIL.__version__, datetime.now(UTC))
    root = Path(PIL.__file__).resolve().parent
    if root.name != "PIL":
        raise SystemExit("Unexpected package location")
    for folder in (root, root / "__pycache__"):
        if folder.is_symlink():
            raise SystemExit("Unexpected link in Pillow install")
        for stem in ("ImageMath", "_imagingmath"):
            for path in folder.glob(stem + ".*"):
                if not args.strip or path.is_symlink() or not path.is_file():
                    raise SystemExit("ImageMath component still present or unsafe to remove")
                path.unlink()
    importlib.invalidate_caches()
    if any(find_spec(name) is not None for name in ("PIL.ImageMath", "PIL._imagingmath")):
        raise SystemExit("ImageMath still importable")
    from PIL import Image, ImageFile

    if not ImageFile.ImageFile or Image.new("RGB", (1, 1)).size != (1, 1):
        raise SystemExit("Pillow smoke failed")
    print("Pillow 13.0.0: ImageMath absent, basic image support available")


if __name__ == "__main__":
    main()
