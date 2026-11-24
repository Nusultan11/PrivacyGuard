"""Development agent skills: Agent Skills format, Claude Code registration, links (E2 only)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CANONICAL = ROOT / ".agents" / "skills"
CLAUDE = ROOT / ".claude" / "skills"
NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
LINK = re.compile(r"\]\(([^)#]+)(?:#[^)]*)?\)")


def _split(path: Path) -> tuple[str, dict[str, str], str]:
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), path
    front, body = text[4:].split("\n---\n", 1)
    fields = dict(line.split(": ", 1) for line in front.splitlines())
    return front, fields, body


def _skills() -> list[Path]:
    return sorted(path for path in CANONICAL.iterdir() if path.is_dir())


def test_canonical_skills_follow_the_agent_skills_format():
    assert _skills()
    for skill in _skills():
        _, fields, body = _split(skill / "SKILL.md")
        assert set(fields) == {"name", "description"}, skill.name
        assert fields["name"] == skill.name and len(skill.name) <= 64 and NAME.match(skill.name)
        assert 0 < len(fields["description"]) <= 1024 and ". Use " in fields["description"]
        assert len(body.split()) <= 400, f"{skill.name}: keep the procedure short"


def test_every_skill_is_registered_for_claude_code_with_identical_front_matter():
    assert sorted(p.name for p in CLAUDE.iterdir()) == [p.name for p in _skills()]
    for skill in _skills():
        front, _, _ = _split(skill / "SKILL.md")
        stub_front, _, stub_body = _split(CLAUDE / skill.name / "SKILL.md")
        assert stub_front == front, skill.name
        assert f"(../../../.agents/skills/{skill.name}/SKILL.md)" in stub_body


def test_skill_links_resolve():
    for path in [*CANONICAL.glob("*/SKILL.md"), *CLAUDE.glob("*/SKILL.md")]:
        for target in LINK.findall(path.read_text(encoding="utf-8")):
            if "://" not in target:
                assert (path.parent / target).resolve().exists(), f"{path}: {target}"
