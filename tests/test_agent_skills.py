"""Development agent skills: Agent Skills format, single location, AGENTS.md index, links (E2 only)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / ".agents" / "skills"
NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
LINK = re.compile(r"\]\(([^)#]+)(?:#[^)]*)?\)")
INDEX = re.compile(r"^\| `([a-z0-9-]+)` \|", re.MULTILINE)
SECTIONS = ["Purpose", "Activate when", "Decision rules", "Requirements", "Prohibited", "Verification"]


def _split(path: Path) -> tuple[dict[str, str], str]:
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), path
    front, body = text[4:].split("\n---\n", 1)
    return dict(line.split(": ", 1) for line in front.splitlines()), body


def _skills() -> list[Path]:
    return sorted(path for path in SKILLS.iterdir() if path.is_dir())


def test_skills_follow_the_agent_skills_format():
    assert _skills()
    for skill in _skills():
        assert [p.name for p in skill.iterdir()] == ["SKILL.md"], skill.name
        fields, body = _split(skill / "SKILL.md")
        assert set(fields) == {"name", "description"}, skill.name
        assert fields["name"] == skill.name and len(skill.name) <= 64 and NAME.match(skill.name)
        assert 0 < len(fields["description"]) <= 1024 and ". Use " in fields["description"]
        assert len(body.split()) <= 400, f"{skill.name}: keep the procedure short"
        assert re.findall(r"^## (.+)$", body, re.MULTILINE) == SECTIONS, f"{skill.name}: sections"


def test_skills_exist_only_in_agents_skills():
    for copy in (ROOT / ".claude" / "skills", ROOT / ".codex" / "skills"):
        assert not copy.exists(), copy


def test_agents_md_indexes_every_skill():
    section = (ROOT / "AGENTS.md").read_text(encoding="utf-8").split("### Agent Skills", 1)[1].split("\n## ", 1)[0]
    assert INDEX.findall(section) and sorted(INDEX.findall(section)) == [p.name for p in _skills()]


def test_skill_links_resolve():
    for path in SKILLS.glob("*/SKILL.md"):
        for target in LINK.findall(path.read_text(encoding="utf-8")):
            if "://" not in target:
                assert (path.parent / target).resolve().exists(), f"{path}: {target}"


def _anchors(path):
    titles = re.findall(r"^#{1,6} +(.+)$", path.read_text(encoding="utf-8"), re.MULTILINE)
    return {re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-") for title in titles}


def test_governance_links_and_anchors():
    docs = ROOT / "docs"
    owners = [ROOT / "AGENTS.md", ROOT / "README.md", *docs.glob("*.md"),
              docs / "admin/deployment.md", docs / "developer/api.md",
              docs / "quality/context-mode-trials.md", *SKILLS.glob("*/SKILL.md")]
    errors = []
    for owner in owners:
        for link in re.findall(r"\]\(([^)]+)\)", owner.read_text(encoding="utf-8")):
            if "://" in link:
                continue
            name, _, anchor = link.partition("#")
            target = (owner.parent / name).resolve() if name else owner
            if not target.exists() or (anchor and target.suffix == ".md" and anchor not in _anchors(target)):
                errors.append((owner.name, link))
    assert not errors, errors


def test_contract_ids_have_a_single_owner():
    docs = ROOT / "docs"
    owners = {"QR": "QUALITY.md", "SR": "security-model.md", "PR": "policies.md", "D": "ARCHITECTURE.md"}
    definitions = {}
    for prefix, name in owners.items():
        source = (docs / name).read_text(encoding="utf-8")
        ids = re.findall(rf"^(?:###? |\| )({prefix}-\d+)\b", source, re.MULTILINE)
        assert ids and len(ids) == len(set(ids))
        definitions.update(dict.fromkeys(ids, name))
    for path in [ROOT / "AGENTS.md", *docs.glob("*.md"), docs / "workspace.dsl",
                 docs / "developer/api.md", *SKILLS.glob("*/SKILL.md")]:
        refs = set(re.findall(r"\b(?:QR|SR|PR|D)-\d+\b", path.read_text(encoding="utf-8")))
        assert refs <= definitions.keys(), (path.name, refs - definitions.keys())
