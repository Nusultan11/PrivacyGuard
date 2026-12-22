"""V16 Kazakh business-document calibrated 3-family annotation (QR-15).

Extends V15 (`evaluation/kk_v15_annotate.py`) with:
1. Self-contained GPU passes for `gliner-multi-v2.1` (Apache-2.0, DeBERTa-v3 zero-shot,
   zero KazNERD or e5-small ancestry) and the KazNERD 3-encoder ensemble
   (`xlm-roberta-large-kaznerd`, `kk-bert-small-morph-bpe-kaznerd`,
   `kk-bert-small-unigram-kaznerd`), plus `detection.v35` application pipeline pass.
2. Business-document boundary refinement (`refine_biz_org_span`):
   - Balances guillemets/quotes (`«...»`, `"..."`)
   - Attaches compound & single trailing legal forms (`ҰК АҚ`, `ҰАҚ АҚ`, `ҰБХ АҚ`,
     `ЖШС`, `АҚ`, `КММ`, `МКҚК`, `КМҚК`, `РМК`, `РМҚК`, `МҚҰ`, `ӨК`, `ҚҚ`, `ҚБ`,
     `ТОО`, `АО`, `ММ`, `LLC`, `LLP`, `Ltd.`, `Inc.`, `Corp.`, `JSC`, `PLC`, `GmbH`)
     with Kazakh case suffixes, plus full-text legal forms (`жауапкершілігі шектеулі
     серіктестігі...`, `акционерлік қоғамы...`)
   - Attaches preceding legal forms before quoted commercial names (`ЖШС «...»`, `АҚ «...»`,
     `ТОО «...»`, `АО «...»`)
   - Demotes bare generic contract/business/institutional role heads (`тапсырыс беруші`,
     `орындаушы`, `жеткізуші`, `мердігер`, `тарап`, `абонент`, `компания`, `банк`, etc.)
     to `uncertain` (`-100`, never negative examples, QR-02).
3. Explicit calibration on `kk-fresh-dev-r2-20261217` (gate: overlap P >= 0.90, fn_sup <= 0.10)
   with explicit shared-ancestry disclosure before assembling `ai_documents_v1` releases.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

import ai_annotation as ai  # noqa: E402
import kk_v14_annotate as v14  # noqa: E402
import kk_v15_annotate as v15  # noqa: E402

PROTOCOL = "kk-org-v16-biz-gliner-3fam-v1"
GATE = {"overlap_precision": 0.90, "false_negative_supervision": 0.10}

# Compound and single trailing legal forms (Kazakh, Russian, Latin) + optional Kazakh case suffix
BIZ_LEGAL_SUFFIX = re.compile(
    r"^(?:\s+(?:ҰК|ҰАҚ|ҰБХ|ШЖҚ))?\s+(?:ЖШС|АҚ|КММ|МКҚК|КМҚК|РМК|РМҚК|МҚҰ|ӨК|ҰК|ҰАҚ|ҰБХ|ҚҚ|ҚБ|ТОО|АО|ММ|ООО|ПАО|ОАО|ЗАО|"
    r"LLC|L\.L\.C\.|LLP|L\.L\.P\.|Ltd\.?|Inc\.?|Corp\.?|JSC|PLC|GmbH|S\.A\.|B\.V\.|N\.V\.)"
    r"(?:[-–][а-яәғқңөұүһі]+)?(?=$|[\s,.;:!?()\]])",
    re.UNICODE,
)
BIZ_FULL_LEGAL_SUFFIX = re.compile(
    r"^\s+(?:жауапкершілігі\s+шектеулі\s+серіктестіг[іи](?:нің|не|н|нде|нен|мен)?|"
    r"акционерлік\s+қоғам[ыі](?:ның|на|н|нда|нан|мен)?|"
    r"ұлттық\s+(?:компаниясы|басқарушы\s+холдингі)(?:ның|на|н|нда|нан|мен)?)"
    r"(?=$|[\s,.;:!?()\]])",
    re.I | re.UNICODE,
)
BIZ_LEGAL_PREFIX = re.compile(
    r"(?:^|(?<=[\s(\[«\"—–-]))(?:ЖШС|АҚ|ТОО|АО|МКҚК|КМҚК|РМК|КММ|ҰК|ҰАҚ|МҚҰ|ООО|ПАО)\s+$",
    re.UNICODE,
)
BIZ_GENERIC_BARE = re.compile(
    r"^(?:мәслихат|министрлік|департамент|басқарма|комитет|қоғам|серіктестік|банк|сот|"
    r"агенттік|ұйым|мекеме|кәсіпорын|әкімдік|әкім|компания|холдинг|корпорация|филиал|өкілдік|"
    r"тапсырыс\s+беруші|орындаушы|жеткізуші|мердігер|тарап|тараптар|клиент|абонент|оператор|"
    r"инвестор|акционер|кредитор|қарыз\s+алушы|директорлар\s+кеңесі|басқарма|"
    r"аудандық\s+мәслихат|қалалық\s+мәслихат|облыстық\s+мәслихат|"
    r"мемлекеттік\s+органдар|жергілікті\s+атқарушы\s+органдар)"
    r"(?:ы|і|тың|тің|дың|дің|ның|нің|қа|ке|ға|ге|та|те|да|де|нан|нен|тан|тен|пен|бен|мен|лар|лер|дар|дер|тар|тер)?$",
    re.I | re.UNICODE,
)


def refine_biz_org_span(line: str, s: int, e: int) -> tuple[int, int] | None:
    """Business-domain Kazakh boundary refinement: balance quotes, attach preceding/trailing
    legal forms (including compound `ҰК АҚ` and full-text forms), demote bare generic/contract
    role heads to uncertain (return None)."""
    if s > 0 and e < len(line):
        if (line[s - 1] == "«" and line[e] == "»") or (line[s - 1] == '"' and line[e] == '"'):
            s -= 1
            e += 1
    txt = line[s:e]
    if "«" in txt and "»" not in txt and e < len(line) and line[e] == "»":
        e += 1
    if "»" in txt and "«" not in txt and s > 0 and line[s - 1] == "«":
        s -= 1
    # Attach preceding legal form when span starts with a quoted name (e.g. `ЖШС «Алатау»`)
    if line[s:e].startswith(("«", '"')):
        m_pre = BIZ_LEGAL_PREFIX.search(line[:s])
        if m_pre:
            s = m_pre.start()
    # Attach trailing legal form (abbreviated or full-text, up to 2 passes for compound forms)
    for _ in range(2):
        m_lf = BIZ_LEGAL_SUFFIX.match(line[e:])
        if m_lf:
            e += m_lf.end()
            continue
        m_full = BIZ_FULL_LEGAL_SUFFIX.match(line[e:])
        if m_full:
            e += m_full.end()
            continue
        break
    s, e = ai.trim(line, s, e)
    if s >= e:
        return None
    if BIZ_GENERIC_BARE.match(line[s:e].strip()):
        return None
    return s, e


def combine_biz_3fam(
    rule: str,
    segs: list[str],
    gliner: set,
    ens_mentions: set,
    ens_uncertain: set,
    pipe: set,
) -> tuple[set, set, Counter]:
    """Combine {GLiNER-multi-v2.1, KazNERD-ensemble, detection.v35} with business refinement."""
    go = {m for m in gliner if m[3] == "ORGANIZATION"}
    eo = {m for m in ens_mentions if m[3] == "ORGANIZATION"}
    pio = {m for m in pipe if m[3] == "ORGANIZATION"}

    gi, ei, pii = v14._index(go), v14._index(eo), v14._index(pio)
    raw_org = (
        {m for m in pio if v14._hit(m, gi) or v14._hit(m, ei)}
        | {m for m in go if not v14._hit(m, pii) and v14._hit(m, ei)}
    )

    org, demoted = set(), set()
    agree = Counter()
    for i, s, e_, cat in raw_org:
        span_key = (i, s, e_, cat)
        has_g = v14._hit(span_key, gi)
        has_e = v14._hit(span_key, ei)
        has_pi = v14._hit(span_key, pii)
        if rule == "v16_biz_refined":
            res = refine_biz_org_span(segs[i], s, e_)
        elif rule == "v15_3fam_refined":
            res = v15.refine_org_span(segs[i], s, e_)
        else:
            res = (s, e_)
        if res is None:
            demoted.add((i, s, e_))
            agree["demoted_generic_head"] += 1
            continue
        if res != (s, e_):
            agree["boundary_refined"] += 1
        s, e_ = res
        org.add((i, s, e_, cat))
        if has_g and (has_e or has_pi):
            agree["org_cross_family_gliner_plus_enc"] += 1
        elif has_e and has_pi:
            agree["org_encoder_only_correlated"] += 1
        if not has_pi:
            agree["org_discovered_beyond_v15"] += 1

    gp = {m for m in gliner if m[3] == "PERSON"}
    ep = {m for m in ens_mentions if m[3] == "PERSON"}
    pip = {m for m in pipe if m[3] == "PERSON"}
    gpi, epi, pipi = v14._index(gp), v14._index(ep), v14._index(pip)
    per = (
        {m for m in pip if v14._hit(m, gpi) or v14._hit(m, epi)}
        | {m for m in gp if not v14._hit(m, pipi) and v14._hit(m, epi)}
    )

    accepted = set(ai.flat(org | per))
    acc_i = v14._index(accepted)
    unc_all = {m[:3] for m in go | eo | pio | gp | ep | pip} | ens_uncertain | demoted
    regions = sorted(u for u in unc_all if not v14._hit((*u, "?"), acc_i))
    import annotation as ann_mod
    merged = []
    for i, s, e_ in regions:
        seg = segs[i]
        s, e_ = ai.trim(seg, s, e_)
        while s < e_ and ann_mod.blank(seg[s]):
            s += 1
        while e_ > s and ann_mod.blank(seg[e_ - 1]):
            e_ -= 1
        if s >= e_ or "\n" in seg[s:e_]:
            continue
        if merged and merged[-1][0] == i and s <= merged[-1][2]:
            merged[-1] = (i, merged[-1][1], max(merged[-1][2], e_))
        else:
            merged.append((i, s, e_))
    return accepted, set(merged), agree


def _load_docs(pool: Path | None, r2_dev: bool, data_cache: Path, private_releases: Path) -> list[dict]:
    if r2_dev:
        docs, _, _ = v14._load_r2_dev(data_cache, private_releases)
        return docs
    assert pool is not None
    return [json.loads(line) for line in pool.read_text(encoding="utf-8").splitlines() if line.strip()]


def cmd_pass_gliner(args) -> int:
    """Run GLiNER-multi-v2.1 zero-shot span extractor on GPU over a pool or R2 dev."""
    import torch
    from gliner import GLiNER

    docs = _load_docs(args.pool, args.r2_dev, args.data_cache, args.private_releases)
    spec = v14._model_specs()["gliner-multi-v2.1"]
    device = "cuda" if torch.cuda.is_available() else "cpu"
    t0 = time.time()
    print(f"[gliner] loading {spec['repo']}@{spec['revision'][:12]} on {device} for {len(docs)} docs...", flush=True)
    model = GLiNER.from_pretrained(spec["repo"], revision=spec["revision"]).to(device)
    labels = ["organization", "company", "person"]
    label_map = {"organization": "ORGANIZATION", "company": "ORGANIZATION", "person": "PERSON"}

    out = []
    for idx, doc in enumerate(docs):
        spans = set()
        for seg_i, text in enumerate(doc["segments"]):
            if not text.strip():
                continue
            # Chunk long paragraphs at 1200 chars on sentence/space boundaries so DeBERTa window stays clean
            pos = 0
            while pos < len(text):
                end = min(len(text), pos + 1200)
                if end < len(text):
                    cut = text.rfind(" ", pos + 800, end)
                    if cut > pos:
                        end = cut
                chunk = text[pos:end]
                preds = model.predict_entities(chunk, labels, threshold=0.45)
                for p in preds:
                    cat = label_map.get(p["label"])
                    if not cat:
                        continue
                    s, e = ai.trim(text, pos + int(p["start"]), pos + int(p["end"]))
                    if s < e:
                        spans.add((seg_i, s, e, cat))
                pos = end
        out.append([list(m) for m in sorted(ai.flat(spans))])
        if (idx + 1) % 25 == 0 or (idx + 1) == len(docs):
            print(f"[gliner] {idx + 1}/{len(docs)} docs ({round(time.time() - t0, 1)}s)", flush=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return 0


def cmd_pass_ensemble(args) -> int:
    """Run KazNERD 3-encoder ensemble on GPU over a pool or R2 dev."""
    import kk_org_teacher as kkt

    docs = _load_docs(args.pool, args.r2_dev, args.data_cache, args.private_releases)
    t0 = time.time()
    print(f"[ensemble] running 3 KazNERD encoders on {len(docs)} docs...", flush=True)
    ens = kkt.ensemble_pass(docs)
    out = [
        {
            "mentions": [list(m) for m in sorted(rec["mentions"])],
            "uncertain": [list(u) for u in sorted(rec["uncertain"])],
        }
        for rec in ens
    ]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(f"[ensemble] done in {round(time.time() - t0, 1)}s", flush=True)
    return 0


def cmd_pass_pipeline(args) -> int:
    """Run shipped detection.v35 application pipeline over a pool or R2 dev."""
    import kk_org_teacher as kkt

    docs = _load_docs(args.pool, args.r2_dev, args.data_cache, args.private_releases)
    t0 = time.time()
    print(f"[pipeline] running shipped application pipeline on {len(docs)} docs...", flush=True)
    pipe = kkt.pipeline_pass(docs)
    out = [[list(m) for m in sorted(mset)] for mset in pipe]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(f"[pipeline] done in {round(time.time() - t0, 1)}s", flush=True)
    return 0


def cmd_calibrate(args) -> int:
    """Calibrate V16 3-family GLiNER + KazNERD-ensemble + detection.v35 consensus on R2 dev."""
    import kk_org_teacher as kkt
    from privacyguard.policies import POLICY_VERSION

    r2_docs, r2_gold, r2_meta = v14._load_r2_dev(args.data_cache, args.private_releases)
    gl_r2 = json.loads(args.r2_gliner.read_text(encoding="utf-8"))
    ens_r2 = json.loads(args.r2_ens.read_text(encoding="utf-8"))
    pipe_r2 = json.loads(args.r2_pipe.read_text(encoding="utf-8"))

    rules = ("v14_3fam_pipe_pref", "v15_3fam_refined", "v16_biz_refined")
    results, agreement = {}, {}
    for rule in rules:
        acc, unc = {}, {}
        tot_ag = Counter()
        for doc, g, e_rec, pi in zip(r2_docs, gl_r2, ens_r2, pipe_r2, strict=True):
            a, u, ag = combine_biz_3fam(
                rule,
                doc["segments"],
                {tuple(m) for m in g},
                {tuple(m) for m in e_rec["mentions"]},
                {tuple(u_) for u_ in e_rec["uncertain"]},
                {tuple(m) for m in pi},
            )
            acc[doc["document_id"]] = a
            unc[doc["document_id"]] = u
            tot_ag.update(ag)
        results[rule] = kkt.supervision_quality(r2_gold, acc, unc)
        agreement[rule] = dict(sorted(tot_ag.items()))

    eligible = [
        r for r in rules
        if results[r]["ORGANIZATION"]["false_negative_supervision_rate"] is not None
        and results[r]["ORGANIZATION"]["false_negative_supervision_rate"] <= GATE["false_negative_supervision"]
        and (results[r]["ORGANIZATION"]["overlap"]["precision"] or 0) >= GATE["overlap_precision"]
    ]
    chosen = max(eligible, key=lambda r: (results[r]["ORGANIZATION"]["exact"]["f1"] or 0, r), default=None)

    receipt = {
        "protocol": PROTOCOL,
        "stage": "calibrate",
        "policy_version": POLICY_VERSION,
        "gate": GATE,
        "selection": "highest exact ORGANIZATION F1 on R2 dev among rules passing overlap_precision>=0.90 and fn_sup<=0.10",
        "shared_ancestry_disclosure": (
            "gliner-multi-v2.1 (urchade/gliner_multi-v2.1, Apache-2.0, DeBERTa-v3 zero-shot) shares zero "
            "KazNERD or e5-small ancestry. detection.v35 (V15 e5-small-l12) and the KazNERD 3-encoder ensemble "
            "share kaznerd-train ancestry; cross-family agreement (org_cross_family_gliner_plus_enc) vs "
            "encoder-only correlated agreement (org_encoder_only_correlated) is explicitly disclosed."
        ),
        "references": {"r2_dev": r2_meta},
        "teachers": {
            "zero_shot": "gliner-multi-v2.1",
            "ensemble": list(v14.ENSEMBLE_TEACHERS),
            "pipeline": POLICY_VERSION,
        },
        "r2_dev_rules": results,
        "teacher_agreement_breakdown": agreement,
        "chosen_rule": chosen,
        "training_gate_passed": chosen is not None,
        "python": platform.python_version(),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for r in rules:
        o = results[r]["ORGANIZATION"]
        mark = " <-- CHOSEN" if r == chosen else ""
        print(
            f"{r:22s} | ovP={o['overlap']['precision']:.4f} ovR={o['overlap']['recall']:.4f} "
            f"ovF1={o['overlap']['f1']:.4f} | exF1={o['exact']['f1']:.4f} | "
            f"fn_sup={o['false_negative_supervision_rate']:.4f}{mark}",
            flush=True,
        )
    return 0


def cmd_assemble(args) -> int:
    """Assemble validated ai_documents_v1 release from pool + GLiNER + ensemble + pipeline."""
    import annotation

    cal = json.loads(args.calibration.read_text(encoding="utf-8"))
    if not cal.get("training_gate_passed") or not cal.get("chosen_rule"):
        raise SystemExit("calibration gate did not pass")
    rule = args.rule or cal["chosen_rule"]

    pool_bytes = args.pool.read_bytes()
    pool_sha = hashlib.sha256(pool_bytes).hexdigest()
    docs = [json.loads(line) for line in pool_bytes.decode("utf-8").splitlines() if line.strip()]
    gl_all = json.loads(args.gliner_cache.read_text(encoding="utf-8"))
    ens_all = json.loads(args.ens_cache.read_text(encoding="utf-8"))
    pipe_all = json.loads(args.pipe_cache.read_text(encoding="utf-8"))
    if not (len(docs) == len(gl_all) == len(ens_all) == len(pipe_all)):
        raise SystemExit("cache length mismatch with pool")

    release_lines = []
    counts = Counter()
    by_domain = Counter()
    by_source = Counter()
    org_by_domain = Counter()
    neg_by_domain = Counter()
    tot_agree = Counter()
    groups = set()

    for doc, g_rec, e_rec, pi_rec in zip(docs, gl_all, ens_all, pipe_all, strict=True):
        accepted, uncertain, ag = combine_biz_3fam(
            rule,
            doc["segments"],
            {tuple(m) for m in g_rec},
            {tuple(m) for m in e_rec["mentions"]},
            {tuple(u_) for u_ in e_rec["uncertain"]},
            {tuple(m) for m in pi_rec},
        )
        tot_agree.update(ag)
        segs = doc["segments"]
        mentions = []
        org_segs = set()
        person_links: dict[str, int] = {}
        for i, s, e_, cat in sorted(accepted):
            if cat == "PERSON":
                key = segs[i][s:e_].strip().casefold()
                eid = person_links.setdefault(key, len(person_links) + 1)
            else:
                eid = None
            mentions.append([i, s, e_, cat, eid])
            counts[f"mentions:{cat}"] += 1
            if cat == "ORGANIZATION":
                org_by_domain[doc["domain"]] += 1
                org_segs.add(i)
        unc_list = [list(u) for u in sorted(uncertain)]
        counts["uncertain_regions"] += len(unc_list)
        counts["segments"] += len(segs)
        counts["segments_with_org"] += len(org_segs)
        counts["segments_without_org_neg"] += len(segs) - len(org_segs)
        neg_by_domain[doc["domain"]] += len(segs) - len(org_segs)
        by_domain[doc["domain"]] += 1
        by_source[doc["source"]] += 1
        groups.add(doc["source_group"])
        row = {
            "format": annotation.AI_FORMAT,
            "categories": ["ORGANIZATION", "PERSON"],
            "document": {
                "document_id": doc["document_id"],
                "source_group": doc["source_group"],
                "source_record": doc["source_record"],
                "source_sha256": doc["source_sha256"],
                "domain": doc["domain"],
                "language": "kk",
                "segments": segs,
            },
            "mentions": mentions,
            "uncertain": unc_list,
        }
        release_lines.append(json.dumps(row, ensure_ascii=False))

    release_bytes = ("\n".join(release_lines) + "\n").encode("utf-8")
    validated = list(annotation.release_rows(release_bytes, annotation.AI_FORMAT))
    if len(validated) != len(docs):
        raise SystemExit(f"validated count mismatch: {len(validated)} != {len(docs)}")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(release_bytes)
    rel_sha = hashlib.sha256(release_bytes).hexdigest()

    receipt = {
        "protocol": cal["protocol"],
        "stage": "assemble",
        "rule": rule,
        "calibration_sha256": hashlib.sha256(args.calibration.read_bytes()).hexdigest(),
        "pool_sha256": pool_sha,
        "documents": len(validated),
        "groups": len(groups),
        "release_sha256": rel_sha,
        "release_bytes": len(release_bytes),
        "counts": dict(sorted(counts.items())),
        "teacher_agreement_breakdown": dict(sorted(tot_agree.items())),
        "by_source": dict(sorted(by_source.items())),
        "by_domain": dict(sorted(by_domain.items())),
        "org_mentions_by_domain": dict(sorted(org_by_domain.items())),
        "neg_segments_by_domain": dict(sorted(neg_by_domain.items())),
        "python": platform.python_version(),
    }
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    args.receipt.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(receipt, indent=2), flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("pass-gliner", "pass-ensemble", "pass-pipeline"):
        p = sub.add_parser(name)
        p.add_argument("--pool", type=Path, default=None)
        p.add_argument("--r2-dev", action="store_true")
        p.add_argument("--data-cache", type=Path, default=Path(r"C:\Users\nurs\AppData\Local\PrivacyGuard\cache"))
        p.add_argument("--private-releases", type=Path, default=Path(r"G:\Мой диск\PrivacyGuard"))
        p.add_argument("--out", type=Path, required=True)

    p_cal = sub.add_parser("calibrate")
    p_cal.add_argument("--data-cache", type=Path, default=Path(r"C:\Users\nurs\AppData\Local\PrivacyGuard\cache"))
    p_cal.add_argument("--private-releases", type=Path, default=Path(r"G:\Мой диск\PrivacyGuard"))
    p_cal.add_argument("--r2-gliner", type=Path, required=True)
    p_cal.add_argument("--r2-ens", type=Path, required=True)
    p_cal.add_argument("--r2-pipe", type=Path, required=True)
    p_cal.add_argument("--out", type=Path, required=True)

    p_asm = sub.add_parser("assemble")
    p_asm.add_argument("--pool", type=Path, required=True)
    p_asm.add_argument("--calibration", type=Path, required=True)
    p_asm.add_argument("--rule", type=str, default=None)
    p_asm.add_argument("--gliner-cache", type=Path, required=True)
    p_asm.add_argument("--ens-cache", type=Path, required=True)
    p_asm.add_argument("--pipe-cache", type=Path, required=True)
    p_asm.add_argument("--out", type=Path, required=True)
    p_asm.add_argument("--receipt", type=Path, required=True)

    args = parser.parse_args()
    if args.cmd == "pass-gliner":
        return cmd_pass_gliner(args)
    if args.cmd == "pass-ensemble":
        return cmd_pass_ensemble(args)
    if args.cmd == "pass-pipeline":
        return cmd_pass_pipeline(args)
    if args.cmd == "calibrate":
        return cmd_calibrate(args)
    return cmd_assemble(args)


if __name__ == "__main__":
    raise SystemExit(main())
