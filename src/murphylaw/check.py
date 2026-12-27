"""Every step a feature must pass. Each one stops the run if it fails."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from murphylaw.plant import Stopped, plant

PROOF_SECONDS = 30  # for each lemma
APPROVED = re.compile(r"^Status: APPROVED\b", re.MULTILINE)
VERIFIED = re.compile(r"finished with (\d+) verified, 0 errors\s*$")
EMPTY_RULE = "ensures clause proved using contradictory assumptions"
NO_FINDINGS = "auditor completed with 0 findings"


def check(feature: Path) -> None:
    rules = feature / "rules.md"
    if not rules.is_file():
        raise Stopped(f"there is no {rules}")
    if not APPROVED.search(rules.read_text(encoding="utf-8")):
        _say("NOTE: rules.md is not approved yet")
    _say("1. The proof")
    _say(f"   {prove(feature)} parts verified, nothing assumed")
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


def prove(feature: Path) -> int:
    """Verifies proof/*.dfy, refuses anything taken on trust, and writes Python to proof/generated-py."""
    sources = sorted(str(path.relative_to(feature)) for path in (feature / "proof").glob("*.dfy"))
    if not sources:
        raise Stopped("there is no proof/*.dfy")
    # Anything follows from conditions that cannot all be true, so a proof that rests on them says nothing.
    # Only a rule's own conclusion counts: single steps rest on them in every honest proof by contradiction.
    options = (
        "--warn-contradictory-assumptions",
        "--allow-warnings",
        f"--verification-time-limit={PROOF_SECONDS}",
    )
    code, output = _dafny(feature, "verify", *options, *sources)
    verified = VERIFIED.search(output)
    warnings = [line for line in output.splitlines() if "Warning: " in line]
    if any(EMPTY_RULE in line for line in warnings):
        raise Stopped(f"part of the proof is empty: its conditions can never all be true\n{output}")
    others = [line for line in warnings if "Warning: proved using contradictory assumptions" not in line]
    if code != 0 or others or verified is None or verified[1] == "0":
        raise Stopped(f"the proof failed\n{output}")
    # `verify` accepts what is marked as an axiom, so ask separately whether anything is.
    code, output = _dafny(feature, "audit", *sources)
    if code != 0 or NO_FINDINGS not in output:
        raise Stopped(f"the proof takes something on trust\n{output}")
    shutil.rmtree(feature / "proof" / "generated-py", ignore_errors=True)
    code, output = _dafny(
        feature, "translate", "py", "--no-verify", "--include-runtime", "-o", "proof/generated", *sources
    )
    if code != 0 or not (feature / "proof" / "generated-py").is_dir():
        raise Stopped(f"Dafny could not write the Python version\n{output}")
    return int(verified[1])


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


def _dafny(feature: Path, *arguments: str) -> tuple[int, str]:
    try:
        run = subprocess.run(
            ["dafny", *arguments], check=False, cwd=feature, capture_output=True, text=True, encoding="utf-8"
        )
    except FileNotFoundError:
        raise Stopped("Dafny is not installed; see https://dafny.org/latest/Installation") from None
    return run.returncode, (run.stdout + run.stderr).strip()


def _say(text: str) -> None:
    print(text, flush=True)
