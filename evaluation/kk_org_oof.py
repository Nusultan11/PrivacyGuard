"""Local grouped cross-fitting and error replay on pinned V8 training data only."""
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import provenance
import real_data
import train_transformer as tt
from kk_org_fusion import CORPUS, ORG, gold, overlap

BASE = "intfloat/multilingual-e5-small"
REV = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
MODEL = BASE + "@6"
PARAMS = dict(tt.DEFAULTS, epochs=1, batch_size=16, freeze_embeddings=True,
              org_weight=2., objective_category=ORG, objective_threshold=.70)


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def write(path, data):
    with path.open("x", encoding="utf8") as f:
        json.dump(data, f, indent=2)


def load(work):
    folder = work / "corpus-d"
    corpus, sha = provenance.require_corpus_integrity(
        folder, allow_research=False, require_fresh=True, require_files=("training.jsonl", "development.jsonl"))
    if sha != CORPUS:
        raise ValueError("unexpected corpus")
    with (folder / "training.jsonl").open(encoding="utf8") as f:
        rows = [r for r in map(json.loads, f) if r["dataset"] == "kaznerd-train"
                and tt._trusted_negative_row(r) and not r.get("unknown")]
    dev = [r for r in tt.read(folder / "development.jsonl") if r["dataset"] == "kaznerd-valid"]
    if len(rows) != 70872 or len(dev) != 10980:
        raise ValueError("partition mismatch")
    return corpus, tt.view_rows(rows[:16000], "unglue-v1"), tt.view_rows(dev, "unglue-v1")


def folds(rows):
    groups = real_data.partition({"format": "kaznerd", "split": {"a": 43, "b": 57}},
                                 [(r["text"], []) for r in rows])
    for role in ("a", "b"):
        held = [i for i, key in enumerate(groups) if key == role]
        index = real_data.NearDuplicateIndex()
        for i in held:
            index.add(role, rows[i]["text"])
        index.finalize()
        train = [i for i, key in enumerate(groups) if key != role
                 and not real_data.excludes(index.match(rows[i]["text"]))]
        if not train or not held or set(train).intersection(held):
            raise ValueError("invalid fold")
        yield role, train, held


def train(out, corpus, rows, dev, params, seed, parent=None):
    source = provenance.require_parent_integrity(parent, allow_research=False) if parent else None
    out.mkdir()
    result = tt.fit(MODEL, rows, dev, params, seed, out=out, revision=None if parent else REV,
                    init_checkpoint=parent)
    settings = dict(model=MODEL, revision=None if parent else REV, params=params, seed=seed,
                    view="unglue-v1", supervision="masked-v2", row_sha256=digest(rows))
    record = provenance.stamp(out, provenance.derive("continue" if parent else "train", source=source,
                              corpus=corpus, base_model=BASE, settings=settings))
    return dict(settings=settings, sha256=record["artifact"]["sha256"], rows=len(rows),
                history=result["history"], device=result["device"])


def predict(path, rows):
    import torch
    from transformers import AutoModelForTokenClassification, AutoTokenizer
    provenance.require_parent_integrity(path, allow_research=False)
    tokenizer = AutoTokenizer.from_pretrained(path)
    model = AutoModelForTokenClassification.from_pretrained(path).to("cuda")
    pred = tt.predict(model, tokenizer, rows, tt.encode(tokenizer, rows), "cuda", batch_size=32)
    del model
    torch.cuda.empty_cache()
    return [[(a, b, float(p)) for a, b, c, p in spans if c == ORG and p >= .7] for spans in pred]


