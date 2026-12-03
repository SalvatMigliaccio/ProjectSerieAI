"""
Entry point for Vercel's `api` service. Nothing else should import it.

Vercel wants a FILE as entrypoint, not a `module:attribute` string: given
`backend.api:app` it looks for `backend/api.py`, which does not exist — the
API is the package `backend/api/`. Pointing it at `backend/api/__init__.py`
would load that file outside its package and break its relative imports
(`from . import routes, store`). This file re-exports the same `app` with an
absolute import, so the package is imported exactly as uvicorn imports it.
"""

import sys
from pathlib import Path

# ON VERCEL `goalmodel` IS NOT INSTALLED (3 December 2026). pyproject.toml is
# not uploaded (see requirements.txt for why), so nothing pip-installs the
# package; its source sits in backend/src. Putting that folder on the path is
# what `pip install -e .` does with `where = ["backend/src", "."]`.
_SRC = Path(__file__).resolve().parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from backend.api import app  # noqa: E402

__all__ = ["app"]
