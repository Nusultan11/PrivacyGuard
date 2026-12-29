"""V25 offline R2 probes. No learning, reserve access or product changes."""
import argparse
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from unittest.mock import patch

import regex
import file_privacy as fp
from file_privacy import check, digest

ORG = "ORGANIZATION"
FORM = regex.compile(r"(?i)\b(?:LLC|LTD|INC|CORP|PLC|ООО|АО|ТОО|АҚ|ЖШС|РММ|КММ)\b")
PUBLIC = regex.compile(r"(?i)\b(?:court|department|ministry|agency|university|суд|министр|басқарма|комитет|управлен|әкім|сот)\p{L}*")


def panel(limit):
    import annotation
    import real_data
    from privacyguard.storage import CloudStorage, resolve_storage_root
    storage = CloudStorage(resolve_storage_root(None, repo_root=fp.ROOT))
    registry = {d["id"]: d for d in real_data.load_registry()["datasets"]}
    for key in fp.DIAGNOSTICS:
        item = registry[key]
        real_data.check_admission(item)
        check(item["role"] == "reference" and item["format"] == annotation.AGENT_FORMAT
              and item["annotation"]["self_verified"] and real_data.private_release(item), "ROLE")
        docs = real_data.registered_samples(item, real_data.fetch(item, None, storage=storage))
        check(len(docs) >= limit, "SHORT")
        for n, doc in enumerate(docs[:limit]):
            check(doc.targets == {"PERSON", ORG}, "SCOPE")
            yield dict(dataset=key, group=digest([key, doc.source_group]), language=doc.language,
                       domain=doc.domain, ordinal=n), *fp.lines(doc)


def features(value, text):
    return dict(form=bool(FORM.search(value)), institution=bool(PUBLIC.search(value)),
                acronym=value.isupper() and len(value) <= 10,
                suffix=bool(regex.search(r"(?i)(?:ның|нің|дың|дің|тың|тің|ға|ге|ында|інде|мен|ами|ом)$", value)),
                mixed_script=bool(regex.search(r"\p{Latin}", text) and regex.search(r"\p{Cyrillic}", text)))


def trace(values, gold, pred, masks, output, counters):
    from privacyguard.detection_ner import packaged_model
    models = packaged_model()[1]._models
    orgs = [(i, a, b) for i, a, b, label in gold if label == ORG]
    freq = Counter(values[i][a:b].casefold() for i, a, b in orgs)
    causes = set()
    for i, a, b in orgs:
        text = values[i]
        value = text[a:b]
        stat = fp.score(values, [(i, a, b, ORG)], pred, masks, output, {ORG})[ORG]
        flags = features(value, text)
        flags["repeat"] = freq[value.casefold()] > 1
        flags["anchor"] = any(k == ORG and values[j][s:e] == value and (i, a, b) != (j, s, e)
                              for j, s, e, k in pred)
        for counts in counters:
            counts["gold"] += 1
            counts.update("gold_" + k for k, v in flags.items() if v)
        if stat["full"]:
            continue
        mode = "partial" if stat["partial"] else "miss" if stat["unmasked"] else "elsewhere"
        route, other = sorted(models, key=lambda m: not m.applies_to(text))
        active = [m for m in models if m.applies_to(text)]
        check(active, "ROUTE")
        flags["dual"] = len(active) == 2
        outputs = {m: m.predict([text])[0] for m in models}
        raw = [(s, e, k, p) for m in active for s, e, k, p in outputs[m] if s < b and a < e]
        def covers(rows, model):
            return any(s <= a and b <= e and k == ORG and p >= model._threshold[k] for s, e, k, p in rows)
        if mode == "elsewhere":
            cause = "literal"
        elif any(covers(outputs[m], m) for m in active):
            cause = "downstream"
        elif any(s <= a and b <= e and k == ORG for s, e, k, p in raw):
            cause = "threshold"
        elif any(k == ORG for s, e, k, p in raw):
            cause = "short_span"
        else:
            cause = "other_class" if raw else "no_span"
        flags["alternate_covers"] = other not in active and covers(outputs[other], other)
        flags["left_gap"] = any(j == i and a < s < b for j, s, e in masks)
        flags["right_gap"] = any(j == i and a < e < b for j, s, e in masks)
        flags["quote"] = bool(set(value) & set('«»“”"'))
        flags["lower"] = value.islower()
        flags["kk_route"] = route.scope == "kazakh"
        flags["wrong_type"] = stat["wrong_type"]
        flags["nested"] = any(j == i and s < b and a < e and k != ORG for j, s, e, k in pred)
        flags["overflow"] = bool(route._tokenizer.encode(text).overflowing)
        causes.add(cause)
        for counts in counters:
            counts.update([mode, cause])
            counts.update("unsafe_" + k for k, v in flags.items() if v)
    for counts in counters:
        counts.update("docs_" + c for c in causes)


def main(runtime, folder, limit):
    import annotation
    from privacyguard import protection
    from e2e_doc_quality import _build_sandbox
    sandbox = _build_sandbox(runtime)
    build = fp.build(runtime)
    stats = defaultdict(Counter)
    rows = []
    score = fp.score
    observed = []
    def observe(values, gold, pred, masks, output, labels):
        observed.append((pred, masks, output))
        return score(values, gold, pred, masks, output, labels)
    with tempfile.TemporaryDirectory() as tmp:
        workspace = protection.Workspace(Path(tmp) / "vault", sandbox=sandbox)
        for row, values, gold in panel(limit):
            data = "\n".join(values).encode()
            with patch.object(fp, "score", observe):
                row["base"] = fp.measure(workspace, sandbox, "document.txt", data, values, gold, {ORG, "PERSON"})
            print(row["language"], row["ordinal"], row["base"]["status"], flush=True)
            check(row["base"]["status"] == "MEASURED", "FAILED")
            trace(values, gold, *observed.pop(), (stats["all"], stats[row["language"]]))
            rows.append(row)
    print(dict(stats), flush=True)
    annotation.publish_local(folder / "trace.json", annotation.encode(dict(build=build, stats=stats, rows=rows)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("runtime", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--limit", type=int, default=8)
    args = parser.parse_args()
    from confirmation import install
    install(args.runtime)
    main(args.runtime, args.folder, args.limit)