def mine(work, root, enriched=False):
    corpus, rows, dev = load(work)
    for role, train_ids, held in folds(rows):
        print(role, len(train_ids), len(held), flush=True)
        path = root / role
        receipt = root / (role + ".json")
        if not receipt.exists():
            sample = [rows[i] for i in train_ids]
            params = PARAMS
            if enriched:
                sample += [r for r in sample if gold(r)] * 3
                params = dict(PARAMS, epochs=4, learning_rate=8e-5)
            info = train(path, corpus, sample, dev[:512], params, 17)
            write(receipt, dict(info, train=digest(train_ids), held=digest(held), held_count=len(held)))
        info = json.loads(receipt.read_text())
        if (info["train"] != digest(train_ids) or info["held"] != digest(held)
                or info["sha256"] != provenance.weights_digest(path)):
            raise ValueError("fold mismatch")
        raw = root / (role + "-pred.json")
        if not raw.exists():
            outputs = predict(path, [rows[i] for i in held])
            write(raw, dict(zip(held, outputs, strict=True)))
        print(role, provenance.file_sha256(raw), flush=True)


def hardness(row, pred):
    if row["dataset"] != "kaznerd-train" or not tt._trusted_negative_row(row) or row.get("unknown"):
        raise ValueError("incomplete or unauthorized hard supervision")
    truth = gold(row)
    guesses = [(s, e) for s, e, p in pred]
    return Counter(negative=sum(not overlap(span, truth) for span in guesses),
                   boundary=sum(overlap(span, truth) and span not in truth for span in guesses),
                   missed=sum(not overlap(span, guesses) for span in truth),
                   exact=sum(span in truth for span in guesses))


def focused(row, pred):
    """Keep supervision on disjoint false alarms and missed or cut gold organizations only."""
    hardness(row, pred)
    truth = gold(row)
    guesses = [(a, b) for a, b, _ in pred]
    errors = [g for g in truth if g not in guesses]
    errors += [span for span in guesses if not overlap(span, truth)]
    if not errors:
        return None
    unknown, cursor = [], 0
    for a, b in sorted(errors):
        if not 0 <= a < b <= len(row["text"]):
            raise ValueError("bad prediction offsets")
        if cursor < a:
            unknown.append([cursor, a])
        cursor = max(cursor, b)
    if cursor < len(row["text"]):
        unknown.append([cursor, len(row["text"])])
    return dict(row, unknown=unknown, spans=[s for s in row["spans"] if overlap(s[:2], errors)])


def replay(rows, folder, pins):
    events = {}
    total = Counter()
    targets = []
    for role, train_ids, held in folds(rows):
        record = json.loads((folder / (role + ".json")).read_text())
        path = folder / (role + "-pred.json")
        if (record["train"] != digest(train_ids) or record["held"] != digest(held)
                or record["sha256"] != provenance.weights_digest(folder / role)
                or provenance.file_sha256(path) != pins[role]):
            raise ValueError("unverified OOF input")
        training = [rows[i] for i in train_ids]
        training += [r for r in training if gold(r)] * 3
        if record["settings"]["row_sha256"] != digest(training):
            raise ValueError("wrong training rows")
        outputs = json.loads(path.read_text())
        if set(outputs) != set(map(str, held)):
            raise ValueError("incomplete fold")
        for i in held:
            events[i] = hardness(rows[i], outputs[str(i)])
            target = focused(rows[i], outputs[str(i)])
            if target:
                targets.append(target)
            total.update(events[i])
    if set(events) != set(range(len(rows))) or not total["negative"]:
        raise ValueError("missing hard negatives or incomplete coverage")
    negatives = [row for i, row in enumerate(rows) if events[i]["negative"]]
    positives = [row for i, row in enumerate(rows) if events[i]["missed"] or events[i]["boundary"]]
    # Keep a representative training anchor. Replay the original labels and all context.
    total.update(negative_lines=len(negatives), positive_lines=len(positives))
    return negatives, positives, total, targets


