"""Every step a feature must pass. Each one stops the run if it fails."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from murphylaw.dafny import dafny, verify
from murphylaw.match import matched, refuse_bugs
from murphylaw.plant import Stopped, plant

APPROVED = re.compile(r"^Status: APPROVED\b", re.MULTILINE)


def check(feature: Path) -> None:
    rules = feature / "rules.md"
    if not rules.is_file():
        raise Stopped(f"there is no {rules}")
    if not APPROVED.search(rules.read_text(encoding="utf-8")):
        _say("NOTE: rules.md is not approved yet")
    _say("1. The proof")
    _say(f"   {prove(feature)} parts verified, nothing assumed")
    files = matched(feature)
    for file, functions in files.items():
        _say(f"   {file}: the same answers for every input, in all {functions} of its functions")
    if not files:
        _say("   nothing in proof/matches, so the Python is only compared with it, not proved to match")
    _say("2. The Python, against the proof and against what can go wrong")
    _say(f"   {test(feature)}")
    _say("3. Planted bugs")
    results = plant(feature)
    for result in results:
        _say(f"   {result.outcome:<7} {result.name}{f': {result.detail}' if result.detail else ''}")
    if not results:
        raise Stopped("planted_bugs.py lists no bugs")
    if missed := [result for result in results if result.outcome != "caught"]:
        raise Stopped(f"{len(missed)} of {len(results)} planted bugs were not caught")
    _say(f"   {len(results)} of {len(results)} caught")
    for file in files:
        _say(f"   {file}: the proof refuses {refuse_bugs(feature, file)} of them too")


def prove(feature: Path) -> int:
    """Verifies proof/*.dfy, refuses anything taken on trust, and writes Python to proof/generated-py."""
    sources = sorted(str(path.relative_to(feature)) for path in (feature / "proof").glob("*.dfy"))
    if not sources:
        raise Stopped("there is no proof/*.dfy")
    verified = verify(feature, *sources)
    shutil.rmtree(feature / "proof" / "generated-py", ignore_errors=True)
    code, output = dafny(
        feature, "translate", "py", "--no-verify", "--include-runtime", "-o", "proof/generated", *sources
    )
    if code != 0 or not (feature / "proof" / "generated-py").is_dir():
        raise Stopped(f"Dafny could not write the Python version\n{output}")
    return verified


def test(feature: Path) -> str:
    """Runs the feature's tests; returns pytest's last line."""
    with tempfile.TemporaryDirectory() as scratch:
        command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=short", "."]
        environment = {
            **os.environ,
            "PYTHONDONTWRITEBYTECODE": "1",
            "HYPOTHESIS_STORAGE_DIRECTORY": scratch,
        }
        run = subprocess.run(
            command,
            check=False,
            cwd=feature,
            env=environment,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
    output = (run.stdout + run.stderr).strip()
    if run.returncode != 0:
        raise Stopped(f"the tests failed\n{output}")
    return output.rpartition("\n")[2]


def _say(text: str) -> None:
    print(text, flush=True)
