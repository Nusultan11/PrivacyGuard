"""Development-only Kazakh span fusion. Never ingest test or confirmation rows."""
import hashlib
import json
import re
import sys
import platform
from collections import Counter
from pathlib import Path

import numpy as np

import provenance
import real_data
from doc_quality import _greedy_one_to_one_overlaps, _score_bucket
from privacyguard.detection import Detector
from privacyguard.policies import PolicyEngine
from privacyguard.detection_ner import packaged_model, RoutedNerModel
from privacyguard.detection_ner import MODEL_LABELS, MODEL_SCOPE, MODEL_SHA256, OnnxNerModel

ORG = "ORGANIZATION"
ROOT = Path(__file__).resolve().parents[1]
CORPUS = "b55de671259128432dd7ac2c05c8720805447c13016cdb5ea23edec735d2cdf7"


def inputs(work):
    corpus = work / "corpus-d"
    _, digest = provenance.require_corpus_integrity(
        corpus, allow_research=False, require_fresh=True, require_files=("training.jsonl", "development.jsonl"))
    if digest != CORPUS:
        raise ValueError("unexpected V8 corpus")
    rows = []
    for part, dataset in (("training", "kaznerd-train"), ("development", "kaznerd-valid")):
        with (corpus / f"{part}.jsonl").open(encoding="utf8") as stream:
            for row in map(json.loads, stream):
                if row["dataset"] != dataset:
                    continue
                if part == "training" and (row.get("unknown") or len(rows) >= 16000):
                    continue
                if row["annotation"]["coverage"] != "complete" or not row["annotation"]["human_verified"]:
                    raise ValueError("incomplete labels")
                rows.append(row)
        if len(rows) != (16000 if part == "training" else 26980):
            raise ValueError("unexpected partition size")
    return rows


def encoder(work, arm):
    path = ROOT / "src/privacyguard/models/ner-kk"
    digest = MODEL_SHA256
    if arm != "V6f":
        path = work / "local" / arm / "export/int8-embeddings-per-row-latin-cyrillic"
        record = next(m for m in provenance._models()["models"] if m["id"] == f"e5-small-kk-org-v8{arm.lower()}-20261218")
        digest = next(a["sha256"] for a in record["artifacts"] if a["kind"] == "onnx")
    provenance.require_parent_integrity(path, allow_research=False)
    model = OnnxNerModel(path, digest, labels=MODEL_LABELS, scope=MODEL_SCOPE, threshold=.70, threads=4)
    return model


def extract(model, rows):
    predictions = []
    for i in range(0, len(rows), 256):
        texts = [r["text"] for r in rows[i:i+256]]
        for t, spans in zip(texts, model.predict(texts), strict=True):
            predictions.append([(s, e, float(p)) for s, e, c, p in spans
                                if c == ORG and p >= .70 and model.applies_to(t)])
    return predictions


def application(rows, models):
    engine = PolicyEngine(Detector(ner_model=models))
    outcome = Counter()
    results = []
    for i, row in enumerate(rows):
        if i % 1000 == 0:
            print("application", i, flush=True)
        findings = real_data.pipeline_findings(row["text"], engine, "mixed", outcome)
        results.append([(f.start, f.end, f.entity_type) for f in findings])
    if outcome["documents_blocked"] or outcome["elements_blocked"]:
        raise ValueError(outcome)
    return results


def gold(row, category=ORG):
    return [(a, b) for a, b, c in row["spans"] if c == category]


def overlap(span, others):
    a, b = span
    return any(a < d and c < b for c, d in others)


def features(text, proposals):
    scores = {}
    for i, spans in enumerate(proposals):
        for a, b, p in spans:
            scores.setdefault((a, b), [0.] * len(proposals))[i] = p
    for (a, b), values in scores.items():
        name = text[a:b]
        tokens = name.split()
        # No lexical identity, publisher or document features.
        x = [1., *(p > 0 for p in values), *(10 * (p - .9) if p else 0 for p in values),
             min(4, len(tokens)), name.isupper(), "-" in name, any(c.isdigit() for c in name),
             name[0].isupper(), name[-1].islower(), a == 0, name.startswith(('\xab', '"')),
             sum(t[0].isupper() for t in tokens) > 1, len(name) < 5]
        yield (a, b), values, np.asarray(x, dtype=float)


