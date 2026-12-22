"""Exercise the build mitigation on an isolated Pillow copy, never the developer installation."""

import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import PIL
import pytest

from ops.release import pillow_guard

ROOT = Path(__file__).resolve().parents[1]


def test_release_guard_precedes_narrow_audit_and_checks_final_image():
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    docker = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert ci.index("pillow_guard.py --strip") < ci.index("pip-audit --skip-editable")
    assert ci.count("--ignore-vuln") == 1
    assert "--ignore-vuln CVE-2026-137940" in ci
    check = 'docker run --rm -i --entrypoint python "$IMAGE_TAG" - --check < ops/release/pillow_guard.py'
    assert ci.index("docker build --tag") < ci.index(check)
    install = docker.index("pip install --no-cache-dir --prefix=/install --no-deps .")
    assert install < docker.index("pillow_guard.py --strip")
    assert docker.index("pillow_guard.py --strip") < docker.index("COPY --from=builder /install /usr/local")


def test_guard_expires_at_midnight_moscow_and_refuses_other_versions():
    pillow_guard.validate("13.0.0", datetime(2027, 1, 9, 20, 59, tzinfo=UTC))
    with pytest.raises(SystemExit, match="expired"):
        pillow_guard.validate("13.0.0", datetime(2027, 1, 9, 21, tzinfo=UTC))
    with pytest.raises(SystemExit, match="version"):
        pillow_guard.validate("13.1.0", datetime(2026, 12, 22, tzinfo=UTC))


def test_guard_removes_only_imagemath_and_rejects_reintroduction(tmp_path):
    package = tmp_path / "PIL"
    shutil.copytree(Path(PIL.__file__).parent, package)
    # Linux binary wheels load their bundled codecs relative to PIL/.
    for sibling in Path(PIL.__file__).parent.parent.glob("*illow.libs"):
        shutil.copytree(sibling, tmp_path / sibling.name)
    (package / "ImageMath.py").write_text("# simulated restored module\n")
    env = dict(os.environ, PYTHONPATH=str(tmp_path))
    script = ROOT / "ops/release/pillow_guard.py"

    def run(flag):
        return subprocess.run([sys.executable, "-S", str(script), flag], env=env, capture_output=True, timeout=15)

    assert run("--check").returncode != 0
    stripped = run("--strip")
    assert stripped.returncode == 0, stripped.stderr
    assert not list(package.glob("_imagingmath*"))
    assert not list(package.glob("ImageMath.*"))
    assert (package / "Image.py").is_file()
    assert run("--check").returncode == 0
    (package / "_imagingmath.py").touch()
    assert run("--check").returncode != 0
