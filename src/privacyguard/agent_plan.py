"""Public, data-free handoff from an agent to a trusted local operator."""

import sys
from enum import StrEnum
from importlib.resources import files

from ._llm_protocol import decode, encode


PLAN_VERSION = "privacyguard.local-plan.v1"
PLAN_LIMIT = 256


class AgentOperation(StrEnum):
    SUMMARY = "summary"
    SUM = "sum"


def parse_plan(raw: bytes) -> AgentOperation:
    """Accept a closed operation vocabulary with no assignments or references."""
    try:
        data = decode(raw, PLAN_LIMIT)
        if set(data) == {"schema", "operation"} and data["schema"] == PLAN_VERSION:
            return AgentOperation(data["operation"])
    except (ValueError, TypeError, RecursionError):
        pass
    raise ValueError("AGENT_PLAN_INVALID")


def main() -> int:
    args = sys.argv[1:]
    if args == ["skill"]:
        skill = files("privacyguard").joinpath("skills", "privacyguard-local", "SKILL.md")
        sys.stdout.write(skill.read_text(encoding="utf-8"))
        return 0
    if len(args) == 2 and args[0] == "plan" and args[1] in AgentOperation:
        print(encode({"schema": PLAN_VERSION, "operation": args[1]}).decode("ascii"))
        return 0
    print("Usage: privacyguard-agent skill | plan {summary,sum}", file=sys.stderr)
    return 0 if args == ["--help"] else 2