def endings(text):
    for match in re.finditer(r"[^\W\d_]+", text.casefold()):
        word = match.group()
        if len(word) >= 4:
            yield match.end(), ("word", word)
        if len(word) >= 6:
            yield match.end(), ("suffix", word[-6:])


def learn_endings(rows):
    total, positive = Counter(), Counter()
    for row in rows:
        if (row["dataset"] != "kaznerd-train" or row.get("unknown")
                or row["annotation"]["coverage"] != "complete" or not row["annotation"]["human_verified"]):
            raise ValueError("inadmissible supervision")
        ends = {e for _, e in gold(row)}
        for end, key in endings(row["text"]):
            total[key] += 1
            positive[key] += end in ends
    return {k for k, n in total.items() if n >= 5 and positive[k] / n >= .9}


def extend(text, proposals, trusted):
    kept = list(map(tuple, proposals[0]))
    for a, b, confidence in proposals[1]:
        if overlap((a, b), [(s, e) for s, e, _ in kept]):
            continue
        if any(end == b - a and key in trusted for end, key in endings(text[a:b])):
            kept.append((a, b, confidence))
    return sorted(kept)


def fit(rows, predictions, additive, boundary=False):
    # Additive learns only new, disjoint proposals. Joint also learns vetoes and boundaries.
    samples = []
    for row, proposals in zip(rows, predictions, strict=True):
        if (row["dataset"] != "kaznerd-train" or row.get("unknown")
                or row["annotation"]["coverage"] != "complete" or not row["annotation"]["human_verified"]):
            raise ValueError("inadmissible supervision")
        truth = gold(row)
        base = [(a, b) for a, b, _ in proposals[0]]
        for span, scores, x in features(row["text"], proposals):
            if additive and overlap(span, base):
                continue
            if boundary and not overlap(span, truth):
                continue
            if not boundary and overlap(span, truth) and span not in truth:
                continue  # a boundary error is not a negative
            samples.append((x, int(span in truth)))
    x, y = map(np.asarray, zip(*samples))
    weights = np.zeros(x.shape[1])
    # L2 regularized logistic regression, Newton steps.
    for _ in range(20):
        p = 1 / (1 + np.exp(-x @ weights))
        h = x.T @ ((p * (1 - p))[:, None] * x) + np.eye(len(weights))
        weights -= np.linalg.solve(h, x.T @ (p - y) + weights)
    return weights.round(8), dict(positive=int(y.sum()), negative=int(len(y) - y.sum()))


def fuse(text, proposals, weights, additive, boundary=False):
    kept = list(map(tuple, proposals[0])) if additive else []
    ranked = sorted(((float(x @ weights), span, max(scores))
                     for span, scores, x in features(text, proposals)), reverse=True)
    if boundary:
        # Compete on exact boundaries only within an existing prediction.
        scores = {span: logit for logit, span, _ in ranked}
        kept = list(map(tuple, proposals[0]))
        for logit, (a, b), confidence in ranked:
            hits = [i for i, (s, e, _) in enumerate(kept) if a < e and s < b]
            if len(hits) == 1:
                i = hits[0]
                s, e, _ = kept[i]
                if a <= s and e <= b and logit > scores[s, e]:
                    kept[i] = (a, b, confidence)
        return sorted(kept)
    for logit, (a, b), confidence in ranked:
        if logit >= 0 and not overlap((a, b), [(s, e) for s, e, _ in kept]):
            kept.append((a, b, confidence))
    return sorted(kept)


def measure(rows, results, category=ORG):
    stats = Counter()
    for row, spans in zip(rows, results, strict=True):
        truth = gold(row, category)
        pred = [(a, b) for a, b, c in spans if c == category]
        covered = sum(any(a <= s and e <= b for a, b in pred) for s, e in truth)
        matched, multi, bridge = _greedy_one_to_one_overlaps(truth, pred)
        stats.update(documents=1, words=len(row["text"].split()), gold=len(truth), predicted=len(pred),
                     docs_with_gold=bool(truth), docs_zero_leak=bool(truth) and covered == len(truth),
                     found=sum(overlap(g, pred) for g in truth), correct=sum(overlap(p, truth) for p in pred),
                     exact=len(set(truth) & set(pred)), covered=covered, matched_1to1=matched,
                     multi_pred_collisions=multi, multi_gold_collisions=bridge,
                     covered_any=sum(any(a <= s and e <= b for a, b, _ in spans) for s, e in truth))
    return {k: v for k, v in _score_bucket(stats).items() if not k.startswith("repeat_")}


