"""Review and organization panel representations."""

from typing import TYPE_CHECKING

from ..categories import CATEGORIES, localized, rule_hint
from ..messages import describe_issue
from ..protection import Item, Session

if TYPE_CHECKING:
    from .server import AppState


_CATEGORY_ORDER = {category: index for index, category in enumerate(CATEGORIES)}


def _reason(item: Item) -> str:
    """Why an item was found, as a key the window explains in plain words (never a rule name)."""
    rule = item.rule
    if item.source in ("column", "manual"):
        return item.source
    if rule.startswith("corp.dict."):
        return "dictionary"
    if rule.startswith("corp.pattern."):
        return "pattern"
    if rule.startswith("ner."):
        return "model"
    if rule.startswith("doc.repeat"):
        return "repeat"
    if rule.startswith(("context.", "field.")) or ".label" in rule:
        return "label"
    if rule.startswith("prose."):
        return "grammar"
    return "checksum" if item.confidence == "high" else "format"


def _session_view(session: Session, items: tuple[Item, ...], language: str = "ru") -> dict:
    items = sorted(items, key=lambda item: (_CATEGORY_ORDER.get(item.entity_type, 99),
                                            item.occurrences[0] if item.occurrences else ()))
    profile = session.profile
    return {
        "session": session.session_id, "name": session.name, "format": session.format.value,
        "complete": session.complete, "issues": [describe_issue(code, language) for code in session.issues],
        "notes": list(session.notes),
        "items": [{"id": item.item_id, "category": item.entity_type, "label": localized(item.entity_type, language)[0],
                   "value": item.value, "count": len(item.occurrences), "confidence": item.confidence,
                   "locked": item.locked, "mandatory": item.locked and not CATEGORIES.get(
                       item.entity_type, CATEGORIES["SENSITIVE_OTHER"]).locked,
                   "manual": item.manual, "source": item.source, "default_keep": item.default_keep,
                   "reason": _reason(item), "hint": rule_hint(item.rule, language) or (
                       item.hint if language == "ru" else "")} for item in items],
        "reversible_available": (session.complete and session.format.value != "pdf"
                                 and (profile is None or profile.reversible)),
        "reversible_policy": profile is None or profile.reversible,
        "profile": None if profile is None else {"id": profile.profile_id, "name": profile.name(language),
                                                 "retention_days": profile.retention_days},
    }


def _organization_view(state: "AppState") -> dict:
    language = state.language
    workspace = state.workspace
    active = workspace.policy if workspace is not None else None
    policy = active.policy if active is not None else None
    view = {"error": None if active is None or active.error is None else state.error(active.error),
            "managed": bool(active and active.managed_path), "local_allowed": bool(active and active.local_allowed)}
    if policy is None:
        return view
    selected = policy.profile(state.settings.get("profile"))
    view.update({
        "source": policy.source, "id": policy.policy_id, "name": policy.name, "version": policy.version,
        "digest": policy.digest[:16], "allow_choice": policy.allow_profile_choice, "selected": selected.profile_id,
        "dictionary_entries": policy.dictionary_entries, "patterns": policy.pattern_count,
        "audit_days": policy.audit_days,
        "restore": {"mode": policy.restore_mode, "group": policy.restore_group_name or policy.restore_group,
                    "allowed": workspace.restore_allowed()},
        "profiles": [{"id": profile.profile_id, "name": profile.name(language), "reversible": profile.reversible,
                      "retention_days": profile.retention_days, "mandatory": sorted(profile.mandatory),
                      "optional": sorted(profile.optional)}
                     for profile in policy.profiles.values()
                     if policy.allow_profile_choice or profile.profile_id == policy.default_profile],
    })
    return view
