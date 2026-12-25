"""Puts each bug from planted_bugs.py into a copy of the feature. The tests must notice every one."""

import os
import runpy
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

AT_ONCE = 4
TIMEOUT_SECONDS = 300


@dataclass(frozen=True)
class Planted:
    name: str
    outcome: str  # "caught", "MISSED", or "UNCLEAR" when nothing can be concluded
    detail: str = ""


def plant(feature: Path) -> list[Planted]:
    """The tests must already pass without any bug; `check` makes sure of that first."""
    listed = feature / "planted_bugs.py"
    bugs = runpy.run_path(str(listed)).get("BUGS", []) if listed.is_file() else []
    with ThreadPoolExecutor(AT_ONCE) as pool:
        return list(pool.map(lambda bug: _try(feature, *bug), bugs))


def _try(feature: Path, name: str, file: str, right: str, wrong: str) -> Planted:
    code = (feature / file).read_text(encoding="utf-8")
    if code.count(right) != 1:
        return Planted(name, "UNCLEAR", f"its text is in {file} {code.count(right)} times, not once")
    broken = code.replace(right, wrong)
    try:
        compile(broken, file, "exec")
    except SyntaxError as error:
        return Planted(name, "UNCLEAR", f"the broken code is not valid Python: {error}")
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "feature"
        shutil.copytree(feature, copy, ignore=shutil.ignore_patterns("__pycache__", ".hypothesis"))
        (copy / file).write_text(broken, encoding="utf-8")
        command = [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "--tb=no", "."]
        environment = {
            **os.environ,
            "PYTHONDONTWRITEBYTECODE": "1",
            "HYPOTHESIS_STORAGE_DIRECTORY": f"{folder}/hypothesis",
        }
        try:
            run = subprocess.run(
                command,
                check=False,
                cwd=copy,
                env=environment,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired:
            return Planted(name, "UNCLEAR", "the tests did not finish")
    summary = run.stdout.strip().rpartition("\n")[2]
    if run.returncode == 0:
        return Planted(name, "MISSED")
    # Code that cannot even be loaded makes pytest report an error: no test noticed anything.
    if run.returncode != 1 or " error" in summary:
        return Planted(name, "UNCLEAR", summary)
    return Planted(name, "caught")