def save_index(work, root, pins):
    """Private row references only. Resolve offsets on the pinned training view."""
    _, rows, _ = load(work)
    folder = root / "enriched"
    negatives, positives, counts, targets = replay(rows, folder, pins)
    index = {}
    for key in ("a", "b"):
        origin = provenance.require_parent_integrity(folder / key, allow_research=False)
        if origin["source"] or origin["settings"]["revision"] != REV or origin["base_model"] != BASE:
            raise ValueError("unexpected mining lineage")
        for i, proposals in json.loads((folder / (key + "-pred.json")).read_text()).items():
            row = rows[int(i)]
            errors = hardness(row, proposals)
            if errors["negative"] or errors["missed"] or errors["boundary"]:
                index[i] = dict(fold=key, row=digest(row), counts=errors,
                                negative_offsets=[[a, b] for a, b, _ in proposals
                                                  if not overlap((a, b), gold(row))])
    if sum(len(entry["negative_offsets"]) for entry in index.values()) != counts["negative"]:
        raise ValueError("inconsistent hard negatives")
    write(root / "mined.json", dict(corpus=CORPUS, predictions=pins, view="unglue-v1", index=index))
    write(root / "mining.json", dict(events=counts, unique_rows=len(index), focused_rows=len(targets),
                                     negative_sha256=digest(negatives), positive_sha256=digest(positives),
                                     index_sha256=provenance.file_sha256(root / "mined.json")))


def continuation(work, root, pins, arm):
    from kk_org_fusion import ai_rows, inputs
    from privacyguard.detection_ner import glue_view, view_offsets, _scope_matches, MODEL_SCOPE
    corpus, rows, dev = load(work)
    negatives, positives, counts, targets = replay(rows, root / "enriched", pins)
    print(counts, flush=True)
    sample = rows[::4] + negatives * 6 + positives * 2
    params = dict(PARAMS, learning_rate=5e-6, org_weight=1.3, hard_negative_weight=2.)
    if arm == "repair":
        parent = work / "local/C4/train/checkpoint-seed0"
        expected = "1bab5d9ede0fd67596d8bfa0afdce14a8d8e5549483c80387439261917d26868"
    elif arm == "focus":
        parent = root / "v6f"
        expected = "414183879c5a26dcb996916a8740866c85db7952cf77dcc817256ffb78a1f692"
        sample = rows[::4] + targets * 4
        params.update(learning_rate=3e-6, hard_negative_weight=1., org_weight=1.)
    elif arm == "transfer":
        parent = root / "v6f"
        expected = "414183879c5a26dcb996916a8740866c85db7952cf77dcc817256ffb78a1f692"
        # Only positive tokens from consensus count. Do not teach absent names as O.
        with (work / "corpus-d/training.jsonl").open(encoding="utf8") as stream:
            ai = [dict(r, annotation=dict(r["annotation"], coverage="partial"))
                  for r in map(json.loads, stream) if r["dataset"] == "kk-fresh-train-consensus-v2-20261218"
                  and r["annotation"].get("ai_verified") and gold(r) and not r.get("unknown")][:1200]
        if len(ai) != 1200:
            raise ValueError("missing positives")
        sample += tt.view_rows(ai, "unglue-v1")
        params.update(partial_weight=.25)
    else:
        raise ValueError("unknown arm")
    if provenance.weights_digest(parent) != expected:
        raise ValueError("parent mismatch")
    path = root / arm
    meta = root / (arm + ".json")
    if not meta.exists():
        result = train(path, corpus, sample, dev[:512], params, 23, parent)
        write(meta, dict(result, parent=expected, events=counts, predictions=pins))
    record = json.loads(meta.read_text())
    if (record["sha256"] != provenance.weights_digest(path)
            or record["settings"]["row_sha256"] != digest(sample) or record["predictions"] != pins):
        raise ValueError("continuation mismatch")
    original = inputs(work)[16000:] + ai_rows(work)
    raw = predict(path, tt.view_rows(original, "unglue-v1"))
    out = []
    for row, spans in zip(original, raw, strict=True):
        text = row["text"]
        origin = glue_view(text)[1]
        out.append([(*view_offsets(origin, s, e), p) for s, e, p in spans]
                   if _scope_matches(MODEL_SCOPE, text) else [])
    write(root / (arm + "-dev.json"), out)


def high_confidence(base, repair, text=None, protected=()):
    kept = list(base)
    for a, b, score in repair:
        if text is not None and (len(text[a:b].split()) < 2 or overlap((a, b), protected)):
            continue
        if score >= .90 and not overlap((a, b), [(s, e) for s, e, _ in kept]):
            kept.append((a, b, score))
    return sorted(kept, key=lambda x: (x[0], x[1]))


