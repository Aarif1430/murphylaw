"""The pipeline must stop whenever something is wrong, and must never call an unclear result a success."""

import shutil
from pathlib import Path

import pytest

from murphylaw.check import prove
from murphylaw.check import test as run_tests
from murphylaw.cli import run
from murphylaw.plant import Stopped, plant

needs_dafny = pytest.mark.skipif(shutil.which("dafny") is None, reason="Dafny is not installed")

GOOD_PROOF = "function Double(x: int): int { x + x }\nlemma Rule1(x: int) ensures Double(x) == 2 * x {}\n"
PYTHON = "def double(x: int) -> int:\n    return x + x\n"
TEST = "from double import double\n\n\ndef test_double() -> None:\n    assert double(3) == 6\n"
BUGS = 'BUGS = [("adds one", "double.py", "x + x", "x + x + 1")]\n'


def feature(folder: Path, **changed: str | None) -> Path:
    files: dict[str, str | None] = {
        "rules.md": "1. It doubles.\n\nStatus: APPROVED\n",
        "proof/double.dfy": GOOD_PROOF,
        "double.py": PYTHON,
        "test_double.py": TEST,
        "planted_bugs.py": BUGS,
    }
    names = {
        "rules": "rules.md",
        "proof": "proof/double.dfy",
        "tests": "test_double.py",
        "bugs": "planted_bugs.py",
    }
    files |= {names[key]: text for key, text in changed.items()}
    for name, text in files.items():
        if text is not None:
            (folder / name).parent.mkdir(exist_ok=True)
            (folder / name).write_text(text, encoding="utf-8")
    return folder


@needs_dafny
def test_a_good_feature_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(["check", str(feature(tmp_path))]) == 0
    output = capsys.readouterr().out
    assert "1 of 1 caught" in output
    assert "not approved" not in output
    assert (tmp_path / "proof" / "generated-py" / "module_.py").is_file()


@needs_dafny
def test_a_draft_is_pointed_out(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run(["check", str(feature(tmp_path, rules="Status: DRAFT, not APPROVED\n"))])
    assert "not approved yet" in capsys.readouterr().out


@pytest.mark.parametrize("missing", ["rules", "proof"])
def test_a_missing_part_stops_it(tmp_path: Path, capsys: pytest.CaptureFixture[str], missing: str) -> None:
    assert run(["check", str(feature(tmp_path, **{missing: None}))]) == 1
    assert "STOPPED: there is no" in capsys.readouterr().out


@needs_dafny
@pytest.mark.parametrize(
    "proof",
    [
        "lemma Rule1() ensures false {}",
        "lemma Rule1() ensures false { assume false; }",
        "lemma Rule1() ensures false { assume {:axiom} false; }",
        "lemma Rule1() ensures false",
        "lemma {:axiom} Rule1() ensures false",
        "lemma {:verify false} Rule1() ensures false {}",
        "lemma {:only} Other() {}\nlemma Rule1() ensures false {}",
        "method {:extern} Rule1() returns (x: int) ensures x > 0",
        "this is not Dafny",
        "// nothing to prove",
    ],
)
def test_a_proof_that_fails_or_cheats_is_refused(tmp_path: Path, proof: str) -> None:
    with pytest.raises(Stopped):
        prove(feature(tmp_path, proof=proof + "\n"))


@needs_dafny
@pytest.mark.parametrize("body", ["{}", "{ assert {:contradiction} false; }"])
def test_a_rule_that_can_never_apply_is_refused(tmp_path: Path, body: str) -> None:
    proof = f"lemma Rule1(x: int) requires x > 5 && x < 5 ensures x == 7 {body}\n"
    with pytest.raises(Stopped, match="can never all be true"):
        prove(feature(tmp_path, proof=proof))


@needs_dafny
def test_an_included_proof_is_verified_too(tmp_path: Path) -> None:
    folder = feature(tmp_path, proof='include "../elsewhere/wrong.dfy"\n' + GOOD_PROOF)
    (folder / "elsewhere").mkdir()
    (folder / "elsewhere" / "wrong.dfy").write_text("lemma Wrong() ensures false {}\n", encoding="utf-8")
    with pytest.raises(Stopped, match="the proof failed"):
        prove(folder)


@needs_dafny
def test_an_honest_proof_by_contradiction_passes(tmp_path: Path) -> None:
    # Dafny also warns about "index in range" here, which no marker can silence.
    steps = "if s[0] < 0 { assert s[0] == s[|s| - 1]; assert false; }"
    proof = f"lemma Rule1(s: seq<nat>) requires |s| == 1 ensures s[0] >= 0 {{ {steps} }}\n"
    assert prove(feature(tmp_path, proof=proof)) > 0


@needs_dafny
def test_other_warnings_still_stop_it(tmp_path: Path) -> None:
    without_a_body = GOOD_PROOF + "lemma Rule2() ensures false\n"
    with pytest.raises(Stopped, match="the proof failed"):
        prove(feature(tmp_path, proof=without_a_body))


@pytest.mark.parametrize("tests", [TEST.replace("6", "7"), "import nothing_here\n", None])
def test_failing_broken_or_missing_tests_stop_it(tmp_path: Path, tests: str | None) -> None:
    with pytest.raises(Stopped, match="the tests failed"):
        run_tests(feature(tmp_path, tests=tests))


@pytest.mark.parametrize(
    ("bug", "outcome"),
    [
        (("adds one", "double.py", "x + x", "x + x + 1"), "caught"),
        (("changes nothing", "double.py", "x + x", "2 * x"), "MISSED"),
        (("is not there", "double.py", "x - x", "x"), "UNCLEAR"),
        (("is there twice", "double.py", "x", "y"), "UNCLEAR"),
        (("is not Python", "double.py", "x + x", "x +"), "UNCLEAR"),
        (("cannot be loaded", "double.py", "def double", "import nothing_here\ndef double"), "UNCLEAR"),
    ],
)
def test_planted_bugs(tmp_path: Path, bug: tuple[str, str, str, str], outcome: str) -> None:
    (result,) = plant(feature(tmp_path, bugs=f"BUGS = [{bug!r}]\n"))
    assert result.outcome == outcome, result


@needs_dafny
@pytest.mark.parametrize("bugs", [None, "BUGS = []\n", BUGS.replace("x + x + 1", "2 * x")])
def test_missed_or_missing_bugs_stop_it(tmp_path: Path, bugs: str | None) -> None:
    assert run(["check", str(feature(tmp_path, bugs=bugs))]) == 1


def test_planting_leaves_the_feature_as_it_was(tmp_path: Path) -> None:
    folder = feature(tmp_path)
    before = {path: path.read_bytes() for path in folder.rglob("*") if path.is_file()}
    plant(folder)
    assert {path: path.read_bytes() for path in folder.rglob("*") if path.is_file()} == before
