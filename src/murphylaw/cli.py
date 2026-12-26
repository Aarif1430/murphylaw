"""The `murphylaw` command."""

import argparse
import sys
from pathlib import Path

from murphylaw.check import check
from murphylaw.plant import Stopped


def main() -> None:
    sys.exit(run(sys.argv[1:]))


def run(arguments: list[str]) -> int:
    """0: every step passed. 1: one did not. argparse exits with 2 on wrong usage."""
    parser = argparse.ArgumentParser(prog="murphylaw", description=__import__("murphylaw").__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    text = "prove the decisions, test the Python against them, and check that the tests notice planted bugs"
    command = commands.add_parser("check", help=text, description=text)
    command.add_argument("features", nargs="+", type=Path, help="folders that hold a rules.md")
    good = True
    for feature in parser.parse_args(arguments).features:
        print(feature, flush=True)
        try:
            check(feature.resolve())
        except Stopped as stopped:
            print(f"STOPPED: {stopped}", flush=True)
            good = False
        else:
            print("ALL PASSED", flush=True)
    return 0 if good else 1
