"""The proof that the production Python matches must cover all of it, and say something."""

import shutil
from pathlib import Path

import pytest

from murphylaw.cli import run
from murphylaw.match import matched, refuse_bugs
from murphylaw.plant import Stopped

pytestmark = pytest.mark.skipif(shutil.which("dafny") is None, reason="Dafny is not installed")

PROOF = "function Double(x: int): int { x + x }\nlemma Rule1(x: int) ensures Double(x) == 2 * x {}\n"
PYTHON = "def double(x: int) -> int:\n    return 2 * x\n"
INCLUDES = 'include "../double.dfy"\ninclude "../generated-dfy/double.dfy"\n'
SAME = "lemma Same_double(x: int)\n  ensures double.double(x) == Double(x)\n{}\n"
TEST = "from double import double\n\n\ndef test_double() -> None:\n    assert double(3) == 6\n"
BUGS = 'BUGS = [("adds one", "double.py", "2 * x", "2 * x + 1")]\n'


def feature(folder: Path, same: str = SAME, python: str = PYTHON, bugs: str = BUGS) -> Path:
    files = {
        "rules.md": "1. It doubles.\n\nStatus: APPROVED\n",
        "proof/double.dfy": PROOF,
        "proof/matches/double.dfy": INCLUDES + same,
        "double.py": python,
        "test_double.py": TEST,
        "planted_bugs.py": bugs,
    }
    for name, text in files.items():
        (folder / name).parent.mkdir(exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")
    return folder


def test_a_match_is_reported(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(["check", str(feature(tmp_path))]) == 0
    output = capsys.readouterr().out
    assert "double.py: the same answers for every input" in output
    assert "the proof refuses 1 of them too" in output


@pytest.mark.parametrize(
    ("same", "problem"),
    [
        ("", "no lemma about double"),
        ("// " + SAME.replace("\n", " "), "no lemma about double"),
        ("lemma Same_double_(x: int) ensures double.double(x) == Double(x) {}", "no lemma about double"),
        ("lemma Same_double(x: int) requires x > 0 ensures double.double(x) == Double(x) {}", "every input"),
        ("lemma Same_double(x: nat) ensures double.double(x) == Double(x) {}", "every input"),
        ("lemma Same_double(x: int) ensures double.double(1) == Double(1) {}", "every input"),
        ("lemma Same_double(x: int) ensures true { assert double.double(x) == Double(x); }", "every input"),
        ("lemma Same_double(x: int) ensures double.double(x) == double.double(x) {}", "holds whatever"),
        ("lemma Same_double(x: int) ensures double.double(x) == Double(x) || true {}", "holds whatever"),
        ("lemma Same_double(x: int) ensures double.double(x) == Double(x) + 1 {}", "the proof failed"),
        (
            "lemma Same_double(x: int) ensures double.double(x) == Double(x) { assume false; }",
            "on trust|failed|empty",
        ),
        (
            "lemma {:axiom} Same_double(x: int) ensures double.double(x) == Double(x)",
            "no lemma about|on trust",
        ),
    ],
)
def test_a_proof_that_says_too_little_is_refused(tmp_path: Path, same: str, problem: str) -> None:
    with pytest.raises(Stopped, match=problem):
        matched(feature(tmp_path, same=same))


def test_a_mistake_in_the_python_is_refused(tmp_path: Path) -> None:
    with pytest.raises(Stopped, match="the proof failed"):
        matched(feature(tmp_path, python=PYTHON.replace("2 * x", "2 * x if x != 123456789 else 0")))


def test_python_without_a_translation_is_refused(tmp_path: Path) -> None:
    with pytest.raises(Stopped, match="line 2"):
        matched(feature(tmp_path, python=PYTHON.replace("2 * x", "x // 1 * 2")))


def test_every_function_and_method_needs_a_lemma(tmp_path: Path) -> None:
    more = PYTHON + "\n\ndef triple(x: int) -> int:\n    return 3 * x\n"
    with pytest.raises(Stopped, match="no lemma about triple"):
        matched(feature(tmp_path, python=more))


def test_the_proof_has_to_refuse_the_planted_bugs(tmp_path: Path) -> None:
    only_small = "lemma Same_double(x: int) ensures x < 100 ==> double.double(x) == Double(x) {}"
    late = 'BUGS = [("large numbers", "double.py", "2 * x", "2 * x if x < 100 else 0")]\n'
    folder = feature(tmp_path, same=only_small, bugs=late)
    matched(folder)
    with pytest.raises(Stopped, match="large numbers: the proof accepts it"):
        refuse_bugs(folder, "double.py")


@pytest.mark.parametrize(
    "bug", ['("x", "test_double.py", "6", "7")', '("x", "double.py", "2 * x", "x // 1")']
)
def test_bugs_that_show_nothing_stop_it(tmp_path: Path, bug: str) -> None:
    folder = feature(tmp_path, bugs=f"BUGS = [{bug}]\n")
    matched(folder)
    with pytest.raises(Stopped):
        refuse_bugs(folder, "double.py")