def evaluate(work, root, cache, names):
    from kk_org_fusion import ai_rows, inputs, changed_application, measure, extract
    from privacyguard.detection_ner import MODEL_LABELS, MODEL_SCOPE, OnnxNerModel, model_digest

    original = inputs(work)[16000:] + ai_rows(work)
    def read(path):
        return json.loads(path.read_text())
    domains = ["kaznerd-valid"] * 10980 + read(cache / "v10-domains.json")
    raw, base = (read(cache / f"v10-{key}.json") for key in ("raw", "base"))
    selected = [i for i, key in enumerate(domains) if key]
    if len(selected) != 13759 or not len(original) == len(raw) == len(base) == len(domains):
        raise ValueError("development alignment")
    for name in names:
        if name in ("guarded", "offline"):
            extra = read(root / "repair-dev.json")
            if name == "offline":
                path = root / "export/int8-embeddings-per-row-latin-cyrillic"
                origin = provenance.require_parent_integrity(path, allow_research=False)
                if origin["source"]["artifact"]["sha256"] != read(root / "repair.json")["sha256"]:
                    raise ValueError("wrong export")
                model = OnnxNerModel(path, model_digest(path), labels=MODEL_LABELS, scope=MODEL_SCOPE,
                                     threshold=.70, threads=4)
                extra = extract(model, original)
            candidates = [high_confidence(b, r, row["text"], [(a, e) for a, e, _ in findings])
                          for b, r, row, findings in zip(raw, extra, original, base, strict=True)]
        elif name == "cascade":
            candidates = [high_confidence(b, r) for b, r in zip(
                raw, read(root / "repair-dev.json"), strict=True)]
        else:
            candidates = raw if name == "V6f" else read(root / (name + "-dev.json"))
        if len(candidates) != len(original):
            raise ValueError("incomplete output")
        rows, baseline, before, after = ([seq[i] for i in selected] for seq in (original, base, raw, candidates))
        changed, count = changed_application(rows, baseline, before, after)
        result = {"replayed": count, "proposals": digest(candidates)}
        for key in sorted(set(filter(None, domains))) + ["AI"]:
            chosen = [j for j, i in enumerate(selected)
                      if (domains[i] != "kaznerd-valid" if key == "AI" else domains[i] == key)]
            subset = [rows[i] for i in chosen]
            findings = [changed[i] for i in chosen]
            result[key] = {c: measure(subset, findings, c) for c in (ORG, "PERSON")}
            if key in ("AI", "kaznerd-valid", "kk-official-news"):
                m = result[key][ORG]
                print(name, key, m["residual_mentions"], m["precision"], m["exact_f1"],
                      result[key]["PERSON"]["residual_mentions"], flush=True)
        def other(items):
            return sorted(tuple(x) for x in items if x[2] not in (ORG, "PERSON"))
        result["other_changed"] = sum(other(a) != other(b) for a, b in zip(baseline, changed, strict=True))
        write(cache / ("v10-" + name + ".json"), result)


if __name__ == "__main__":
    work, root = map(Path, sys.argv[1:3])
    if "--index" in sys.argv:
        save_index(work, root, dict(a=sys.argv[4], b=sys.argv[5]))
    elif "--continue" in sys.argv:
        for name in sys.argv[6:]:
            continuation(work, root, dict(a=sys.argv[4], b=sys.argv[5]), name)
    elif "--score" in sys.argv:
        evaluate(work, root, Path(sys.argv[4]), sys.argv[5:])
    elif "--baseline" in sys.argv:
        from kk_org_fusion import ai_rows, inputs, extract, encoder, application, packaged_model, domains
        cache = Path(sys.argv[4])
        rows = inputs(work)[16000:] + ai_rows(work)
        write(cache / "v10-domains.json", domains(work, Path(sys.argv[5])))
        write(cache / "v10-raw.json", extract(encoder(work, "V6f"), rows))
        write(cache / "v10-base.json", application(rows, packaged_model()))
    else:
        mine(work, root, "--enriched" in sys.argv)
