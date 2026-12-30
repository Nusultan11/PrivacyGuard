"""Development only. Historical panel, extension and auxiliary diagnostics stay separate."""
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import file_privacy as fp
import v28 as v
import v28_runtime as rt


def update(cell, r, arms):
    text = r["text"]
    for arm, pred in arms.items():
        scope = set(v.LABELS[:2])
        if arm == "org" or arm.startswith("crf_"):
            scope = {"ORGANIZATION"}
        elif arm in v.ARMS or arm in rt.PINS:
            if r["dataset"] not in v.DEV[1:3]:
                scope.add("LOCATION")
        gold = [(0, a, b, k) for a, b, k in r["spans"] if k in scope]
        p = [(0, a, b, k) for a, b, k in pred if k in scope]
        scores = fp.score([text], gold, p, [s[:3] for s in p], [], scope)
        stats = cell.setdefault(arm, defaultdict(Counter))
        for k in scope:
            c = scores[k]
            stats[k].update({n: c.get(n, 0) for n in
                             "gold predicted found exact full correct fp boundary miss wrong_type".split()})
            if not c["gold"]:
                stats[k]["negative_fp"] += c["fp"]
            for _, a, b, t in gold:
                if k == t and len(text[a:b].split()) >= 4:
                    stats[k].update(long_gold=1, long_exact=(0, a, b, t) in p)
                if k == t:
                    for _, x, y, u in p:
                        if x < b and y > a and u != k:
                            stats[k]["overlap_"+u] += 1


def finish(root, rows, predictions, name):
    from v27_report import metrics
    cells = {}
    for i, r in enumerate(rows):
        arms = {k: data[i] for k, data in predictions.items()}
        keys = [r["dataset"], "v27" if r["dataset"] in v.DEV[:5] else "extension"]
        if re.search("[а-яА-Я]", r["text"]) and re.search("[a-zA-Z]", r["text"]):
            keys.append("mixed_script")
        for key in keys:
            cell = cells.setdefault(key, dict(n=0, arms={}, parity=Counter()))
            cell["n"] += 1
            update(cell["arms"], r, arms)
            for k in rt.PINS:
                if k in arms:
                    cell["parity"][k] += arms[k] == arms["span"]
    for key, cell in cells.items():
        for arm, stats in cell["arms"].items():
            for c in stats.values():
                metrics(c)
        print(key, {arm: c["ORGANIZATION"]["exact_f1"] for arm, c in cell["arms"].items()}, flush=True)
    (root/name).write_text(json.dumps(dict(inputs=fp.digest(rows), cells=cells), sort_keys=True))


def probes(root):
    import torch
    from v28_export import encoder, load, features, tensors, Tokenizer
    v.verify()
    rows, _ = v.select(False)
    texts = [r["text"] for r in rows]
    heads = {k: load(root, k)[0].cuda() for k in v.ARMS}
    model = encoder().cuda()
    tok = Tokenizer.from_file(str(v.BASE/"tokenizer.json"))
    predictions = {k: [[] for _ in rows] for k in heads}
    with torch.no_grad():
        for group in rt.batches(texts):
            ts, args = tensors(tok, [t for _, _, t in group])
            x = features(model, args)
            for k, head in heads.items():
                z = head(features(model, args, True) if k == "static" else x)
                rt.collect(predictions[k], group, ts, z.cpu().numpy(), k == "bio")
    for outputs in predictions.values():
        for line in outputs:
            line.sort()
    for k in rt.PINS:
        predictions[k] = rt.session(root, k)(texts)
    finish(root, rows, predictions, "probes.json")


def installed(root):
    from privacyguard.detection import Detector
    from privacyguard.detection_ner import packaged_model
    from privacyguard.segments import Segment
    import v26
    import v26_multi
    import v27_eval
    v.verify()
    rows, _ = v.select(False)
    models = {k: v27_eval.load(root.parent/".pg-v27-20261230", k) for k in v27_eval.ARMS}
    base, candidate = Detector(), Detector(ner_model=rt.adapter(root))
    multi = packaged_model()[1]._models[1]
    predictions = defaultdict(list)
    for start in range(0, len(rows), 256):
        segments = [Segment(str(i), r["text"]) for i, r in enumerate(rows[start:start+256])]
        def detect(detector):
            detector.prefetch(segments)
            try:
                return [detector.detect(s) for s in segments]
            finally:
                detector.release()
        hits = detect(base)
        fresh = detect(candidate)
        lines = [(s.text, [(f.start, f.end, f.entity_type) for f in fs]) for s, fs in zip(segments, hits)]
        extras = v26_multi.guarded(lines, "short", multi)
        for s, fs, cand, extra in zip(segments, hits, fresh, extras, strict=True):
            raw = {k: v27_eval.predict(m, s.text) for k, m in models.items()}
            for k, spans in raw.items():
                predictions["crf_"+k].append([(a, b, "ORGANIZATION") for a, b in spans])
            for k, findings in dict(base=fs, multi=v26.resolve(s, fs, extra), candidate=cand,
                                    learned=v26.resolve(s, fs, raw["joint"])).items():
                predictions[k].append([(f.start, f.end, f.entity_type) for f in findings])
        print(start, flush=True)
    finish(root, rows, predictions, "installed.json")


if __name__ == "__main__":
    if len(sys.argv) == 2:
        probes(Path(sys.argv[1]))
    else:
        from confirmation import install
        install(Path(sys.argv[2]))
        installed(Path(sys.argv[1]))
