"""V15 scalable, resumable 4-family Kazakh ORGANIZATION/PERSON annotation (QR-15).

Extends V14 (`evaluation/kk_v14_annotate.py`) with:
1. 4-family consensus combining two independent open-weight LLM families (`qwen2.5-7b-bnb`
   Apache-2.0, `phi-4-14b-bnb` MIT), the 3-encoder KazNERD ensemble (`xlm-roberta-large-kaznerd`,
   `kk-bert-small-morph-bpe-kaznerd`, `kk-bert-small-unigram-kaznerd`), and the shipped
   `detection.v34` application pipeline.
2. Surgical Kazakh boundary refinement (balanced guillemets/quotes, adjacent legal forms
   ЖШС/АҚ/КММ/МКҚК/КМҚК/РМК/ҰК/ҰБХ/ҚҚ/ҚБ/ТОО/АО with attached case suffixes, and demotion of
   bare generic heads to `uncertain` `-100`).
3. Explicit teacher-agreement and shared-ancestry disclosure (`both_llms`, `llm_plus_encoder`,
   `encoder_only_correlated`, `discovered_beyond_v6f`) in every calibration and annotation receipt.
4. Chunk-level resumable caching across local, Colab, and Kaggle GPU runtimes, seamlessly
   reusing all valid V14 LLM/ensemble/pipeline caches without recomputation.

All single-teacher proposals, disagreements, and demoted generic heads become `uncertain`
regions masked as `-100` during training (never negative examples, QR-02).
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

PROTOCOL = "kk-org-v15-4fam-refined-v1"
# Keep V14 cache key prefix so all 536 Qwen2.5 + 236 Phi-4 V14 chunks are reused directly!
CACHE_KEY_PROTOCOL = v14.PROTOCOL
GATE = {"overlap_precision": 0.90, "false_negative_supervision": 0.10}

RULES = (
    "v14_3fam_pipe_pref",
    "v15_3fam_refined",
    "v15_4fam_phi4_pref_raw",
    "v15_4fam_phi4_pref_refined",
    "v15_4fam_llm_required_refined",
)

LEGAL_FORM_SUFFIX = re.compile(
    r"^\s+(?:ЖШС|АҚ|КММ|МКҚК|КМҚК|РМК|ҰК|ҰБХ|ҚҚ|ҚБ|ТОО|АО|ММ)"
    r"(?:[-–][а-яәғқңөұүһі]+)?(?=$|[\s,.;:!?()\]])"
)
GENERIC_BARE = re.compile(
    r"^(?:мәслихат|министрлік|департамент|басқарма|комитет|қоғам|серіктестік|банк|сот|"
    r"агенттік|ұйым|мекеме|кәсіпорын|әкімдік|әкім|аудандық\s+мәслихат|қалалық\s+мәслихат|"
    r"облыстық\s+мәслихат|мемлекеттік\s+органдар|жергілікті\s+атқарушы\s+органдар)"
    r"(?:ы|і|тың|тің|қа|ке|та|те|да|де|нан|нен|пен|бен)?$",
    re.I,
)


def refine_org_span(line: str, s: int, e: int) -> tuple[int, int] | None:
    """Surgical Kazakh boundary refinement: balance quotes, attach immediate legal form,
    demote bare generic heads to uncertain (return None)."""
    if s > 0 and e < len(line):
        if (line[s - 1] == "«" and line[e] == "»") or (line[s - 1] == '"' and line[e] == '"'):
            s -= 1
            e += 1
    txt = line[s:e]
    if "«" in txt and "»" not in txt and e < len(line) and line[e] == "»":
        e += 1
    if "»" in txt and "«" not in txt and s > 0 and line[s - 1] == "«":
        s -= 1
    m_lf = LEGAL_FORM_SUFFIX.match(line[e:])
    if m_lf:
        e += m_lf.end()
    s, e = ai.trim(line, s, e)
    if s >= e:
        return None
    if GENERIC_BARE.match(line[s:e].strip()):
        return None
    return s, e


def load_caches(paths: list[Path]) -> dict[str, str]:
    cache: dict[str, str] = {}
    for p in paths:
        if not p.is_file():
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
                if isinstance(rec.get("key"), str) and isinstance(rec.get("response"), str):
                    cache[rec["key"]] = rec["response"]
            except json.JSONDecodeError:
                continue
    return cache


def decode_llm(model_id: str, docs: list[dict], cache: dict[str, str]) -> tuple[list[set], dict]:
    out: list[set] = []
    ok = fail = miss = total = 0
    for doc in docs:
        spans = set()
        for indices in ai.chunks(doc, limit=1600, lines=16):
            total += 1
            ct = ai.numbered(doc, indices)
            ck = hashlib.sha256(f"{CACHE_KEY_PROTOCOL}:{model_id}:{ct}".encode("utf-8")).hexdigest()[:24]
            if ck not in cache:
                miss += 1
                continue
            s, parsed_ok = v14._locate_chunk_entities(doc, indices, cache[ck])
            if parsed_ok:
                ok += 1
            else:
                fail += 1
            spans.update(s)
        out.append(set(ai.flat(spans)))
    return out, {"model": model_id, "chunks": total, "ok_chunks": ok, "fail_chunks": fail, "missing_chunks": miss}


def combine_4fam(
    rule: str,
    segs: list[str],
    q25: set,
    phi4: set,
    ens_mentions: set,
    ens_uncertain: set,
    pipe: set,
) -> tuple[set, set, Counter]:
    """Combine {Qwen2.5-7B, Phi-4-14B, KazNERD-ensemble, detection.v34} under `rule`.
    Returns (accepted_mentions, uncertain_regions, agreement_stats)."""
    qo = {m for m in q25 if m[3] == "ORGANIZATION"}
    p4o = {m for m in phi4 if m[3] == "ORGANIZATION"}
    eo = {m for m in ens_mentions if m[3] == "ORGANIZATION"}
    pio = {m for m in pipe if m[3] == "ORGANIZATION"}

    qi, p4i, ei, pii = v14._index(qo), v14._index(p4o), v14._index(eo), v14._index(pio)
    do_refine = rule.endswith("_refined")

    if rule in ("v14_3fam_pipe_pref", "v15_3fam_refined"):
        raw_org = (
            {m for m in pio if v14._hit(m, qi) or v14._hit(m, ei)}
            | {m for m in qo if not v14._hit(m, pii) and v14._hit(m, ei)}
        )
    elif rule in ("v15_4fam_phi4_pref_raw", "v15_4fam_phi4_pref_refined"):
        raw_org = (
            {m for m in p4o if v14._hit(m, pii) or v14._hit(m, qi) or v14._hit(m, ei)}
            | {m for m in pio if not v14._hit(m, p4i) and (v14._hit(m, qi) or v14._hit(m, ei))}
            | {m for m in qo if not v14._hit(m, p4i) and not v14._hit(m, pii) and v14._hit(m, ei)}
        )
    elif rule == "v15_4fam_llm_required_refined":
        raw_org = (
            {m for m in p4o if v14._hit(m, pii) or v14._hit(m, qi) or v14._hit(m, ei)}
            | {m for m in pio if not v14._hit(m, p4i) and v14._hit(m, qi)}
            | {m for m in qo if not v14._hit(m, p4i) and not v14._hit(m, pii) and v14._hit(m, ei)}
        )
    else:
        raise ValueError(f"unknown rule: {rule}")

    org, demoted = set(), set()
    agree = Counter()
    for i, s, e_, cat in raw_org:
        span_key = (i, s, e_, cat)
        has_p4 = v14._hit(span_key, p4i)
        has_q = v14._hit(span_key, qi)
        has_e = v14._hit(span_key, ei)
        has_pi = v14._hit(span_key, pii)
        if do_refine:
            res = refine_org_span(segs[i], s, e_)
            if res is None:
                demoted.add((i, s, e_))
                agree["demoted_generic_head"] += 1
                continue
            if res != (s, e_):
                agree["boundary_refined"] += 1
            s, e_ = res
        org.add((i, s, e_, cat))
        if has_p4 and has_q:
            agree["org_both_llms"] += 1
        elif (has_p4 or has_q) and (has_e or has_pi):
            agree["org_llm_plus_encoder"] += 1
        elif has_e and has_pi:
            agree["org_encoder_only_correlated"] += 1
        if not has_pi:
            agree["org_discovered_beyond_v6f"] += 1

    # PERSON: 2-of-4 consensus (pipe boundary preferred, then phi4)
    qp = {m for m in q25 if m[3] == "PERSON"}
    p4p = {m for m in phi4 if m[3] == "PERSON"}
    ep = {m for m in ens_mentions if m[3] == "PERSON"}
    pip = {m for m in pipe if m[3] == "PERSON"}
    qpi, p4pi, epi, pipi = v14._index(qp), v14._index(p4p), v14._index(ep), v14._index(pip)
    per = (
        {m for m in pip if v14._hit(m, p4pi) or v14._hit(m, qpi) or v14._hit(m, epi)}
        | {m for m in p4p if not v14._hit(m, pipi) and (v14._hit(m, qpi) or v14._hit(m, epi))}
        | {m for m in qp if not v14._hit(m, pipi) and not v14._hit(m, p4pi) and v14._hit(m, epi)}
    )

    accepted = set(ai.flat(org | per))
    acc_i = v14._index(accepted)
    unc_all = {m[:3] for m in qo | p4o | eo | pio | qp | p4p | ep | pip} | ens_uncertain | demoted
    regions = sorted(u for u in unc_all if not v14._hit((*u, "?"), acc_i))
    merged = []
    for i, s, e_ in regions:
        if merged and merged[-1][0] == i and s <= merged[-1][2]:
            merged[-1] = (i, merged[-1][1], max(merged[-1][2], e_))
        else:
            merged.append((i, s, e_))
    return accepted, set(merged), agree


def cmd_calibrate(args) -> int:
    import kk_org_teacher as kkt

    r2_docs, r2_gold, r2_meta = v14._load_r2_dev(args.data_cache, args.private_releases)
    q25_c = load_caches(args.qwen25_caches)
    p4_c = load_caches(args.phi4_caches)
    ens_r2 = json.loads(args.r2_ens.read_text(encoding="utf-8"))
    pipe_r2 = kkt.pipeline_pass(r2_docs)

    q25_r2, q25_stats = decode_llm("qwen2.5-7b-bnb", r2_docs, q25_c)
    p4_r2, p4_stats = decode_llm("phi-4-14b-bnb", r2_docs, p4_c)

    results = {}
    agreement = {}
    for rule in RULES:
        acc, unc = {}, {}
        tot_agree = Counter()
        for doc, q, p4, e_rec, pi in zip(r2_docs, q25_r2, p4_r2, ens_r2, pipe_r2, strict=True):
            a, u, ag = combine_4fam(
                rule,
                doc["segments"],
                q,
                p4,
                {tuple(m) for m in e_rec["mentions"]},
                {tuple(u_) for u_ in e_rec["uncertain"]},
                {tuple(m) for m in pi},
            )
            acc[doc["document_id"]] = a
            unc[doc["document_id"]] = u
            tot_agree.update(ag)
        results[rule] = kkt.supervision_quality(r2_gold, acc, unc)
        agreement[rule] = dict(sorted(tot_agree.items()))

    eligible = []
    for rule in RULES:
        o = results[rule]["ORGANIZATION"]
        rate = o["false_negative_supervision_rate"]
        if (rate is not None and rate <= GATE["false_negative_supervision"]
                and (o["overlap"]["precision"] or 0) >= GATE["overlap_precision"]):
            eligible.append(rule)
    chosen = max(eligible, key=lambda r: (results[r]["ORGANIZATION"]["exact"]["f1"] or 0, r), default=None)

    receipt = {
        "protocol": PROTOCOL,
        "stage": "calibrate",
        "guidelines_sha256": hashlib.sha256(v14.KK_V14_GUIDELINES.encode("utf-8")).hexdigest(),
        "gate": GATE,
        "selection": "highest exact ORGANIZATION F1 on R2 dev among rules passing overlap_precision>=0.90 and fn_sup<=0.10",
        "shared_ancestry_disclosure": (
            "detection.v34 uses shipped V6f (trained on kaznerd-train + kk-legal-ai-*), and the "
            "3-encoder KazNERD ensemble was trained on kaznerd-train. Genuine cross-family agreement "
            "(org_both_llms + org_llm_plus_encoder) is reported separately from encoder-only agreement "
            "(org_encoder_only_correlated)."
        ),
        "references": {"r2_dev": r2_meta},
        "teachers": {
            "llms": [q25_stats, p4_stats],
            "ensemble": list(v14.ENSEMBLE_TEACHERS),
            "pipeline": "detection.v34",
        },
        "r2_dev_rules": results,
        "teacher_agreement_breakdown": agreement,
        "chosen_rule": chosen,
        "training_gate_passed": chosen is not None,
        "python": platform.python_version(),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for r in RULES:
        o = results[r]["ORGANIZATION"]
        mark = " <-- CHOSEN" if r == chosen else ""
        print(
            f"{r:32s} | ovP={o['overlap']['precision']:.4f} ovR={o['overlap']['recall']:.4f} "
            f"ovF1={o['overlap']['f1']:.4f} | exP={o['exact']['precision']:.4f} "
            f"exR={o['exact']['recall']:.4f} exF1={o['exact']['f1']:.4f} | "
            f"fn_sup={o['false_negative_supervision_rate']:.4f}{mark}",
            flush=True,
        )
    return 0


def cmd_annotate_llm(args) -> int:
    """Resumable LLM teacher runner: loads any existing caches, runs only missing chunks."""
    pool_bytes = args.pool.read_bytes()
    pool_sha = hashlib.sha256(pool_bytes).hexdigest()
    if args.expect_sha256 and pool_sha != args.expect_sha256:
        raise SystemExit(f"pool sha256 mismatch: {pool_sha} != {args.expect_sha256}")
    docs = [json.loads(line) for line in pool_bytes.decode("utf-8").splitlines() if line.strip()]
    shard = [d for i, d in enumerate(docs) if i % args.num_shards == args.shard_idx]

    args.out.mkdir(parents=True, exist_ok=True)
    cache_dir = args.out / "private-cache"
    cache_dir.mkdir(parents=True, exist_ok=True)

    # Pre-seed local cache files from any resume caches
    for model_id, fname in (("qwen2.5-7b-bnb", "qwen25.jsonl"), ("phi-4-14b-bnb", "phi4.jsonl")):
        if model_id not in args.models:
            continue
        target = cache_dir / fname
        merged = load_caches([target, *(d / fname for d in args.resume_caches)])
        if merged:
            with target.open("w", encoding="utf-8", newline="\n") as h:
                for k, resp in merged.items():
                    h.write(json.dumps({"key": k, "response": resp}, ensure_ascii=False) + "\n")

    stats = {}
    for model_id, fname in (("qwen2.5-7b-bnb", "qwen25.jsonl"), ("phi-4-14b-bnb", "phi4.jsonl")):
        if model_id not in args.models:
            continue
        _, st = v14.run_bnb_teacher(model_id, shard, cache_dir / fname, batch_size=args.batch_size)
        stats[model_id] = st

    summary = {
        "protocol": PROTOCOL,
        "stage": "annotate-llm",
        "pool_sha256": pool_sha,
        "shard_idx": args.shard_idx,
        "num_shards": args.num_shards,
        "documents": len(shard),
        "teachers": stats,
    }
    (args.out / f"shard-{args.shard_idx}-stats.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    print(json.dumps(summary, indent=2), flush=True)
    return 0


def cmd_assemble(args) -> int:
    """Assemble validated ai_documents_v1 release from pool + LLM caches + ensemble + pipeline."""
    import annotation
    import kk_org_teacher as kkt

    cal = json.loads(args.calibration.read_text(encoding="utf-8"))
    if not cal.get("training_gate_passed") or not cal.get("chosen_rule"):
        raise SystemExit("calibration gate did not pass")
    if cal.get("guidelines_sha256") != hashlib.sha256(v14.KK_V14_GUIDELINES.encode("utf-8")).hexdigest():
        raise SystemExit("guidelines hash mismatch with calibration")
    rule = args.rule or cal["chosen_rule"]

    pool_bytes = args.pool.read_bytes()
    pool_sha = hashlib.sha256(pool_bytes).hexdigest()
    if args.expect_sha256 and pool_sha != args.expect_sha256:
        raise SystemExit(f"pool sha256 mismatch: {pool_sha} != {args.expect_sha256}")
    docs = [json.loads(line) for line in pool_bytes.decode("utf-8").splitlines() if line.strip()]

    q25_c = load_caches(args.qwen25_caches)
    p4_c = load_caches(args.phi4_caches)
    ens_all = json.loads(args.ens_cache.read_text(encoding="utf-8"))
    if args.pipe_cache and args.pipe_cache.is_file():
        pipe_all = json.loads(args.pipe_cache.read_text(encoding="utf-8"))
    else:
        pipe_all = kkt.pipeline_pass(docs)
        if args.pipe_cache:
            args.pipe_cache.parent.mkdir(parents=True, exist_ok=True)
            args.pipe_cache.write_text(json.dumps(pipe_all, ensure_ascii=False), encoding="utf-8")

    # Filter to documents that have complete LLM coverage for required teachers
    need_p4 = "4fam" in rule
    complete_indices = []
    q25_decoded, p4_decoded = [], []
    for idx, doc in enumerate(docs):
        chunks = list(ai.chunks(doc, limit=1600, lines=16))
        q_sp, p_sp = set(), set()
        q_ok = p_ok = True
        for cidx in chunks:
            ct = ai.numbered(doc, cidx)
            kq = hashlib.sha256(f"{CACHE_KEY_PROTOCOL}:qwen2.5-7b-bnb:{ct}".encode("utf-8")).hexdigest()[:24]
            kp = hashlib.sha256(f"{CACHE_KEY_PROTOCOL}:phi-4-14b-bnb:{ct}".encode("utf-8")).hexdigest()[:24]
            if kq not in q25_c:
                q_ok = False
            else:
                s, _ = v14._locate_chunk_entities(doc, cidx, q25_c[kq])
                q_sp.update(s)
            if need_p4:
                if kp not in p4_c:
                    p_ok = False
                else:
                    s, _ = v14._locate_chunk_entities(doc, cidx, p4_c[kp])
                    p_sp.update(s)
        if q_ok and (not need_p4 or p_ok):
            complete_indices.append(idx)
            q25_decoded.append(set(ai.flat(q_sp)))
            p4_decoded.append(set(ai.flat(p_sp)))

    if not complete_indices:
        raise SystemExit("no documents with complete required LLM coverage")

    release_lines = []
    counts = Counter()
    by_domain = Counter()
    by_source = Counter()
    org_by_domain = Counter()
    neg_by_domain = Counter()
    tot_agree = Counter()
    groups = set()

    for pos, idx in enumerate(complete_indices):
        doc = docs[idx]
        e_rec = ens_all[idx]
        pi_rec = pipe_all[idx]
        accepted, uncertain, ag = combine_4fam(
            rule,
            doc["segments"],
            q25_decoded[pos],
            p4_decoded[pos],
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
    if len(validated) != len(complete_indices):
        raise SystemExit(f"validated count mismatch: {len(validated)} != {len(complete_indices)}")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(release_bytes)
    rel_sha = hashlib.sha256(release_bytes).hexdigest()

    receipt = {
        "protocol": PROTOCOL,
        "stage": "assemble",
        "rule": rule,
        "calibration_sha256": hashlib.sha256(args.calibration.read_bytes()).hexdigest(),
        "guidelines_sha256": hashlib.sha256(v14.KK_V14_GUIDELINES.encode("utf-8")).hexdigest(),
        "pool_sha256": pool_sha,
        "pool_documents_total": len(docs),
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


def run_local_4bit_teacher(
    model_id: str,
    documents: list[dict],
    cache_path: Path,
    *,
    chunk_chars: int = 1600,
    chunk_lines: int = 16,
    batch_size: int = 4,
    max_new_tokens: int = 320,
) -> tuple[list[set], dict]:
    """Run a registered FP16 LLM in 4-bit NF4 quantization on local 4 GB CUDA GPU with resumable caching."""
    import gc
    import torch
    from huggingface_hub import snapshot_download
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

    spec = v14._model_specs()[model_id]
    cached = load_caches([cache_path])

    tasks = []
    for d_idx, doc in enumerate(documents):
        for indices in ai.chunks(doc, limit=chunk_chars, lines=chunk_lines):
            ct = ai.numbered(doc, indices)
            ckey = hashlib.sha256(f"{CACHE_KEY_PROTOCOL}:{model_id}:{ct}".encode("utf-8")).hexdigest()[:24]
            msgs = [
                {"role": "system", "content": f"{v14.KK_V14_GUIDELINES}\n\n{v14.EXTRACT_FORMAT}"},
                {"role": "user", "content": f"Lines:\n{ct}"},
            ]
            tasks.append((d_idx, ckey, indices, msgs))

    missing = [t for t in tasks if t[1] not in cached]
    started = time.time()
    if missing:
        print(f"[{model_id}] loading 4-bit NF4 rev={spec['revision'][:12]} for {len(missing)}/{len(tasks)} chunks...", flush=True)
        local_dir = snapshot_download(spec["repo"], revision=spec["revision"])
        tokenizer = AutoTokenizer.from_pretrained(local_dir, trust_remote_code=False)
        tokenizer.padding_side = "left"
        if tokenizer.pad_token_id is None:
            tokenizer.pad_token_id = tokenizer.eos_token_id
        chat_kwargs = dict(spec.get("runtime", {}).get("chat_kwargs", {}))
        prompts = [
            tokenizer.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, **chat_kwargs)
            for _, _, _, msgs in missing
        ]
        order = sorted(range(len(missing)), key=lambda i: len(prompts[i]))
        bnb_cfg = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=torch.float16,
        )
        model = AutoModelForCausalLM.from_pretrained(
            local_dir,
            quantization_config=bnb_cfg,
            device_map={"": 0},
            trust_remote_code=False,
        )
        model.eval()
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        stop_ids = [tokenizer.eos_token_id] if tokenizer.eos_token_id is not None else []
        for tok in ("<|im_end|>", "<|end|>", "<|eot_id|>"):
            tid = tokenizer.convert_tokens_to_ids(tok)
            if isinstance(tid, int) and tid >= 0 and tid not in stop_ids:
                stop_ids.append(tid)
        done = 0
        with cache_path.open("a", encoding="utf-8", newline="\n") as handle, torch.inference_mode():
            for begin in range(0, len(order), batch_size):
                idxs = order[begin:begin + batch_size]
                batch_prompts = [prompts[i] for i in idxs]
                enc = tokenizer(batch_prompts, return_tensors="pt", padding=True, truncation=True, max_length=2560)
                enc = {k: v.to(model.device) for k, v in enc.items()}
                in_len = enc["input_ids"].shape[1]
                gen = model.generate(
                    **enc,
                    max_new_tokens=max_new_tokens,
                    do_sample=False,
                    eos_token_id=stop_ids or tokenizer.eos_token_id,
                    pad_token_id=tokenizer.pad_token_id,
                )
                decoded = tokenizer.batch_decode(gen[:, in_len:], skip_special_tokens=True)
                for idx, resp in zip(idxs, decoded, strict=True):
                    ckey = missing[idx][1]
                    cached[ckey] = resp
                    handle.write(json.dumps({"key": ckey, "response": resp}, ensure_ascii=False) + "\n")
                handle.flush()
                done += len(idxs)
                if done % (batch_size * 5) == 0 or done == len(order):
                    print(f"[{model_id}] {done}/{len(order)} chunks ({round(time.time() - started, 1)}s)", flush=True)
        del model, tokenizer
        gc.collect()
        torch.cuda.empty_cache()

    per_doc: list[set] = [set() for _ in documents]
    ok_chunks = fail_chunks = 0
    for d_idx, ckey, indices, _ in tasks:
        spans, ok = v14._locate_chunk_entities(documents[d_idx], indices, cached.get(ckey, ""))
        if ok:
            ok_chunks += 1
        else:
            fail_chunks += 1
        per_doc[d_idx].update(spans)
    per_doc = [set(ai.flat(s)) for s in per_doc]
    stats = {
        "model": model_id,
        "revision": spec["revision"],
        "chunks": len(tasks),
        "ok_chunks": ok_chunks,
        "fail_chunks": fail_chunks,
        "seconds": round(time.time() - started, 1),
    }
    print(f"[{model_id}] done: {stats}", flush=True)
    return per_doc, stats


def cmd_local_llm(args) -> int:
    """Run local 4-bit LLM teacher on a pool (or R2 dev calibration set) with resumable caching."""
    if args.r2_dev:
        docs, _, _ = v14._load_r2_dev(args.data_cache, args.private_releases)
    else:
        pool_bytes = args.pool.read_bytes()
        docs = [json.loads(line) for line in pool_bytes.decode("utf-8").splitlines() if line.strip()]
    _, stats = run_local_4bit_teacher(
        args.model,
        docs,
        args.cache,
        batch_size=args.batch_size,
        max_new_tokens=args.max_new_tokens,
    )
    print(json.dumps(stats, indent=2), flush=True)
    return 0


def cmd_calibrate_gliner(args) -> int:
    """Calibrate 3-family GLiNER-multi-v2.1 + KazNERD-ensemble + detection.v34 consensus on R2 dev."""
    import kk_org_teacher as kkt

    r2_docs, r2_gold, r2_meta = v14._load_r2_dev(args.data_cache, args.private_releases)
    gl_r2 = json.loads(args.r2_gliner.read_text(encoding="utf-8"))
    ens_r2 = json.loads(args.r2_ens.read_text(encoding="utf-8"))
    pipe_r2 = kkt.pipeline_pass(r2_docs)

    gl_rules = ("v14_3fam_pipe_pref", "v15_3fam_refined")
    results, agreement = {}, {}
    for rule in gl_rules:
        acc, unc = {}, {}
        tot_ag = Counter()
        for doc, g, e_rec, pi in zip(r2_docs, gl_r2, ens_r2, pipe_r2, strict=True):
            a, u, ag = combine_4fam(
                rule,
                doc["segments"],
                {tuple(m) for m in g},
                set(),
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
        r for r in gl_rules
        if results[r]["ORGANIZATION"]["false_negative_supervision_rate"] is not None
        and results[r]["ORGANIZATION"]["false_negative_supervision_rate"] <= GATE["false_negative_supervision"]
        and (results[r]["ORGANIZATION"]["overlap"]["precision"] or 0) >= GATE["overlap_precision"]
    ]
    chosen = max(eligible, key=lambda r: (results[r]["ORGANIZATION"]["exact"]["f1"] or 0, r), default=None)

    receipt = {
        "protocol": "kk-org-v15-gliner-3fam-refined-v1",
        "stage": "calibrate-gliner",
        "gate": GATE,
        "selection": "highest exact ORGANIZATION F1 on R2 dev among rules passing overlap_precision>=0.90 and fn_sup<=0.10",
        "shared_ancestry_disclosure": (
            "gliner-multi-v2.1 (urchade/gliner_multi-v2.1, Apache-2.0, DeBERTa-v3 zero-shot span extractor) "
            "has zero KazNERD training or shared architecture with e5-small or the KazNERD encoders. "
            "detection.v34 (V6f) and the 3-encoder KazNERD ensemble share kaznerd-train ancestry; "
            "cross-family agreement (org_llm_plus_encoder) vs encoder-only agreement (org_encoder_only_correlated) "
            "is explicitly disclosed."
        ),
        "references": {"r2_dev": r2_meta},
        "teachers": {
            "zero_shot": "gliner-multi-v2.1",
            "ensemble": list(v14.ENSEMBLE_TEACHERS),
            "pipeline": "detection.v34",
        },
        "r2_dev_rules": results,
        "teacher_agreement_breakdown": agreement,
        "chosen_rule": chosen,
        "training_gate_passed": chosen is not None,
        "python": platform.python_version(),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"chosen_rule": chosen, "training_gate_passed": chosen is not None,
                      "agreement": agreement.get(chosen, {})}, indent=2), flush=True)
    return 0


def cmd_assemble_gliner(args) -> int:
    """Assemble validated ai_documents_v1 release from pool + GLiNER + KazNERD-ensemble + detection.v34."""
    import annotation

    cal = json.loads(args.calibration.read_text(encoding="utf-8"))
    if not cal.get("training_gate_passed") or not cal.get("chosen_rule"):
        raise SystemExit("calibration gate did not pass")
    rule = args.rule or cal["chosen_rule"]

    pool_bytes = args.pool.read_bytes()
    pool_sha = hashlib.sha256(pool_bytes).hexdigest()
    if args.expect_sha256 and pool_sha != args.expect_sha256:
        raise SystemExit(f"pool sha256 mismatch: {pool_sha} != {args.expect_sha256}")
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
        accepted, uncertain, ag = combine_4fam(
            rule,
            doc["segments"],
            {tuple(m) for m in g_rec},
            set(),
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
        "stage": "assemble-gliner",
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

    p_cal = sub.add_parser("calibrate")
    p_cal.add_argument("--data-cache", type=Path, required=True)
    p_cal.add_argument("--private-releases", type=Path, required=True)
    p_cal.add_argument("--qwen25-caches", type=Path, nargs="+", required=True)
    p_cal.add_argument("--phi4-caches", type=Path, nargs="+", required=True)
    p_cal.add_argument("--r2-ens", type=Path, required=True)
    p_cal.add_argument("--out", type=Path, required=True)

    p_llm = sub.add_parser("annotate-llm")
    p_llm.add_argument("--pool", type=Path, required=True)
    p_llm.add_argument("--expect-sha256", type=str, default=None)
    p_llm.add_argument("--models", nargs="+", default=["qwen2.5-7b-bnb", "phi-4-14b-bnb"])
    p_llm.add_argument("--resume-caches", type=Path, nargs="*", default=[])
    p_llm.add_argument("--shard-idx", type=int, default=0)
    p_llm.add_argument("--num-shards", type=int, default=1)
    p_llm.add_argument("--batch-size", type=int, default=4)
    p_llm.add_argument("--out", type=Path, required=True)

    p_asm = sub.add_parser("assemble")
    p_asm.add_argument("--pool", type=Path, required=True)
    p_asm.add_argument("--expect-sha256", type=str, default=None)
    p_asm.add_argument("--calibration", type=Path, required=True)
    p_asm.add_argument("--rule", type=str, default=None)
    p_asm.add_argument("--qwen25-caches", type=Path, nargs="+", required=True)
    p_asm.add_argument("--phi4-caches", type=Path, nargs="*", default=[])
    p_asm.add_argument("--ens-cache", type=Path, required=True)
    p_asm.add_argument("--pipe-cache", type=Path, default=None)
    p_asm.add_argument("--out", type=Path, required=True)
    p_asm.add_argument("--receipt", type=Path, required=True)

    p_loc = sub.add_parser("local-llm")
    p_loc.add_argument("--model", type=str, required=True)
    p_loc.add_argument("--pool", type=Path, default=None)
    p_loc.add_argument("--r2-dev", action="store_true")
    p_loc.add_argument("--data-cache", type=Path, default=Path(r"C:\Users\nurs\AppData\Local\PrivacyGuard\cache"))
    p_loc.add_argument("--private-releases", type=Path, default=Path(r"G:\Мой диск\PrivacyGuard"))
    p_loc.add_argument("--cache", type=Path, required=True)
    p_loc.add_argument("--batch-size", type=int, default=4)
    p_loc.add_argument("--max-new-tokens", type=int, default=320)

    p_gcal = sub.add_parser("calibrate-gliner")
    p_gcal.add_argument("--data-cache", type=Path, default=Path(r"C:\Users\nurs\AppData\Local\PrivacyGuard\cache"))
    p_gcal.add_argument("--private-releases", type=Path, default=Path(r"G:\Мой диск\PrivacyGuard"))
    p_gcal.add_argument("--r2-gliner", type=Path, required=True)
    p_gcal.add_argument("--r2-ens", type=Path, required=True)
    p_gcal.add_argument("--out", type=Path, required=True)

    p_gasm = sub.add_parser("assemble-gliner")
    p_gasm.add_argument("--pool", type=Path, required=True)
    p_gasm.add_argument("--expect-sha256", type=str, default=None)
    p_gasm.add_argument("--calibration", type=Path, required=True)
    p_gasm.add_argument("--rule", type=str, default=None)
    p_gasm.add_argument("--gliner-cache", type=Path, required=True)
    p_gasm.add_argument("--ens-cache", type=Path, required=True)
    p_gasm.add_argument("--pipe-cache", type=Path, required=True)
    p_gasm.add_argument("--out", type=Path, required=True)
    p_gasm.add_argument("--receipt", type=Path, required=True)

    args = parser.parse_args()
    if args.cmd == "calibrate":
        return cmd_calibrate(args)
    if args.cmd == "calibrate-gliner":
        return cmd_calibrate_gliner(args)
    if args.cmd == "assemble-gliner":
        return cmd_assemble_gliner(args)
    if args.cmd == "annotate-llm":
        return cmd_annotate_llm(args)
    if args.cmd == "local-llm":
        return cmd_local_llm(args)
    return cmd_assemble(args)


if __name__ == "__main__":
    raise SystemExit(main())
