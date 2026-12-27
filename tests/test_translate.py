"""The translation must mean the same as the Python, and refuse what it does not know."""

import importlib
import runpy
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from murphylaw.translate import Translation, Unsupported

START = "from dataclasses import dataclass\n\n"
PIECES = (
    START
    + '''
LIMIT = 3
LOWEST: int = -LIMIT


@dataclass(frozen=True)
class Item:
    size: int
    price: int | None = None
    held: bool = False

    @property
    def cost(self) -> int:
        return 0 if self.price is None else self.size * self.price

    def beats(self, other: int, extra: int = LIMIT) -> bool:
        return self.cost > other + extra


def compare(a: int, b: int, c: int) -> bool:
    return a < b <= c or a == b != c or not (a > c)


def early(a: int, b: int, c: int) -> int:
    """Falls through some branches, and assigns names again."""
    result = a
    if a > b:
        result = result - b
        if b > c:
            return result * 2
    elif a == LOWEST:
        result = -c
    else:
        a = a + 1
    if result > c:
        return result
    return a - result


def missing(a: int, price: int | None, c: int) -> int:
    if price is None or a > price:
        return -1
    return price - a if not (c > price and a < c) else c


def both(a: int, price: int | None, c: int) -> int | None:
    found: int | None = None
    if price is not None and price > a:
        found = price
    return found if c > 0 else price


def same(a: int, price: int | None, c: int) -> bool:
    return price == a or (price != None) == (c > a)


def picked(items: tuple[Item, ...], a: int) -> list[int]:
    a = a + 1
    return [item.price + a for item in items if item.price is not None if item.price > a] + [a]


def hides(items: tuple[Item, ...], a: int) -> int:
    item = Item(a, a)
    return sum(item.size for item in items if not item.held) + item.size


def every(items: tuple[Item, ...], a: int) -> bool:
    return all(item.beats(a) or item.beats(other=a, extra=-a) for item in items if not item.held)


def some(items: tuple[Item, ...], a: int) -> bool:
    return any(all(other.size <= item.size for other in items) and item.cost > a for item in items)


def count(items: tuple[Item, ...], a: int) -> int:
    empty: list[int] = []
    return len([item for item in items if item == Item(a)]) + len(empty) + sum([a, a])
'''
)
NUMBERS = ["compare", "early"]
MAYBE = ["missing", "both", "same"]
ITEMS = ["picked", "hides", "every", "some", "count"]
small = st.integers(-6, 6)
items = st.lists(st.tuples(small, st.none() | small, st.booleans()), max_size=4)


