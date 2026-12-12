"""Every chat helper must import under macOS's stock /usr/bin/python3 (3.9).

The packaged app's chat agent runs `python3 <helper>.py` and usually gets the
system interpreter first on PATH. A helper that only works on 3.10+ (e.g. an
unguarded `X | None` annotation) crashes there, and the agent burns its first
turns hunting for another Python — or worse, reads the mode files directly and
skips the owner's private overrides. Skipped where no 3.9 interpreter exists.
"""

import pathlib
import shutil
import subprocess

import pytest

CHATCTX = pathlib.Path(__file__).resolve().parents[1]
HELPERS = sorted(p.name for p in CHATCTX.glob("*.py"))


def _stock_python() -> str | None:
    candidates = [c for c in ("/usr/bin/python3", shutil.which("python3.9")) if c]
    for candidate in candidates:
        if not pathlib.Path(candidate).exists():
            continue
        out = subprocess.run([candidate, "-c", "import sys; print(sys.version_info[:2] < (3, 10))"],
                             capture_output=True, text=True)
        if out.stdout.strip() == "True":
            return candidate
    return None


STOCK = _stock_python()


@pytest.mark.skipif(STOCK is None, reason="no Python < 3.10 on this machine")
@pytest.mark.parametrize("helper", HELPERS)
def test_helper_imports_on_stock_python(helper):
    assert STOCK is not None
    code = (
        "import importlib.util, sys; "
        f"spec = importlib.util.spec_from_file_location('m', {str(CHATCTX / helper)!r}); "
        "m = importlib.util.module_from_spec(spec); sys.modules['m'] = m; spec.loader.exec_module(m)"
    )
    result = subprocess.run([STOCK, "-c", code], capture_output=True, text=True, cwd=CHATCTX)
    assert result.returncode == 0, result.stderr
