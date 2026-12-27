"""Puts each bug from planted_bugs.py into a copy of the project. The tests must notice every one."""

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
LEFTOVERS = shutil.ignore_patterns("__pycache__", ".hypothesis", ".pytest_cache")


class Stopped(Exception):
    """Why a feature did not pass."""


@dataclass(frozen=True)
class Bug:
    name: str
    file: str  # from the feature's folder, or else from the project's
    right: str
    wrong: str
    tests: str | None = None  # from the project's folder; None: the feature's own tests


@dataclass(frozen=True)
class Planted:
    name: str
    outcome: str  # "caught", "MISSED", or "UNCLEAR" when nothing can be concluded
    detail: str = ""


def plant(feature: Path) -> list[Planted]:
    feature = feature.resolve()
    bugs = listed(feature)
    project = _project(feature)
    with ThreadPoolExecutor(AT_ONCE) as pool:
        # A test that fails in the copy anyway would seem to catch every bug, so try each without one.
        without = {tests: pool.submit(_run, project, feature, tests) for tests in {bug.tests for bug in bugs}}
        planted = [pool.submit(_try, project, feature, bug) for bug in bugs]
        for tests, run in without.items():
            code, output = run.result()
            if code != 0:
                pool.shutdown(cancel_futures=True)
                raise Stopped(
                    f"without any bug, {tests or 'the tests'} did not pass in a copy of the project\n"
                    "The copy holds this feature and what git would commit, so no ignored files.\n"
                    f"{output[-1500:]}"
                )
        return [result.result() for result in planted]


def listed(feature: Path) -> list[Bug]:
    file = feature / "planted_bugs.py"
    entries = runpy.run_path(str(file)).get("BUGS", []) if file.is_file() else []
    try:
        return [Bug(*entry) for entry in entries]
    except TypeError:
        raise Stopped(
            "each entry in planted_bugs.py is (name, file, right, wrong) or has tests as a fifth"
        ) from None


def _project(feature: Path) -> Path:
    """The git repository that holds the feature, or only the feature itself."""
    found = _git(feature, "rev-parse", "--show-toplevel")
    return Path(found.strip()).resolve() if found else feature


def _git(folder: Path, *arguments: str) -> str | None:
    try:
        run = subprocess.run(
            ["git", *arguments], check=False, cwd=folder, capture_output=True, text=True, encoding="utf-8"
        )
    except FileNotFoundError:
        return None
    return run.stdout if run.returncode == 0 else None


def _try(project: Path, feature: Path, bug: Bug) -> Planted:
    file = next((path for path in (feature / bug.file, project / bug.file) if path.is_file()), None)
    if file is None:
        return Planted(bug.name, "UNCLEAR", f"there is no {bug.file} in the feature or the project")
    file = file.resolve()
    if not file.is_relative_to(project):
        return Planted(bug.name, "UNCLEAR", f"{bug.file} is outside the project")
    code = file.read_text(encoding="utf-8")
    if code.count(bug.right) != 1:
        return Planted(
            bug.name, "UNCLEAR", f"its text is in {bug.file} {code.count(bug.right)} times, not once"
        )
    broken = code.replace(bug.right, bug.wrong)
    try:
        compile(broken, bug.file, "exec")
    except SyntaxError as error:
        return Planted(bug.name, "UNCLEAR", f"the broken code is not valid Python: {error}")
    returncode, output = _run(project, feature, bug.tests, (file.relative_to(project), broken))
    summary = output.rpartition("\n")[2]
    if returncode == 0:
        return Planted(bug.name, "MISSED")
    # Code that cannot even be loaded makes pytest report an error: no test noticed anything.
    if returncode != 1 or " error" in summary:
        return Planted(bug.name, "UNCLEAR", summary)
    return Planted(bug.name, "caught")


def _run(
    project: Path, feature: Path, tests: str | None, change: tuple[Path, str] | None = None
) -> tuple[int | None, str]:
    """Runs the tests in a fresh copy, with one file changed. Returns pytest's exit code and output."""
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder).resolve() / project.name
        _copy(project, feature, copy)
        if change is not None:
            file, broken = change
            if not (copy / file).is_file():
                return None, f"{file} is not in the copy, because git ignores it"
            (copy / file).write_text(broken, encoding="utf-8")
        command = [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-x",
            "-p",
            "no:cacheprovider",
            "--tb=no",
            tests or ".",
        ]
        environment = {
            **os.environ,
            "PYTHONPATH": _python_path(project, copy),
            "PYTHONDONTWRITEBYTECODE": "1",
            "HYPOTHESIS_STORAGE_DIRECTORY": f"{folder}/hypothesis",
        }
        try:
            run = subprocess.run(
                command,
                check=False,
                cwd=copy if tests else copy / feature.relative_to(project),
                env=environment,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired:
            return None, "the tests did not finish"
    return run.returncode, run.stdout.strip() or run.stderr.strip()


def _copy(project: Path, feature: Path, copy: Path) -> None:
    """The feature's folder, and everything else that git would commit: no secrets, data or environments."""
    if feature != project:
        listed = _git(project, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
        if listed is None:
            raise Stopped(f"git could not list the files of {project}")
        for name in filter(None, listed.split("\0")):
            source, target = project / name, copy / name
            if source.is_file() and not source.is_relative_to(feature):
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(source, target)
    shutil.copytree(feature, copy / feature.relative_to(project), ignore=LEFTOVERS, dirs_exist_ok=True)


def _python_path(project: Path, copy: Path) -> str:
    """Where Python looks for modules, with the project's folders replaced by the copy's.

    Without this, a project installed in its own environment would test the original code.
    """
    environment = Path(sys.prefix).resolve()
    paths = []
    for path in (Path(entry).resolve() for entry in sys.path if entry):
        if path.is_relative_to(project) and not path.is_relative_to(environment):
            paths.append(copy / path.relative_to(project))
    others = [entry for entry in os.environ.get("PYTHONPATH", "").split(os.pathsep) if entry]
    outside = [path for path in map(Path, others) if not path.resolve().is_relative_to(project)]
    return os.pathsep.join(
        str(path) for path in dict.fromkeys([*paths, *(path.resolve() for path in outside)])
    )
