"""Proves that the Python for production gives the same answers as the proved decisions, for every input.

For `limits.py`, the proof is `proof/matches/limits.dfy`: one lemma `Same_<function>` for each function.
"""

import re
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from murphylaw.dafny import FAILED, VERIFIED, NotProved, dafny, verify
from murphylaw.plant import AT_ONCE, Stopped, listed
from murphylaw.translate import Translation, Unsupported

COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.DOTALL)
NEXT = re.compile(r"\b(?:lemma|function|predicate|method|const|datatype|module|type|class)\b")


def matched(feature: Path) -> dict[str, int]:
    """The Python files that are proved to match, with how many functions each has."""
    files = {}
    for proof in sorted((feature / "proof" / "matches").glob("*.dfy")):
        name = f"{proof.stem}.py"
        if not (feature / name).is_file():
            raise Stopped(f"proof/matches/{proof.name} is about {name}, which does not exist")
        code = (feature / name).read_text(encoding="utf-8")
        translation = _match(feature, name, code)
        for function in _empty(feature, translation):
            raise Stopped(f"in proof/matches/{proof.name}, Same_{function} holds whatever {function} answers")
        files[name] = len(translation.all)
    return files


def refuse_bugs(feature: Path, file: str) -> int:
    """How many planted bugs in this file there are. The proof must fail with each, or it proves too little."""
    code = (feature / file).read_text(encoding="utf-8")
    bugs = [bug for bug in listed(feature) if (feature / bug.file).resolve() == (feature / file).resolve()]
    if not bugs:
        raise Stopped(f"no planted bug is in {file}, so nothing shows that its proof would notice one")

    def outcome(broken: str) -> str:
        with tempfile.TemporaryDirectory() as folder:
            shutil.copytree(feature / "proof", Path(folder) / "proof")
            try:
                _match(Path(folder), file, broken)
            except NotProved:
                return ""
            except Stopped as stopped:
                return f"nothing can be concluded: {stopped}"
            return "the proof accepts it"

    with ThreadPoolExecutor(AT_ONCE) as pool:
        outcomes = pool.map(outcome, [code.replace(bug.right, bug.wrong) for bug in bugs])
        wrong = [f"{bug.name}: {problem}" for bug, problem in zip(bugs, outcomes, strict=True) if problem]
    if wrong:
        raise Stopped(f"the proof about {file} does not refuse every planted bug\n" + "\n".join(wrong))
    return len(bugs)


def _match(feature: Path, file: str, code: str) -> Translation:
    name = file.removesuffix(".py")
    try:
        translation = Translation(code, name)
    except (Unsupported, SyntaxError) as problem:
        raise Stopped(f"{file} cannot be translated to Dafny: {problem}") from None
    generated = feature / "proof" / "generated-dfy" / f"{name}.dfy"
    generated.parent.mkdir(exist_ok=True)
    generated.write_text(translation.dafny(), encoding="utf-8")
    proof = feature / "proof" / "matches" / f"{name}.dfy"
    _covers(COMMENT.sub(" ", proof.read_text(encoding="utf-8")), translation, proof.name)
    # The generated file is named too, so that a proof which includes another one instead cannot pass.
    verify(feature, *_sources(name))
    return translation


def _sources(name: str) -> tuple[str, str]:
    return f"proof/generated-dfy/{name}.dfy", f"proof/matches/{name}.dfy"


def _empty(feature: Path, translation: Translation) -> list[str]:
    """The functions whose lemma says nothing about them."""
    with ThreadPoolExecutor(AT_ONCE) as pool:
        runs = {each: pool.submit(_says_nothing, feature, translation, each) for each in translation.all}
        return [function for function, run in runs.items() if run.result()]


def _says_nothing(feature: Path, translation: Translation, function: str) -> bool:
    """Whether the lemma about a function holds whatever that function answers, as `f(x) == f(x)` does."""
    with tempfile.TemporaryDirectory() as folder:
        shutil.copytree(feature / "proof", Path(folder) / "proof")
        generated, proof = _sources(translation.module)
        (Path(folder) / generated).write_text(translation.without_body(function), encoding="utf-8")
        only = f"--filter-symbol=Same_{function}."  # the dot: not names that only start like this
        _, output = dafny(Path(folder), "verify", "--allow-warnings", only, generated, proof)
    if FAILED.search(output):
        return False
    if VERIFIED.search(output):
        return True
    raise Stopped(f"it is not clear whether Same_{function} says anything\n{output}")


def _covers(proof: str, translation: Translation, where: str) -> None:
    """Every function has a lemma about a call with any input, and no condition limits it."""
    if not translation.all:
        raise Stopped(f"{translation.module}.py has no functions to prove anything about")
    for function in translation.all:
        parameters, call = translation.signature(function)
        wanted = f"lemma Same_{function}{parameters}\n  ensures {call} == ..."
        start = re.search(rf"\blemma\s+Same_{function}\b", proof)
        if start is None:
            raise Stopped(
                f"proof/matches/{where} has no lemma about {function}. It has to start like this:\n{wanted}"
            )
        rest = proof[start.end() :]
        following = NEXT.search(rest)
        lemma = "".join((rest[: following.start()] if following else rest).split())
        given, _, statement = lemma.partition("{")[0].partition("ensures")
        if (
            given != "".join(parameters.split())
            or "".join(call.split()) not in statement
            or "requires" in lemma
        ):
            raise Stopped(f"in proof/matches/{where}, Same_{function} has to be about every input:\n{wanted}")
