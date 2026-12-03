"""
The Vercel `api` service installs from requirements.txt, and only from it.

3 December 2026: Vercel installed from pyproject.toml (base dependencies, no
extras) and the API died at import with `No module named 'fastapi'`. The fix
lists the API's dependencies explicitly in requirements.txt and keeps
pyproject.toml out of the upload. An explicit list is a copy, and a copy goes
stale in silence: these tests are what makes it fail loudly instead.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _name(requirement: str) -> str:
    """`psycopg[binary]>=3.2,<4` -> `psycopg`, normalised as pip does."""
    return re.split(r"[\[<>=!~; ]", requirement.strip(), maxsplit=1)[0].lower().replace("_", "-")


def _pinned(path: Path) -> dict[str, str]:
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        m = re.match(r"^([A-Za-z0-9_.\-]+)(\[[^\]]*\])?==([^\s;]+)", line)
        if m:
            out[m.group(1).lower().replace("_", "-")] = m.group(3)
    return out


def test_requirements_cover_what_the_api_needs_at_the_locked_versions() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    needed = {_name(r) for r in project["dependencies"]}
    for extra in ("api", "auth"):
        needed |= {_name(r) for r in project["optional-dependencies"][extra]}

    vercel = _pinned(ROOT / "requirements.txt")
    lock = _pinned(ROOT / "requirements.lock")

    missing = sorted(needed - set(vercel))
    assert not missing, f"requirements.txt lacks what the API needs: {missing}"
    drift = {n: (v, lock.get(n)) for n, v in vercel.items() if lock.get(n) != v}
    assert not drift, f"requirements.txt differs from requirements.lock: {drift}"


def test_pyproject_is_not_uploaded_to_vercel() -> None:
    """With pyproject.toml in the upload Vercel ignores requirements.txt."""
    allowed = [line.strip() for line in (ROOT / ".vercelignore").read_text(encoding="utf-8").splitlines()]
    assert "!pyproject.toml" not in allowed
    assert "!requirements.txt" in allowed


def test_the_vercel_entrypoint_finds_goalmodel_without_installing_it() -> None:
    text = (ROOT / "backend" / "vercel_app.py").read_text(encoding="utf-8")
    assert '/ "src"' in text and "sys.path.insert" in text