@pytest.fixture(scope="module")
def pieces(tmp_path_factory: pytest.TempPathFactory):
    """The Python itself, and the same after Python -> Dafny -> Python."""
    if shutil.which("dafny") is None:
        pytest.skip("Dafny is not installed")
    folder: Path = tmp_path_factory.mktemp("pieces")
    (folder / "pieces.dfy").write_text(Translation(PIECES, "pieces").dafny(), encoding="utf-8")
    command = ["dafny", "translate", "py", "--include-runtime", "-o", "out", "pieces.dfy"]
    run = subprocess.run(command, check=False, cwd=folder, capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr
    sys.path.insert(0, str(folder / "out-py"))
    (folder / "original.py").write_text(PIECES, encoding="utf-8")
    ours = runpy.run_path(str(folder / "original.py"))
    yield ours, importlib.import_module("pieces"), importlib.import_module("_dafny")
    sys.path.pop(0)


def test_the_translation_answers_like_the_python(pieces) -> None:
    ours, theirs, dafny = pieces
    option = lambda value: theirs.Option_None() if value is None else theirs.Option_Some(value)
    seen = set()

    def agree(name: str, given: tuple, translated: tuple) -> None:
        mine, other = ours[name](*given), getattr(theirs.default__, name)(*translated)
        if name == "both":
            mine = option(mine)
        assert mine == (list(other) if isinstance(mine, list) else other), (name, given)
        seen.add((name, str(mine)))

    @settings(max_examples=1500, deadline=None, database=None)
    @given(small, small, small, st.none() | small, items)
    def run(a: int, b: int, c: int, price: int | None, listed: list) -> None:
        for name in NUMBERS:
            agree(name, (a, b, c), (a, b, c))
        for name in MAYBE:
            agree(name, (a, price, c), (a, option(price), c))
        made = tuple(ours["Item"](*each) for each in listed)
        same = dafny.SeqWithoutIsStrInference([theirs.Item_Item(s, option(p), h) for s, p, h in listed])
        for name in ITEMS:
            agree(name, (made, a), (same, a))

    run()
    for name in [*NUMBERS, *MAYBE, *ITEMS]:
        assert len({answer for each, answer in seen if each == name}) > 1, f"{name} always answered the same"


def in_function(line: str) -> str:
    return f"{START}def f(a: int, b: bool, c: int | None, d: list[int], e: tuple[int, ...]) -> int:\n    {line}\n"


@pytest.mark.parametrize(
    "code",
    [
        *map(
            in_function,
            [
                "return a // 2",  # rounds differently for negative numbers
                "return a % 2",
                "return a / 2",
                "return a ** 2",
                "return 1.5",
                "return b",
                "return a + b",
                "return a if a else 1",
                "return a or 1",
                "return c",
                "return c + 1",
                "return 1 if d == e else 2",  # never equal in Python, but both are sequences in Dafny
                "return 1 if b == 1 else 2",
                "return 1 if a in d else 2",
                "return 1 if a is None else 2",
                "return d[0]",
                "return max(d)",
                "return print(a)",
                "return sum(x for x in d for y in d)",
                "return sum(d, a)",
                "return f(a, b, c, d, e)",
                "return (x := a)",
                "return (lambda: a)()",
                "return a\n    a = 1",
                "a += 1\n    return a",
                "assert b\n    return a",
                "d.append(a)\n    return a",
                "for x in d:\n        return x\n    return a",
                "if b:\n        return a",
                "if b:\n        x = 1\n    return x",
                "sum = a\n    return sum",
                "f = a\n    return f",
                "var = a\n    return var",
                "global a\n    return a",
                "try:\n        return a\n    except ValueError:\n        return 1",
                "x = None\n    return a",
                "pass",
            ],
        ),
        "import os\n",
        "from dataclasses import dataclass as frozen\n",
        "x = print()\n",
        "if True:\n    x = 1\n",
        "x = 1\nx = 2\n",
        "def len(d: list[int]) -> int:\n    return 0\n",
        "def f(a) -> int:\n    return 1\n",
        "def f(a: int):\n    return 1\n",
        "def f(a: float) -> int:\n    return 1\n",
        "def f(*a: int) -> int:\n    return 1\n",
        "def f(*, a: int) -> int:\n    return 1\n",
        "def f(a: int) -> int:\n    return 1\n\n\ndef f(a: int) -> int:\n    return 2\n",
        "async def f(a: int) -> int:\n    return 1\n",
        "def wrap(a: int) -> int:\n    return a\n\n\n@wrap\ndef f(a: int) -> int:\n    return 1\n",
        "LIMIT = 1\n\n\ndef f(LIMIT: int) -> int:\n    return LIMIT\n",
        START + "@dataclass\nclass A:\n    a: int\n",
        START + "@dataclass(frozen=True, eq=False)\nclass A:\n    a: int\n",
        START + "class A:\n    a: int\n",
        START + "@dataclass(frozen=True)\nclass A(int):\n    a: int\n",
        START + "@dataclass(frozen=True)\nclass A:\n    a: int\n\n    def __eq__(self, b: int) -> bool:\n        return True\n",
        # In a class, LIMIT is its own field, not the constant.
        START + "LIMIT = 1\n\n\n@dataclass(frozen=True)\nclass A:\n    LIMIT: int = 3\n    b: int = LIMIT\n",
    ],
)  # fmt: skip
def test_what_it_does_not_know_is_refused(code: str) -> None:
    with pytest.raises(Unsupported, match="line "):
        Translation(code, "limits")
