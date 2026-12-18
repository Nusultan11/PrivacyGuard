"""Policy-aligned Kazakh ORGANIZATION annotation curation and reconciliation (QR-02, QR-04, QR-15).

Resolves systematic KazNERD-ensemble boundary truncation and missed repeated mentions in Kazakh
`ai_documents_v1` training releases while preserving original human-written source text, exact
offsets, `source_sha256`, PERSON links, and fail-closed `annotation.release_rows` validation.

Operations (deterministic, reproducible, training-only):
1. Balance unclosed quotes around ORGANIZATION spans.
2. Expand truncated leading regional/republic modifiers (e.g. `Қазақстан Республикасының`,
   `<Proper> облысының / қаласының / ауданының`) on institutional ORGANIZATION spans.
3. Expand missing leading/trailing Kazakh & CIS legal forms (`ЖШС`, `АҚ`, `КММ`, `МКҚК`, `РММ`,
   `РМК`, `ММ`, `ШЖҚ`, `КМҚК`, `ТОО`, `АО`, etc.) including inflected suffixes (`АҚ-ның`, `ЖШС-нің`).
4. Reconcile truncated or missed organizations against PrivacyGuard's high-precision Kazakh
   organization rules in `detection_prose.py`.
5. Recover missed exact and Kazakh-inflected repeated occurrences of confirmed ORGANIZATION
   mentions within the same document so unannotated repeats never become negative `O` supervision.
6. Verify every curated document through `annotation.release_rows` and emit aggregate-only receipts.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import regex

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

import annotation  # noqa: E402
from privacyguard.detection_prose import PROSE_RULES  # noqa: E402


_KK_ORG_RULE_IDS = frozenset({
    "prose.org.state.maslikhat.kk.v1",
    "prose.org.state.akimat.kk.v1",
    "prose.org.state.central.kk.v1",
    "prose.org.state.local.kk.v1",
    "prose.org.state.quoted.kk.v1",
    "prose.org.corporate.kk.v1",
    "prose.org.court.kk.v1",
    "prose.org.legal_suffix.kk.v1",
})

_INSTITUTION_HEAD_RE = re.compile(
    r"(?:министрліг|агенттіг|комитет|департамент|басқарма|бөлім|әкімдіг|әкімі|"
    r"мәслихат|прокуратура|инспекция|сот|университет|институт|академия|орталығ|"
    r"мекеме|кәсіпорн|кәсіпорын|комиссия|қор|банк|палата|басқармас|мектеп|аурухана|емхана|"
    r"үкімет|парламент|сенат|мәжіліс|қызмет)",
    re.IGNORECASE,
)

_LEADING_GEO_PREFIX_RE = regex.compile(
    r"(?:(?<![\p{L}\p{M}])"
    r"(?:Қазақстан[ \t]+Республикасы(?:ның)?|"
    r"(?:[А-ЯӘҒҚҢӨҰҮҺІ][а-яәғқңөұүһі\-]+(?:[ \t]+[А-ЯӘҒҚҢӨҰҮҺІ][а-яәғқңөұүһі\-]+)?[ \t]+"
    r"(?:облысы(?:ның)?|қаласы(?:ның)?|ауданы(?:ның)?|ауылдық[ \t]+округі(?:нің)?))"
    r"(?:[ \t]+[А-ЯӘҒҚҢӨҰҮҺІ][а-яәғқңөұүһі\-]+[ \t]+(?:ауданы(?:ның)?|қаласы(?:ның)?))?)"
    r"[ \t]+)$"
)

_LEADING_LEGAL_FORM_RE = regex.compile(
    r"(?:(?<![\p{L}\p{M}])"
    r"(?:ЖШС|АҚ|ҰАҚ|КММ|МКҚК|РММ|РМК|ММ|ШЖҚ|КМҚК|ТОО|АО|НАО|ОФ|ҚҚ|ҚБ|РГП|ГКП|КГУ|ГУ)"
    r"(?:[ \t]+(?:«|\"|„))?|[ \t]*(?:«|„))$"
)

_TRAILING_LEGAL_FORM_RE = regex.compile(
    r"^(?:[ \t]*(?:»|\"|”))?[ \t]*(?:ҰК[ \t]+)?"
    r"(?:ЖШС|АҚ|ҰАҚ|КММ|МКҚК|РММ|РМК|ММ|ШЖҚ|КМҚК|ТОО|АО)"
    r"(?:-[а-яәғқңөұүһі]{1,6})?(?![\p{L}\p{M}])"
)

_KK_CASE_SUFFIX_RE = re.compile(
    r"(?:ның|нің|дың|дің|тың|тің|ндағы|ндегі|нда|нде|нан|нен|дан|ден|тан|тен|"
    r"мен|бен|пен|ға|ге|қа|ке|на|не|ды|ді|ты|ті|ны|ні|ы|і)$",
    re.IGNORECASE,
)


def _compiled_kk_rules() -> list[tuple[str, regex.Pattern]]:
    return [
        (r.rule_id, regex.compile(r.pattern))
        for r in PROSE_RULES
        if r.entity_type == "ORGANIZATION" and r.rule_id in _KK_ORG_RULE_IDS
    ]


def _overlaps(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def _overlaps_any(span: tuple[int, int], others: list[tuple[int, int]]) -> bool:
    return any(_overlaps(span, o) for o in others)


def _balance_quotes(text: str, start: int, end: int) -> tuple[int, int]:
    span = text[start:end]
    # Close an open « if » is right after
    if span.count("«") > span.count("»"):
        after = text[end:min(len(text), end + 3)]
        pos = after.find("»")
        if pos >= 0:
            end += pos + 1
            span = text[start:end]
    # Open a closing » if « is right before
    if span.count("»") > span.count("«"):
        before = text[max(0, start - 3):start]
        pos = before.rfind("«")
        if pos >= 0:
            start = max(0, start - 3) + pos
            span = text[start:end]
    # Straight double quote balance
    if span.count('"') % 2 == 1:
        if end < len(text) and text[end] == '"':
            end += 1
        elif start > 0 and text[start - 1] == '"':
            start -= 1
    return start, end


def _expand_org_span(text: str, start: int, end: int, person_spans: list[tuple[int, int]], stats: Counter) -> tuple[int, int]:
    orig = (start, end)
    start, end = _balance_quotes(text, start, end)
    if (start, end) != orig:
        stats["fixed_quotes"] += 1

    # Expand trailing legal form (e.g. «ҚазМұнайГаз» ҰК АҚ-ның)
    after = text[end:min(len(text), end + 32)]
    m_after = _TRAILING_LEGAL_FORM_RE.match(after)
    if m_after:
        cand_end = end + m_after.end()
        if not _overlaps_any((start, cand_end), person_spans):
            end = cand_end
            stats["expanded_trailing_legal_form"] += 1

    # Expand leading legal form / quote (e.g. ЖШС «Алатау»)
    before_short = text[max(0, start - 20):start]
    m_lead = _LEADING_LEGAL_FORM_RE.search(before_short)
    if m_lead:
        cand_start = max(0, start - 20) + m_lead.start()
        # Only expand a bare opening quote if the span ends with its closing quote
        lead_txt = text[cand_start:start].strip()
        if lead_txt in ("«", "„") and "»" not in text[start:end] and "”" not in text[start:end]:
            pass
        elif not _overlaps_any((cand_start, end), person_spans):
            start = cand_start
            start, end = _balance_quotes(text, start, end)
            stats["expanded_leading_legal_form"] += 1

    # Expand leading regional / republic modifier on institutional heads
    span_txt = text[start:end]
    if _INSTITUTION_HEAD_RE.search(span_txt):
        before_geo = text[max(0, start - 90):start]
        m_geo = _LEADING_GEO_PREFIX_RE.search(before_geo)
        if m_geo:
            cand_start = max(0, start - 90) + m_geo.start()
            if not _overlaps_any((cand_start, end), person_spans):
                start = cand_start
                stats["expanded_leading_region_or_rk"] += 1

    # Final trim of edge whitespace
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def _merge_spans(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    if not spans:
        return []
    ordered = sorted(set(spans))
    merged = [ordered[0]]
    for s, e in ordered[1:]:
        ps, pe = merged[-1]
        if s < pe:
            merged[-1] = (ps, max(pe, e))
        else:
            merged.append((s, e))
    return merged


def _fold(text: str) -> str:
    """Case folding that keeps every offset: a character whose folding changes length
    («ß», «İ») stays as it is, so positions found in the folded text are source positions."""
    return "".join(char if len(folded := char.casefold()) != 1 else folded for char in text)


def _is_word_boundary(text: str, start: int, end: int) -> bool:
    left_ok = start == 0 or not (text[start - 1].isalnum() or text[start - 1] == "_")
    right_ok = end == len(text) or not (text[end].isalnum() or text[end] == "_")
    return left_ok and right_ok


def _seg_texts(raw_doc: dict) -> list[str]:
    doc_obj = raw_doc["document"]
    return [s["text"] if isinstance(s, dict) else str(s) for s in doc_obj["segments"]]


def _trim_non_blank(text: str, start: int, end: int) -> tuple[int, int]:
    while start < end and annotation.blank(text[start]):
        start += 1
    while end > start and annotation.blank(text[end - 1]):
        end -= 1
    return start, end


def curate_document(raw_doc: dict, compiled_rules: list[tuple[str, regex.Pattern]], stats: Counter) -> dict:
    """Curate one `ai_documents_v1` JSON row in memory, returning a new validated row."""
    segments = _seg_texts(raw_doc)
    person_by_seg: dict[int, list[list]] = defaultdict(list)
    org_by_seg: dict[int, list[tuple[int, int]]] = defaultdict(list)
    other_by_seg: dict[int, list[list]] = defaultdict(list)

    for m in raw_doc.get("mentions", ()):
        si, s, e, cat = int(m[0]), int(m[1]), int(m[2]), str(m[3])
        if cat == "PERSON":
            person_by_seg[si].append(list(m))
        elif cat == "ORGANIZATION":
            org_by_seg[si].append((s, e))
        else:
            other_by_seg[si].append(list(m))

    # Step 1-3: Expand truncated ORGANIZATION boundaries
    curated_org: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for si, text in enumerate(segments):
        p_spans = [(int(m[1]), int(m[2])) for m in person_by_seg.get(si, ())]
        expanded = []
        for s, e in org_by_seg.get(si, ()):
            ns, ne = _expand_org_span(text, s, e, p_spans, stats)
            ns, ne = _trim_non_blank(text, ns, ne)
            if ns < ne and "\n" not in text[ns:ne]:
                expanded.append((ns, ne))
        curated_org[si] = _merge_spans(expanded)

    # Step 4: Reconcile against deterministic Kazakh prose ORG rules
    for si, text in enumerate(segments):
        p_spans = [(int(m[1]), int(m[2])) for m in person_by_seg.get(si, ())]
        orgs = list(curated_org[si])
        for _, rx in compiled_rules:
            for match in rx.finditer(text):
                ms, me = _trim_non_blank(text, match.start(), match.end())
                if ms >= me or "\n" in text[ms:me] or _overlaps_any((ms, me), p_spans):
                    continue
                overlapping = [(s, e) for s, e in orgs if _overlaps((ms, me), (s, e))]
                if not overlapping:
                    orgs.append((ms, me))
                    stats["added_from_prose_rule"] += 1
                elif all((e - s) < (me - ms) for s, e in overlapping):
                    orgs = [sp for sp in orgs if sp not in overlapping]
                    orgs.append((min(ms, *(s for s, _ in overlapping)), max(me, *(e for _, e in overlapping))))
                    stats["widened_from_prose_rule"] += 1
        # Final boundary expansion pass on all recovered repeats too (so repeats preceded by
        # regional modifiers, legal forms, or quotes get complete boundaries as well).
        final_expanded = []
        for s, e in _merge_spans(orgs):
            ns, ne = _expand_org_span(text, s, e, p_spans, stats)
            ns, ne = _trim_non_blank(text, ns, ne)
            if ns < ne and "\n" not in text[ns:ne]:
                final_expanded.append((ns, ne))
        curated_org[si] = _merge_spans(final_expanded)

    # Step 5: Recover missed exact & inflected repeated ORGANIZATION mentions within the same document
    confirmed_surfaces: list[str] = []
    seen_cf: set[str] = set()
    quoted_core_re = re.compile(r"[«\"„]([^«»\"“”]{4,80})[»\"”]")
    for si, text in enumerate(segments):
        for s, e in curated_org.get(si, ()):
            surf = text[s:e].strip()
            cf = _fold(surf)
            if len(cf) >= 6 and cf not in seen_cf:
                seen_cf.add(cf)
                confirmed_surfaces.append(surf)
            for qm in quoted_core_re.finditer(surf):
                core = qm.group(1).strip()
                ccf = _fold(core)
                if len(ccf) >= 6 and any(ch.isupper() for ch in core) and ccf not in seen_cf:
                    seen_cf.add(ccf)
                    confirmed_surfaces.append(core)
    confirmed_surfaces.sort(key=len, reverse=True)

    stem_patterns: list[regex.Pattern] = []
    for surf in confirmed_surfaces:
        words = surf.split()
        if len(words) >= 2 and len(words[-1]) >= 6:
            stem = _KK_CASE_SUFFIX_RE.sub("", words[-1])
            if len(stem) >= 4 and stem != words[-1]:
                prefix = r"[ \t]+".join(regex.escape(w) for w in words[:-1])
                stem_patterns.append(
                    regex.compile(
                        rf"(?<![\p{{L}}\p{{M}}]){prefix}[ \t]+{regex.escape(stem)}[\p{{L}}\p{{M}}]{{0,10}}(?![\p{{L}}\p{{M}}])",
                        regex.IGNORECASE,
                    )
                )

    for si, text in enumerate(segments):
        p_spans = [(int(m[1]), int(m[2])) for m in person_by_seg.get(si, ())]
        orgs = list(curated_org[si])
        low = _fold(text)

        for surf in confirmed_surfaces:
            cf = _fold(surf)
            pos = 0
            while True:
                idx = low.find(cf, pos)
                if idx < 0:
                    break
                end = idx + len(cf)
                pos = end
                idx_t, end_t = _trim_non_blank(text, idx, end)
                if idx_t >= end_t or "\n" in text[idx_t:end_t] or not _is_word_boundary(text, idx_t, end_t):
                    continue
                if _overlaps_any((idx_t, end_t), p_spans) or _overlaps_any((idx_t, end_t), orgs):
                    continue
                orgs.append((idx_t, end_t))
                stats["recovered_exact_repeat"] += 1

        for pat in stem_patterns:
            for match in pat.finditer(text):
                ms, me = _trim_non_blank(text, match.start(), match.end())
                if ms >= me or "\n" in text[ms:me]:
                    continue
                if _overlaps_any((ms, me), p_spans) or _overlaps_any((ms, me), orgs):
                    continue
                orgs.append((ms, me))
                stats["recovered_inflected_repeat"] += 1

        # Final boundary expansion pass on all recovered repeats too (so repeats preceded by
        # regional modifiers, legal forms, or quotes get complete boundaries as well).
        final_expanded = []
        for s, e in _merge_spans(orgs):
            ns, ne = _expand_org_span(text, s, e, p_spans, stats)
            ns, ne = _trim_non_blank(text, ns, ne)
            if ns < ne and "\n" not in text[ns:ne]:
                final_expanded.append((ns, ne))
        curated_org[si] = _merge_spans(final_expanded)

    # Rebuild mentions list in ai_documents_v1 format: [seg, start, end, category] (+ link for PERSON)
    new_mentions = []
    confirmed_by_seg: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for si, text in enumerate(segments):
        seg_items = []
        for m in person_by_seg.get(si, ()):
            seg_items.append((int(m[1]), int(m[2]), m))
        for m in other_by_seg.get(si, ()):
            seg_items.append((int(m[1]), int(m[2]), m))
        for s, e in curated_org.get(si, ()):
            s, e = _trim_non_blank(text, s, e)
            if s < e:
                seg_items.append((s, e, [si, s, e, "ORGANIZATION", None]))
        seg_items.sort(key=lambda x: (x[0], x[1]))
        for s, e, item in seg_items:
            confirmed_by_seg[si].append((s, e))
            new_mentions.append(item)

    # Filter uncertain regions so none overlap confirmed mentions
    new_uncertain = []
    for u in raw_doc.get("uncertain", ()):
        si, us, ue = int(u[0]), int(u[1]), int(u[2])
        if not _overlaps_any((us, ue), confirmed_by_seg.get(si, ())):
            new_uncertain.append([si, us, ue])
        else:
            stats["uncertain_resolved_to_org"] += 1

    out = dict(raw_doc)
    out["mentions"] = new_mentions
    if "uncertain" in raw_doc:
        out["uncertain"] = new_uncertain
    stats["docs_curated"] += 1
    stats["final_org_mentions"] += sum(1 for m in new_mentions if m[3] == "ORGANIZATION")
    stats["final_person_mentions"] += sum(1 for m in new_mentions if m[3] == "PERSON")
    return out


def audit_release(docs: list[dict], compiled_rules: list[tuple[str, regex.Pattern]]) -> dict:
    """Compute aggregate annotation-quality audit metrics (counts only, QR-04)."""
    legal_prefix = re.compile(
        r"(?:Қазақстан Республикасы(?:ның)?|[А-ЯӘҒҚҢӨҰҮҺІ][а-яәғқңөұүһі\-]+ "
        r"(?:облысы(?:ның)?|қаласы(?:ның)?|ауданы(?:ның)?))\s+$"
    )
    legal_before = re.compile(r"(?:ЖШС|АҚ|КММ|МКҚК|РММ|РМК|ММ|ШЖҚ|КМҚК|«|\"|„)\s*$")
    legal_after = re.compile(r"^\s*(?:»|\"|”)?\s*(?:ЖШС|АҚ|КММ|МКҚК|РММ|РМК|ММ|ШЖҚ|КМҚК)(?:\w*)\b")

    st = Counter()
    for doc in docs:
        st["docs"] += 1
        segments = _seg_texts(doc)
        st["segments"] += len(segments)
        st["uncertain"] += len(doc.get("uncertain", ()))
        org_by_seg: dict[int, list[tuple[int, int]]] = defaultdict(list)
        doc_org_surfaces: Counter[str] = Counter()
        for m in doc.get("mentions", ()):
            si, s, e, cat = int(m[0]), int(m[1]), int(m[2]), str(m[3])
            if cat == "ORGANIZATION":
                st["org_mentions"] += 1
                org_by_seg[si].append((s, e))
                seg_txt = segments[si]
                surf = seg_txt[s:e]
                doc_org_surfaces[_fold(surf)] += 1
                before = seg_txt[max(0, s - 50):s]
                after = seg_txt[e:min(len(seg_txt), e + 30)]
                if legal_prefix.search(before):
                    st["missing_leading_region_or_rk"] += 1
                if legal_before.search(before):
                    st["missing_leading_legal_form_or_quote"] += 1
                if legal_after.search(after):
                    st["missing_trailing_legal_form"] += 1
                if surf.count("«") != surf.count("»") or surf.count('"') % 2 == 1:
                    st["unbalanced_quotes"] += 1
            elif cat == "PERSON":
                st["person_mentions"] += 1

        for surf_cf in doc_org_surfaces:
            if len(surf_cf) < 6:
                continue
            for si, seg_txt in enumerate(segments):
                low = _fold(seg_txt)
                pos = 0
                annotated = org_by_seg.get(si, [])
                while True:
                    idx = low.find(surf_cf, pos)
                    if idx < 0:
                        break
                    end = idx + len(surf_cf)
                    pos = end
                    if _is_word_boundary(seg_txt, idx, end) and not _overlaps_any((idx, end), annotated):
                        st["missed_exact_repeat_in_doc"] += 1

        for si, seg_txt in enumerate(segments):
            annotated = org_by_seg.get(si, [])
            for _, rx in compiled_rules:
                for match in rx.finditer(seg_txt):
                    ms, me = match.start(), match.end()
                    if any(s == ms and e == me for s, e in annotated):
                        st["prose_exact_match"] += 1
                    elif any(_overlaps((ms, me), (s, e)) for s, e in annotated):
                        overlapping = [(s, e) for s, e in annotated if _overlaps((ms, me), (s, e))]
                        if all((e - s) < (me - ms) for s, e in overlapping):
                            st["prose_gold_truncated"] += 1
                        else:
                            st["prose_other_overlap"] += 1
                    else:
                        st["prose_completely_missed_by_gold"] += 1
    return dict(sorted(st.items()))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="input ai_documents_v1 JSONL release")
    parser.add_argument("--output", type=Path, required=True, help="curated output ai_documents_v1 JSONL release")
    parser.add_argument("--receipt", type=Path, required=True, help="aggregate before/after audit JSON receipt")
    args = parser.parse_args(argv)

    raw_bytes = args.input.read_bytes()
    input_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    raw_docs = [json.loads(line) for line in raw_bytes.decode("utf-8").splitlines() if line.strip()]
    compiled_rules = _compiled_kk_rules()

    before_audit = audit_release(raw_docs, compiled_rules)
    stats = Counter()
    curated_docs = [curate_document(doc, compiled_rules, stats) for doc in raw_docs]
    after_audit = audit_release(curated_docs, compiled_rules)

    out_bytes = b"".join(annotation.encode(doc) for doc in curated_docs)
    # Fail-closed verification through annotation.release_rows!
    verified = list(annotation.release_rows(out_bytes, release_format=annotation.AI_FORMAT))
    if len(verified) != len(curated_docs):
        raise SystemExit(f"verification count mismatch: {len(verified)} != {len(curated_docs)}")

    output_sha256 = hashlib.sha256(out_bytes).hexdigest()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(out_bytes)

    receipt = {
        "tool": "evaluation/kk_annotation_curate.py",
        "method": "kk-org-curate-v1",
        "input_sha256": input_sha256,
        "output_sha256": output_sha256,
        "documents": len(curated_docs),
        "verified_by_release_rows": True,
        "curation_actions": dict(sorted(stats.items())),
        "before_audit": before_audit,
        "after_audit": after_audit,
    }
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    args.receipt.write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(receipt, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
