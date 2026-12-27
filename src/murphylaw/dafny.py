"""Runs Dafny, and accepts a proof only when nothing in it is failed, assumed or empty."""

import re
import subprocess
from pathlib import Path

from murphylaw.plant import Stopped

PROOF_SECONDS = 30  # for each lemma
VERIFIED = re.compile(r"finished with (\d+) verified, 0 errors\s*$")
FAILED = re.compile(r"finished with \d+ verified, [1-9]\d* errors?\b")
EMPTY_RULE = "ensures clause proved using contradictory assumptions"
NO_FINDINGS = "auditor completed with 0 findings"


class NotProved(Stopped):
    """Dafny understood it all, and could not prove a part."""


def verify(folder: Path, *sources: str) -> int:
    """How many parts were verified, in these files and the ones they include."""
    # Anything follows from conditions that cannot all be true, so a proof that rests on them says nothing.
    # Only a rule's own conclusion counts: single steps rest on them in every honest proof by contradiction.
    options = (
        "--warn-contradictory-assumptions",
        "--allow-warnings",
        "--verify-included-files",
        f"--verification-time-limit={PROOF_SECONDS}",
    )
    code, output = dafny(folder, "verify", *options, *sources)
    verified = VERIFIED.search(output)
    warnings = [line for line in output.splitlines() if "Warning: " in line]
    if any(EMPTY_RULE in line for line in warnings):
        raise Stopped(f"part of the proof is empty: its conditions can never all be true\n{output}")
    others = [line for line in warnings if "Warning: proved using contradictory assumptions" not in line]
    if code != 0 or others or verified is None or verified[1] == "0":
        raise (NotProved if FAILED.search(output) else Stopped)(f"the proof failed\n{output}")
    # `verify` accepts what is marked as an axiom, so ask separately whether anything is.
    code, output = dafny(folder, "audit", *sources)
    if code != 0 or NO_FINDINGS not in output:
        raise Stopped(f"the proof takes something on trust\n{output}")
    return int(verified[1])


def dafny(folder: Path, *arguments: str) -> tuple[int, str]:
    try:
        run = subprocess.run(
            ["dafny", *arguments], check=False, cwd=folder, capture_output=True, text=True, encoding="utf-8"
        )
    except FileNotFoundError:
        raise Stopped("Dafny is not installed; see https://dafny.org/latest/Installation") from None
    return run.returncode, (run.stdout + run.stderr).strip()
