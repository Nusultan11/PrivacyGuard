"""Aggregate V6f error taxonomy on V10 development lines. Counts only; no text leaves the workstation."""
import json, sys, re
from collections import Counter, defaultdict
from pathlib import Path
sys.path[:0] = [str(Path(__file__).parent)]
from kk_org_fusion import inputs, ai_rows, gold, overlap, ORG
from kk_org_oof import high_confidence

work, root, cache = map(Path, sys.argv[1:4])
rd = lambda p: json.loads(Path(p).read_text())
original = inputs(work)[16000:] + ai_rows(work)
domains = ["kaznerd-valid"] * 10980 + rd(cache / "v10-domains.json")
base = rd(cache / "v10-base.json")
raw = rd(cache / "v10-raw.json")
rep = rd(root / "repair-dev.json")
guard = [high_confidence(b, r, row["text"], [(a, e) for a, e, _ in f])
         for b, r, row, f in zip(raw, rep, original, base)]

def kind(text, a, b, row):
    s = text[a:b]; toks = s.split()
    k = []
    if len(toks) == 1: k.append("single_token")
    if s[:1].islower(): k.append("lowercase_start")
    if any(ch.isdigit() for ch in s): k.append("digit")
    if overlap((a, b), gold(row, "PERSON")): k.append("overlaps_person_gold")
    if overlap((a, b), [tuple(u) for u in row.get("unknown", [])]): k.append("in_unknown")
    if re.search(r"[A-Za-z]", s) and not re.search(r"[А-Яа-яӘәҒғҚқҢңӨөҰұҮүҺһІі]", s): k.append("latin_only")
    return k or ["other"]

out = {}
for cohort in ("kaznerd-valid", "AI"):
    sel = [i for i, d in enumerate(domains) if d and ((d != "kaznerd-valid") if cohort == "AI" else d == cohort)]
    fp, miss, bnd = Counter(), Counter(), Counter()
    perdom = defaultdict(Counter)
    for i in sel:
        row, text = original[i], original[i]["text"]; truth = gold(row)
        pred = [(a, b) for a, b, c in base[i] if c == ORG]
        for a, b in pred:
            if not overlap((a, b), truth):
                for k in kind(text, a, b, row): fp[k] += 1
                fp["TOTAL"] += 1; perdom[domains[i]]["fp"] += 1
        for s, e in truth:
            cov = any(a <= s and e <= b for a, b in pred)
            if cov: continue
            if overlap((s, e), pred): bnd["under_coverage"] += 1; bnd[f"gold_tokens_{min(len(text[s:e].split()),5)}"] += 1
            else:
                miss["TOTAL"] += 1; miss[f"gold_tokens_{min(len(text[s:e].split()),5)}"] += 1
                if text[s:e].isupper() or re.fullmatch(r"[A-ZА-ЯӘҒҚҢӨҰҮҺІ]{2,}\S*", text[s:e].split()[0]): miss["abbrev_start"] += 1
                if any(c in text[s:e] for c in "«\"“"): miss["quoted"] += 1
            perdom[domains[i]]["residual"] += 1
        # guarded delta
        g = [(a, b) for a, b, _ in guard[i]]; r0 = [(a, b) for a, b, _ in raw[i]]
        for a, b in set(g) - set(r0):
            perdom[domains[i]]["guard_add_correct" if overlap((a, b), truth) else "guard_add_fp"] += 1
    out[cohort] = dict(lines=len(sel), false_positive_kinds=dict(sorted(fp.items())),
                       complete_misses=dict(sorted(miss.items())), under_coverage=dict(sorted(bnd.items())),
                       by_domain={d: dict(sorted(c.items())) for d, c in sorted(perdom.items())})

import hashlib, platform, subprocess, privacyguard
head = json.loads((Path("docs/quality/ml/kk-org-v10-20261219/development.json")).read_text(encoding="utf8"))
receipt = {k: head[k] for k in ("privacyguard", "policy", "rule_inventory_sha256", "corpus", "datasets")}
receipt["git"] = dict(commit=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                      src_modified=bool(subprocess.check_output(["git", "status", "--porcelain", "src"], text=True).strip()))
receipt.update(python=platform.python_version(), platform=platform.platform(),
               script_lf_sha256=hashlib.sha256(Path(__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
               inputs={k: hashlib.sha256(Path(v).read_bytes()).hexdigest() for k, v in dict(
                   base=cache / "v10-base.json", raw=cache / "v10-raw.json", domains=cache / "v10-domains.json",
                   repair=root / "repair-dev.json").items()},
               method=("V6f 1.31.1 application findings on the V10 development lines. Same-category overlap. "
                       "A false positive overlaps no gold ORGANIZATION. A complete miss overlaps no prediction; under-coverage "
                       "overlaps without containment. Kinds are overlapping indicators. guard_add counts V10 guarded raw "
                       "proposals absent from V6f raw output."),
               command="python evaluation/kk_org_errors.py <v8> <v10> <cache> <receipt>", results=out)
Path(sys.argv[4]).write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
