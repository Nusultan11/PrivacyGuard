"""Research-only late ORG correction. No learning, document cache or gold input."""
from collections import defaultdict
from dataclasses import replace
from unittest.mock import patch

import regex

from v25_bridge import bridge, ORG

ARMS = ("late", "short", "repeat", "joint", "without_names")
LIMIT = 512


def anchors(lines):
    """Reuse only whole multiword forms witnessed in this document."""
    index = defaultdict(set)
    for text, pred in lines:
        for a, b, k in pred:
            value = text[a:b]
            if (k == ORG and 8 <= len(value) <= 100 and len(value.split()) >= 2
                    and value[0].isupper() and value[-1].isalnum()):
                for word in set(value.split()):
                    if len(word) >= 3:
                        index[word].add(value)
    return index


def repeats(text, pred, index):
    # A local ORG fragment must supply an entire distinctive token at the same offset.
    for a, b, k in pred:
        if k != ORG or b-a > 100:
            continue
        matches = index.get(text[a:b], ())
        if len(matches) != 1:
            continue
        for value in matches:
            offset = value.find(text[a:b])
            s = a-offset
            e = s+len(value)
            if (s >= 0 and text[s:e] == value and not (s and regex.match(r"\w", text[s-1]))
                    and not regex.match(r"\w", text[e:e+1])):
                yield s, e, ORG, 1.


def eligible(text, pred, multi, arm):
    if arm == "repeat" or multi.applies_to(text):
        return False
    if arm != "late" and len(text) > LIMIT:
        return False
    return any(k == ORG and (a > 0 or b < len(text)) for a, b, k in pred)


def propose(lines, arm, multi):
    if arm not in ARMS:
        raise ValueError("ARM")
    index = anchors(lines) if arm in ("repeat", "joint") else {}
    targets = list(dict.fromkeys(t for t, p in lines if eligible(t, p, multi, arm)))
    outputs = {}
    for i in range(0, len(targets), 32):
        batch = targets[i:i+32]
        outputs.update(zip(batch, multi.predict(batch), strict=True))
    for text, pred in lines:
        raw = list(outputs.get(text, ()))
        if index:
            raw.extend(repeats(text, pred, index))
        options = set(bridge(text, pred, raw, multi._threshold[ORG]))
        # Ambiguous competing expansions are discarded together.
        yield [(a, b) for a, b in sorted(options)
               if all((a, b) == (s, e) or b <= s or e <= a for s, e in options)]


def resolve(segment, findings, extra):
    from privacyguard import detection as d
    if not extra:
        return findings
    added = [d.Evidence(ORG, a, b, "research.v26", .85, d.Validation.CONTEXTUAL, 1)
             for a, b in extra]
    return d._resolve(segment.segment_id, [e for f in findings for e in f.evidence] + added)


def hook(arm):
    from privacyguard import ingestion, document_names as names
    from privacyguard.detection_ner import packaged_model
    original = ingestion.propagate_names

    def late(document, planned, *, profile, context):
        if arm == "without_names":
            repeat = names._Names.repeats

            def person_only(self, text):
                yield from (hit for hit in repeat(self, text) if hit[0] != ORG)

            with patch.object(names._Names, "repeats", person_only):
                result = original(document, planned, profile=profile, context=context)
        else:
            result = original(document, planned, profile=profile, context=context)
        selected = []
        lines = []
        for i, (element, (_, decision)) in enumerate(zip(document.elements, result, strict=True)):
            if names._joinable(element, decision):
                selected.append(i)
                lines.append((element.segment.text, [(s.finding.start, s.finding.end, s.finding.entity_type)
                                                     for s in decision.spans]))
        for i, extra in zip(selected, propose(lines, arm, packaged_model()[1]._models[1]), strict=True):
            if not extra:
                continue
            path, old = result[i]
            found = resolve(document.elements[i].segment, [s.finding for s in old.spans], extra)
            spans = tuple(names._decide_span(f, profile, context) for f in found)
            result[i] = path, replace(old, spans=spans, report=replace(old.report, findings=found),
                                      action=names.strictest([old.action, *(s.action for s in spans)]),
                                      reasons=tuple(sorted({*old.reasons, *(r for s in spans for r in s.reasons)})))
        return result

    return patch.object(ingestion, "propagate_names", late)