def compare(rows, predictions, seen):
    counts = Counter()
    for row, proposals in zip(rows, predictions, strict=True):
        truth = gold(row)
        text = row["text"]
        sets = [[(a, b) for a, b, _ in group] for group in proposals]
        for a, b in truth:
            name = text[a:b]
            flags = "".join(str(int(any(s <= a and b <= e for s, e in group))) for group in sets)
            counts["covered_" + flags] += 1
            for key, yes in (("unseen", name.casefold() not in seen), ("compound", len(name.split()) >= 3),
                             ("uppercase", name.isupper()), ("hyphen", "-" in name)):
                if yes:
                    counts[key + "_" + flags] += 1
        for a, b in sets[1]:
            if not overlap((a, b), truth) and not overlap((a, b), sets[0]):
                counts["C4_extra_fp"] += 1
                if overlap((a, b), gold(row, "LOCATION")):
                    counts["extra_fp_location"] += 1
                if overlap((a, b), gold(row, "PERSON")):
                    counts["extra_fp_person"] += 1
                if overlap((a, b), sets[2]):
                    counts["extra_fp_repeated_seed"] += 1
    return counts


ARMS = ("V6f", "C4", "C4r1")
AI = "kk-fresh-dev-ai-20261217"


def ai_rows(work):
    with (work / "corpus-d/development.jsonl").open(encoding="utf8") as stream:
        return [r for r in map(json.loads, stream) if r["dataset"] == AI and not r.get("unknown")
                and r["annotation"].get("ai_verified") and r["annotation"]["coverage"] == "complete"]


def changed_application(rows, base, before, after):
    """Replay changed raw proposals through Presidio on single-line development inputs."""
    changed = [i for i, (old, new) in enumerate(zip(before, after, strict=True))
               if sorted(map(tuple, old)) != sorted(map(tuple, new))]
    mapping = {}
    for i in changed:
        text = rows[i]["text"]
        if "\n" in text or mapping.setdefault(text, after[i]) != after[i]:
            raise ValueError("inconsistent replay")
    person, org = packaged_model()
    kk, other = org._models

    class Replay(OnnxNerModel):
        def __init__(self):
            self.entities, self.scope, self.sha256 = kk.entities, kk.scope, "research-replay"
            self.require_upper = kk.require_upper

        def applies_to(self, text):
            return kk.applies_to(text)

        def prefetch(self, texts):
            pass

        def release(self):
            pass

        def artifacts(self, text):
            return kk._make([(a, b, ORG, p) for a, b, p in mapping[text]], text)

    route = RoutedNerModel(ORG, (Replay(), other))
    output = list(base)
    for i, findings in zip(changed, application([rows[i] for i in changed], (person, route)), strict=True):
        output[i] = findings
    return output, len(changed)


def domains(work, storage):
    item = next(r for r in real_data.load_registry()["datasets"] if r["id"] == AI)
    return eligible_domains(work, (storage / item["private_release"]["storage"]).read_bytes(), item["sha256"])


def eligible_domains(work, data, expected_sha256):
    import annotation
    if hashlib.sha256(data).hexdigest() != expected_sha256:
        raise ValueError("AI release digest mismatch")
    index = {}
    uncertain = set()
    for doc in annotation.release_rows(data, annotation.AI_FORMAT):
        for segment in doc.segments:
            for text in segment.text.split("\n"):
                index.setdefault(text, set()).add(doc.domain)
        for i, _, _ in doc.uncertain:
            uncertain.update(doc.segments[i].text.split("\n"))
    return [None if r["text"] in uncertain or len(index.get(r["text"], ())) != 1
            else next(iter(index[r["text"]])) for r in ai_rows(work)]


