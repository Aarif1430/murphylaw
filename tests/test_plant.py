"""Bugs may be planted anywhere in the project, and only ever in a copy of it."""

import subprocess
from pathlib import Path

import pytest

from murphylaw.plant import Stopped, plant

FILES = {
    ".gitignore": ".env\nlocal/\n",
    ".env": "SECRET=1\n",
    "local/data.txt": "1",
    "pyproject.toml": "[tool.pytest.ini_options]\n",
    "app/__init__.py": "",
    "app/shop.py": "def price(count: int) -> int:\n    return count * 10\n",
    "app/feature/__init__.py": "",
    "app/feature/tax.py": "def tax(amount: int) -> int:\n    return amount // 5\n",
    "app/feature/test_tax.py": "from .tax import tax\n\n\ndef test_tax():\n    assert tax(10) == 2\n",
    "tests/test_shop.py": "from app.shop import price\n\n\ndef test_price():\n    assert price(2) == 20\n",
}
SHOP = ("free", "app/shop.py", "count * 10", "0", "tests/test_shop.py")


def project(folder: Path, *bugs: tuple[str, ...], **more: str) -> Path:
    """A git repository with a feature in app/feature. Returns the feature's folder."""
    files = {**FILES, "app/feature/planted_bugs.py": f"BUGS = {list(bugs)!r}\n"}
    files |= {name.replace("__", "/") + ".py": text for name, text in more.items()}
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
    return folder / "app" / "feature"


def test_a_bug_elsewhere_in_the_project_is_caught_by_the_tests_it_names(tmp_path: Path) -> None:
    own = ("no tax", "tax.py", "amount // 5", "0")
    assert [result.outcome for result in plant(project(tmp_path, SHOP, own))] == ["caught", "caught"]


def test_a_bug_elsewhere_that_its_tests_do_not_look_at_is_missed(tmp_path: Path) -> None:
    (result,) = plant(project(tmp_path, SHOP[:4]))  # only the feature's own tests, which never use the shop
    assert result.outcome == "MISSED"


def test_the_copy_is_what_runs_when_the_project_is_installed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    feature = project(tmp_path / "real", ("free", "src/lib.py", "10", "0", "tests/test_lib.py"),
                      src__lib="PRICE = 10\n",
                      tests__test_lib="from lib import PRICE\n\n\ndef test_it():\n    assert PRICE == 10\n")  # fmt: skip
    monkeypatch.syspath_prepend(str(tmp_path / "real" / "src"))  # as an editable install does
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "real" / "src"))
    (result,) = plant(feature)
    assert result.outcome == "caught"


def test_ignored_files_stay_out_of_the_copy(tmp_path: Path) -> None:
    look = "from pathlib import Path\n\n\ndef test_it():\n    assert Path('.env').exists() or Path('local').exists()\n"
    with pytest.raises(Stopped, match="did not pass in a copy"):
        plant(project(tmp_path, (*SHOP[:4], "tests/test_look.py"), tests__test_look=look))


def test_tests_that_fail_without_a_bug_do_not_count_as_catching_it(tmp_path: Path) -> None:
    failing = "def test_it():\n    assert False\n"
    with pytest.raises(Stopped, match=r"did not pass in a copy[\s\S]*FAILED tests/test_no.py::test_it"):
        plant(project(tmp_path, SHOP, (*SHOP[:4], "tests/test_no.py"), tests__test_no=failing))


@pytest.mark.parametrize("tests", ["tests/nothing_here.py", "tests/test_empty.py"])
def test_tests_that_do_not_exist_stop_it(tmp_path: Path, tests: str) -> None:
    with pytest.raises(Stopped, match="did not pass in a copy"):
        plant(project(tmp_path, (*SHOP[:4], tests), tests__test_empty=""))


def test_a_file_outside_the_project_is_never_touched(tmp_path: Path) -> None:
    outside = tmp_path / "outside.py"
    outside.write_text("x = 1\n", encoding="utf-8")
    bugs = [("absolute", str(outside), "1", "2"), ("above", "../../../outside.py", "1", "2")]
    results = plant(project(tmp_path / "real", *bugs))
    assert [result.outcome for result in results] == ["UNCLEAR", "UNCLEAR"]
    assert outside.read_text(encoding="utf-8") == "x = 1\n"


def test_a_missing_or_ignored_file_is_unclear(tmp_path: Path) -> None:
    bugs = [("missing", "app/nothing.py", "1", "2"), ("ignored", "local/made.py", "1", "2")]
    results = plant(project(tmp_path, *bugs, local__made="x = 1\n"))
    assert [result.outcome for result in results] == ["UNCLEAR", "UNCLEAR"]


def test_an_entry_with_a_part_missing_stops_it(tmp_path: Path) -> None:
    with pytest.raises(Stopped, match="each entry"):
        plant(project(tmp_path, ("name", "tax.py", "amount")))


def test_the_project_stays_as_it_was(tmp_path: Path) -> None:
    feature = project(tmp_path, SHOP, ("absolute", str(tmp_path / "app/shop.py"), "count * 10", "0"))
    before = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    plant(feature)
    assert {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()} == before
