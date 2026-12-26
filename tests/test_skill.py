"""`npx skills add` finds the skill by its folder and reads the name and description at the top of the file."""

from pathlib import Path

SKILL = Path(__file__).parent.parent / "skills" / "murphylaw" / "SKILL.md"


def test_the_skill_can_be_installed() -> None:
    start, header, body = SKILL.read_text(encoding="utf-8").split("---\n", 2)
    fields = dict(line.split(": ", 1) for line in header.splitlines())
    assert start == ""
    assert fields.keys() == {"name", "description"}
    assert fields["name"] == SKILL.parent.name
    assert ": " not in fields["description"]  # it would no longer be valid YAML
    assert body.strip()
