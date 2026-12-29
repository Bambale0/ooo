"""Export only the reviewed standalone files to a new directory; never copy Git history."""
import argparse
from pathlib import Path

PUBLIC_FILES = (
    ".env.example", ".gitignore", "CHANGELOG.md", "CONTRACT.md", "CONTRIBUTING.md",
    "README.md", "README.ru.md", "SECURITY.md", "quickstart.py", "test_quickstart.py",
)


def export(destination: Path):
    root = Path(__file__).parent
    contents = {}
    for name in PUBLIC_FILES:
        path = root / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Expected a regular release file: {name}")
        contents[name] = path.read_bytes()
    destination.mkdir()
    for name, body in contents.items():
        (destination / name).write_bytes(body)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    export(parser.parse_args().destination)
