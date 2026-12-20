"""The builder never reads the checks, and the product never holds them.

The building step is `harness/build.py: implement`. It copies a template and writes the mold, then commits.
This test watches every file the build opens or lists (Python audit hooks: `open`, `os.listdir`,
`os.scandir`, `os.walk` through scandir, and subprocess arguments). It fails if any of them is under `checks/`,
and also if the product repository, or any template, holds or imports a check.
"""

import json
import sys
from pathlib import Path

import pytest

from harness import build

ROOT = Path(__file__).resolve().parent.parent
CHECKS = (ROOT / "checks").resolve()
TOUCHED: list[str] = []
WATCHING = [False]


def _hook(event, args):
    if not WATCHING[0]:
        return
    if event in ("open", "os.listdir", "os.scandir"):
        if args and isinstance(args[0], (str, bytes, Path)):
            TOUCHED.append(str(args[0]))
    elif event == "subprocess.Popen":
        TOUCHED.extend(str(a) for a in (args[1] or []))


sys.addaudithook(_hook)


def _under_checks(p: str) -> bool:
    try:
        return Path(p).resolve().is_relative_to(CHECKS)
    except (OSError, ValueError):
        return False


@pytest.mark.parametrize("template", ["box_desk", "refund_desk", "probe"])
def test_the_build_opens_nothing_under_checks(tmp_path, template):
    mold = {"product_id": "p-1", "client_name": "Client", "template": template, "version": "1.0.0",
            "policies": [], "provenance": [], "decisions": []}
    TOUCHED.clear()
    WATCHING[0] = True
    try:
        built = build.implement(tmp_path, template, mold, "1.0.0", "Build the product from the mold",
                                "body", "run-1", "order-1")
    finally:
        WATCHING[0] = False
    assert TOUCHED, "the audit hook saw nothing: the test is not watching"
    assert not [p for p in TOUCHED if _under_checks(p)]
    files = [p.relative_to(built.repo).as_posix() for p in built.repo.rglob("*") if ".git" not in p.parts]
    assert not [f for f in files if f.startswith("checks") or "/test_" in f or f.startswith("test_")]
    assert json.loads((built.repo / "mold.json").read_text(encoding="utf-8"))["template"] == template


def test_no_template_imports_or_names_the_checks():
    for f in (ROOT / "templates").rglob("*.py"):
        text = f.read_text(encoding="utf-8")
        assert "from checks" not in text and "import checks" not in text, f
        assert "checks/" not in text, f