def report(work, rows, ai, predictions, extra, baseline, ai_base, hashes, labels):
    for row, domain in zip(ai, labels, strict=True):
        row["domain"] = domain
    ai, extra, ai_base = map(list, zip(*((r, e, b) for r, e, b in zip(ai, extra, ai_base, strict=True)
                                         if r["domain"])))
    if len(ai) != 2779:
        raise ValueError("AI eligibility mismatch")
    train, dev = rows[:16000], rows[16000:]
    seen = {r["text"][a:b].casefold() for r in train for a, b in gold(r)}
    receipt = {
        "privacyguard": real_data.__version__, "policy": real_data.POLICY_VERSION,
        "rule_inventory_sha256": real_data.rule_inventory(), "git": real_data.git_state(),
        "python": platform.python_version(), "platform": platform.platform(), "numpy": np.__version__,
        "command": "python evaluation/kk_org_fusion.py <local-v8-work> <receipt.json> <storage-root>",
        "method": "Prepared lines, mixed document pipeline, changed KK proposals replayed, development only",
        "datasets": {r["id"]: r["sha256"] for r in real_data.load_registry()["datasets"]
                     if r["id"] in ("kaznerd-train", "kaznerd-valid", AI)},
        "corpus": CORPUS, "encoders": hashes, "training_rows": len(train), "gates": {},
        "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    }
    for name, additive in (("joint", False), ("additive", True), ("boundary", False)):
        weights, counts = fit(train, predictions[:16000], additive, name == "boundary")
        receipt["gates"][name] = dict(weights=weights.tolist(), **counts,
                                      sha256=hashlib.sha256(weights.astype("<f8").tobytes()).hexdigest())
    trusted = learn_endings(train)
    receipt["endings"] = {"keys": len(trusted), "sha256": hashlib.sha256(
        json.dumps(sorted(trusted)).encode()).hexdigest()}
    for dataset, group, outputs, base in (("kaznerd-valid", dev, predictions[16000:], baseline),
                                           (AI, ai, extra, ai_base)):
        result = receipt[dataset] = {"errors": compare(group, outputs, seen), "raw": {}, "application": {}}
        variants = dict(zip(ARMS, zip(*outputs, strict=True), strict=True))
        for name, gate in receipt["gates"].items():
            variants[name] = [fuse(r["text"], p, np.asarray(gate["weights"]), name == "additive", name == "boundary")
                              for r, p in zip(group, outputs, strict=True)]
        variants["endings"] = [extend(r["text"], p, trusted) for r, p in zip(group, outputs, strict=True)]
        for name, spans in variants.items():
            raw = [[(a, b, ORG) for a, b, _ in line] for line in spans]
            result["raw"][name] = measure(group, raw)
            results, changed = changed_application(group, base, variants["V6f"], spans)
            result["application"][name] = {
                "changed_inputs": changed, ORG: measure(group, results), "PERSON": measure(group, results, "PERSON"),
                "other_changed_lines": sum(sorted(tuple(s) for s in a if s[2] not in (ORG, "PERSON"))
                                           != sorted(tuple(s) for s in b if s[2] not in (ORG, "PERSON"))
                                           for a, b in zip(base, results, strict=True))}
            if dataset == AI:
                breakdown = result["application"][name]["domains"] = {}
                for domain in sorted(set(r["domain"] for r in group)):
                    subset, values = zip(*((r, s) for r, s in zip(group, results, strict=True)
                                           if r["domain"] == domain))
                    breakdown[domain] = measure(subset, values)
            print(dataset, name, result["application"][name][ORG]["residual_mentions"])
    return receipt


if __name__ == "__main__":
    work = Path(sys.argv[1])
    rows = inputs(work)
    ai = ai_rows(work)
    models = [encoder(work, arm) for arm in ARMS]
    hashes = {arm: model.sha256 for arm, model in zip(ARMS, models, strict=True)}
    news = list(zip(*(extract(m, rows) for m in models), strict=True))
    extra = list(zip(*(extract(m, ai) for m in models), strict=True))
    result = report(work, rows, ai, news, extra, application(rows[16000:], packaged_model()),
                    application(ai, packaged_model()), hashes, domains(work, Path(sys.argv[3])))
    with Path(sys.argv[2]).open("x", encoding="utf8") as stream:
        json.dump(result, stream, indent=2)
