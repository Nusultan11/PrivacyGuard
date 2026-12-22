"""V14 calibrated LLM + multi-teacher Kazakh ORGANIZATION/PERSON annotation (QR-15).

Breaks the KazNERD-encoder teacher circularity of `kk-org-consensus-v1` by combining
registered deployable open-weight multilingual LLMs (`qwen3-14b-awq`, `qwen2.5-14b-instruct-awq`,
Apache-2.0, pinned revisions in `evaluation/models.json`) prompted with the exact PrivacyGuard
Kazakh document schema (`docs/developer/annotation-guide.ru.md` §Казахские документы), together
with the registered KazNERD encoder ensemble (`xlm-roberta-large-kaznerd`,
`kk-bert-small-morph-bpe-kaznerd`, `kk-bert-small-unigram-kaznerd`).

Runs in-process `vllm.LLM` (avoiding the OpenAI HTTP server path) for high-throughput batched
extraction on Kaggle 2x T4 GPUs. Disagreements between teachers become `uncertain` regions
(masked `-100` during training, never negative examples, QR-02).

Stages:
  1. `calibrate`: extract on `kk-fresh-dev-r2-20261217` (R2 dev) + 500-line `kaznerd-valid` (E1 dev),
     score every teacher and consensus rule, select the winning rule by pre-declared gate.
  2. `annotate`: given a passing calibration receipt and a pinned `pool.jsonl`, run the required
     teachers, combine with the frozen rule, validate every offset/surface/hash via
     `annotation.release_rows(..., annotation.AI_FORMAT)`, and emit the private `ai_documents_v1`
     release plus an aggregate-only receipt.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
import platform
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

import ai_annotation as ai  # noqa: E402

PROTOCOL = "kk-org-v14-llm-consensus-v1"
LLM_TEACHERS = ("qwen2.5-7b-bnb", "phi-4-14b-bnb")
ENSEMBLE_TEACHERS = (
    "xlm-roberta-large-kaznerd",
    "kk-bert-small-morph-bpe-kaznerd",
    "kk-bert-small-unigram-kaznerd",
)
RULES = ("qwen25", "phi4", "llm_agree", "llm_union", "majority_2of3", "llm_or_confirmed")
GATE = {"overlap_precision": 0.90, "false_negative_supervision": 0.10}

# Schema-aligned Kazakh guidelines matching docs/developer/annotation-guide.ru.md
KK_V14_GUIDELINES = """You annotate named entities in original Kazakh documents (laws, official acts, contracts, \
banking/financial regulations, court resolutions, news, and encyclopedia articles). Label exactly two categories: PERSON and ORGANIZATION.

PERSON: a proper name of a specific human being, verbatim as written, with any attached Kazakh case or possessive suffixes \
("А. Б. Сәрсенов", "Нұрлан Омаровтың", "Ә. Қ. Баймұқанов"). Exclude job titles, offices, ranks, and roles \
("Президент", "Премьер-министр", "министр", "әкім", "депутат", "төраға", "директор", "орынбасары"). \
Exclude a person's name when it is inside an organization, street, award, or law name.

ORGANIZATION: a proper name of a specific, named organization or institutional body:
- Companies, enterprises, banks, funds, and media with or without legal form. INCLUDE the legal form \
  (ЖШС, АҚ, КММ, МКҚК, РМК, ҰК, ҚҚ, ҚБ, ТОО, АО) AND quotation marks when adjacent, plus attached Kazakh suffixes: \
  "«Береке Агро» ЖШС-нің", "«ҚазМұнайГаз» ҰК АҚ", "«Халық банкі» АҚ".
- State bodies, ministries, agencies, committees, departments, administrations, courts, parliaments, governments, \
  akimats, akim apparatuses, named maslikhats, central banks, and audit chambers with their FULL compound proper name: \
  "Қазақстан Республикасының Үкіметі", "Қазақстан Республикасы Қаржы министрлігінің Мемлекеттік кірістер комитеті", \
  "Қазалы аудандық мәслихатының", "Алматы қаласының әкімдігінде", "Қазақстан Республикасының Ұлттық Банкі", \
  "Қазақстан Республикасының Жоғарғы Соты".
- Organization inside a job title: annotate the organization part ONLY, NOT the person's office/title: \
  in "Қонаев қаласы әкімінің орынбасары", label "Қонаев қаласы әкімінің" as ORGANIZATION ("орынбасары" stays outside). \
  "әкімдігі" and "әкімі аппараты" are ORGANIZATION; bare "әкімі" without organization context is a job title (NOT ORGANIZATION).
- Capitalized national state bodies stand alone as ORGANIZATION: "Үкімет", "Парламент", "Мәжіліс", "Сенат", "Құрылтай".
- Universities, schools, hospitals, research institutes, political parties, unions, sports clubs, and international organizations.
- Abbreviations and short names: "БҰҰ", "ЕҚЫҰ", "ҰҚК", "ҚМГ", "ҚТЖ", "ЕҚДБ". An abbreviation in brackets after a full name \
  is a separate ORGANIZATION mention (exclude outer brackets).

STRICTLY EXCLUDE (contextual hard negatives — NEVER label as ORGANIZATION):
- Generic or unspecific heads without a proper name: "аудандық мәслихат", "мәслихат", "Министрлік", "Серіктестік", \
  "Агенттік", "Комитет", "Басқарма", "Департамент", "Қоғам", "Ұйым", "Кәсіпорын", "Банк", "Сот", "бұдан әрі – Қоғам", \
  "мемлекеттік органдар", "жергілікті атқарушы органдар", "тапсырыс беруші", "өнім беруші".
- Countries, regions, oblasts, districts, and cities denoting territory or state: "Қазақстан", "Қазақстан Республикасы", \
  "Алматы облысы", "Астана қаласы", "Ресей", "АҚШ".
- Job titles and offices without a named body ("Президент", "Премьер-министр", "Бас прокурор", "әкім").
- Laws, codes, decrees, agreements, programs, projects, events, forums, awards, brands, and products.

Spans:
- Copy exact verbatim substrings from each line, keeping all attached Kazakh suffixes.
- Annotate the longest complete flat name once (no nested or overlapping spans).
- Exclude sentence punctuation and outer parentheses. Label every occurrence.

Illustrative synthetic examples:
- "[0] «Береке Агро» ЖШС-нің директоры Нұрлан Омаров Қазақстан Республикасы Қаржы министрлігінің Мемлекеттік кірістер комитетіне (МКК) өтініш жолдады."
  -> {"entities": [{"line": 0, "text": "«Береке Агро» ЖШС-нің", "type": "ORGANIZATION"}, {"line": 0, "text": "Нұрлан Омаров", "type": "PERSON"}, {"line": 0, "text": "Қазақстан Республикасы Қаржы министрлігінің Мемлекеттік кірістер комитетіне", "type": "ORGANIZATION"}, {"line": 0, "text": "МКК", "type": "ORGANIZATION"}]}
- "[0] Қонаев қаласы әкімінің орынбасары Қазалы аудандық мәслихатының шешімін қарады."
  -> {"entities": [{"line": 0, "text": "Қонаев қаласы әкімінің", "type": "ORGANIZATION"}, {"line": 0, "text": "Қазалы аудандық мәслихатының", "type": "ORGANIZATION"}]}
- "[0] Министрлік пен аудандық мәслихат Алматы облысы аумағында жаңа бағдарламаны бекітті."
  -> {"entities": []}"""

EXTRACT_FORMAT = (
    'Return JSON only: {"entities": [{"line": <line number>, "text": "<exact verbatim span>", '
    '"type": "PERSON" | "ORGANIZATION"}]}. Return {"entities": []} when there are none.'
)


def _overlaps(a, b) -> bool:
    return a[0] == b[0] and a[1] < b[2] and b[1] < a[2]


def _index(spans):
    by_seg = defaultdict(list)
    for sp in spans:
        by_seg[sp[0]].append(sp)
    return by_seg


def _hit(span, idx) -> bool:
    return any(_overlaps(span, other) for other in idx.get(span[0], ()))


def _model_specs() -> dict[str, dict]:
    data = json.loads((ROOT / "evaluation" / "models.json").read_text(encoding="utf-8"))
    return {m["id"]: m for m in data["annotation_models"]}


def _locate_chunk_entities(doc: dict, indices: list[int], raw_text: str) -> tuple[set, bool]:
    """Parse LLM JSON response and locate exact word-bounded spans in the chunk segments."""
    parsed = ai.response_json(raw_text, "entities")
    if parsed is None:
        return set(), False
    items = ai.entities(parsed, with_line=True, occurrence=False)
    if items is None:
        # Lenient fallback: keep valid entries if list exists
        if not isinstance(parsed, dict) or not isinstance(parsed.get("entities"), list):
            return set(), False
        items = []
        for entry in parsed["entities"]:
            if (isinstance(entry, dict) and entry.get("type") in ai.CATEGORIES
                    and isinstance(entry.get("text"), str) and entry["text"].strip()
                    and type(entry.get("line")) is int):
                items.append((entry["line"], entry["text"], entry["type"]))
    valid_lines = set(indices)
    found = set()
    segs = doc["segments"]
    for line_no, surface, etype in items:
        if line_no not in valid_lines:
            continue
        line = segs[line_no]
        for s, e in ai.occurrences(line, surface):
            s, e = ai.trim(line, s, e)
            if s < e:
                found.add((line_no, s, e, etype))
    return set(ai.flat(found)), True


def run_bnb_teacher(model_id: str, documents: list[dict], cache_path: Path,
                    *, chunk_chars: int = 1600, chunk_lines: int = 16,
                    batch_size: int = 8) -> tuple[list[set], dict]:
    """Run one registered 4-bit bitsandbytes LLM via transformers with batched generation."""
    import torch
    from huggingface_hub import snapshot_download
    from transformers import AutoModelForCausalLM, AutoTokenizer

    specs = _model_specs()
    spec = specs[model_id]
    cached: dict[str, str] = {}
    if cache_path.is_file():
        for line in cache_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                cached[rec["key"]] = rec["response"]

    tasks = []  # (doc_idx, chunk_key, indices, messages)
    for d_idx, doc in enumerate(documents):
        for indices in ai.chunks(doc, limit=chunk_chars, lines=chunk_lines):
            chunk_text = ai.numbered(doc, indices)
            ckey = hashlib.sha256(f"{PROTOCOL}:{model_id}:{chunk_text}".encode("utf-8")).hexdigest()[:24]
            msgs = [
                {"role": "system", "content": f"{KK_V14_GUIDELINES}\n\n{EXTRACT_FORMAT}"},
                {"role": "user", "content": f"Lines:\n{chunk_text}"},
            ]
            tasks.append((d_idx, ckey, indices, msgs))

    missing = [t for t in tasks if t[1] not in cached]
    started = time.time()
    if missing:
        print(f"[{model_id}] loading snapshot rev={spec['revision'][:12]} for {len(missing)}/{len(tasks)} chunks...", flush=True)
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
        # Sort by prompt length to minimize padding waste
        order = sorted(range(len(missing)), key=lambda i: len(prompts[i]))
        model = AutoModelForCausalLM.from_pretrained(
            local_dir,
            device_map="auto",
            torch_dtype=torch.float16,
            trust_remote_code=False,
        )
        model.eval()
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        done_count = 0
        stop_ids = [tokenizer.eos_token_id] if tokenizer.eos_token_id is not None else []
        for tok in ("<|im_end|>", "<|end|>", "<|eot_id|>"):
            tid = tokenizer.convert_tokens_to_ids(tok)
            if isinstance(tid, int) and tid >= 0 and tid not in stop_ids:
                stop_ids.append(tid)
        with cache_path.open("a", encoding="utf-8", newline="\n") as handle, torch.inference_mode():
            for begin in range(0, len(order), batch_size):
                idxs = order[begin:begin + batch_size]
                batch_prompts = [prompts[i] for i in idxs]
                enc = tokenizer(batch_prompts, return_tensors="pt", padding=True, truncation=True, max_length=3072)
                enc = {k: v.to(model.device) for k, v in enc.items()}
                in_len = enc["input_ids"].shape[1]
                gen = model.generate(
                    **enc,
                    max_new_tokens=384,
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
                done_count += len(idxs)
                if done_count % (batch_size * 5) == 0 or done_count == len(order):
                    print(f"[{model_id}] {done_count}/{len(order)} chunks ({round(time.time() - started, 1)}s)", flush=True)
        del model, tokenizer
        gc.collect()
        torch.cuda.empty_cache()

    per_doc: list[set] = [set() for _ in documents]
    ok_chunks = fail_chunks = 0
    for d_idx, ckey, indices, _ in tasks:
        spans, ok = _locate_chunk_entities(documents[d_idx], indices, cached.get(ckey, ""))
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


def run_kaznerd_ensemble(documents: list[dict], batch_size: int = 16) -> list[dict]:
    """Run the 3 registered KazNERD encoder teachers (2-of-3 vote + uncertain regions)."""
    import kk_org_teacher as kkt
    return kkt.ensemble_pass(documents, batch_size=batch_size)


def combine_doc(rule: str, q25: set, phi4: set, ens: dict) -> tuple[set, set]:
    """Combine teacher proposals under `rule` into (accepted_mentions, uncertain_regions).
    Any candidate proposed by a teacher that is not accepted becomes an uncertain region (-100),
    never a negative training example (QR-02)."""
    e_men = {tuple(m) for m in ens["mentions"]}
    e_unc = {tuple(u) for u in ens["uncertain"]}

    def _split(spans):
        return ({m for m in spans if m[3] == "ORGANIZATION"},
                {m for m in spans if m[3] == "PERSON"})

    q25_org, q25_per = _split(q25)
    p4_org, p4_per = _split(phi4)
    e_org, e_per = _split(e_men)

    q25_oi, p4_oi, e_oi = _index(q25_org), _index(p4_org), _index(e_org)
    e_any_oi = _index(e_org | {(*u, "?") for u in e_unc})

    q25_pi, p4_pi, e_pi = _index(q25_per), _index(p4_per), _index(e_per)
    if rule == "qwen25":
        org, per = q25_org, q25_per
        unc = set()
    elif rule == "phi4":
        org, per = p4_org, p4_per
        unc = set()
    elif rule == "llm_agree":
        # Both LLMs overlap -> prefer Phi-4-14B boundary; single-LLM or ensemble-only -> uncertain
        org = {m for m in p4_org if _hit(m, q25_oi)}
        per = {m for m in p4_per if _hit(m, q25_pi)}
        unc = ({m[:3] for m in q25_org | p4_org | e_org} | e_unc
               | {m[:3] for m in q25_per | p4_per | e_per})
    elif rule == "llm_union":
        # Phi-4 + non-overlapping Qwen2.5; ensemble-only -> uncertain
        org = p4_org | {m for m in q25_org if not _hit(m, p4_oi)}
        per = p4_per | {m for m in q25_per if not _hit(m, p4_pi)}
        unc = {m[:3] for m in e_org | e_per} | e_unc
    elif rule == "majority_2of3":
        # 2-of-3 across {Qwen2.5-7B, Phi-4-14B, KazNERD-ensemble}; LLM boundary preferred over KazNERD
        org = ({m for m in p4_org if _hit(m, q25_oi) or _hit(m, e_oi)}
               | {m for m in q25_org if not _hit(m, p4_oi) and _hit(m, e_oi)})
        per = ({m for m in p4_per if _hit(m, q25_pi) or _hit(m, e_pi)}
               | {m for m in q25_per if not _hit(m, p4_pi) and _hit(m, e_pi)})
        unc = ({m[:3] for m in q25_org | p4_org | e_org} | e_unc
               | {m[:3] for m in q25_per | p4_per | e_per})
    elif rule == "llm_or_confirmed":
        # Both LLMs agree, OR either LLM supported by KazNERD ensemble (including ensemble unc)
        org = ({m for m in p4_org if _hit(m, q25_oi) or _hit(m, e_any_oi)}
               | {m for m in q25_org if not _hit(m, p4_oi) and _hit(m, e_any_oi)})
        per = ({m for m in p4_per if _hit(m, q25_pi) or _hit(m, e_pi)}
               | {m for m in q25_per if not _hit(m, p4_pi) and _hit(m, e_pi)})
        unc = ({m[:3] for m in q25_org | p4_org | e_org} | e_unc
               | {m[:3] for m in q25_per | p4_per | e_per})
    else:
        raise ValueError(rule)

    accepted = set(ai.flat(org | per))
    acc_idx = _index(accepted)
    regions = sorted(u for u in unc if not _hit((*u, "?"), acc_idx))
    merged = []
    for i, s, e in regions:
        if merged and merged[-1][0] == i and s <= merged[-1][2]:
            merged[-1] = (i, merged[-1][1], max(merged[-1][2], e))
        else:
            merged.append((i, s, e))
    return accepted, set(merged)


def supervision_quality(gold_by_doc: dict[str, set], acc_by_doc: dict[str, set], unc_by_doc: dict[str, set]) -> dict:
    import kk_org_teacher as kkt
    return kkt.supervision_quality(gold_by_doc, acc_by_doc, unc_by_doc)


def select_rule(results: dict) -> str | None:
    eligible = []
    for rule in RULES:
        score = results[rule]["ORGANIZATION"]
        rate = score["false_negative_supervision_rate"]
        if (rate is not None and rate <= GATE["false_negative_supervision"]
                and (score["overlap"]["precision"] or 0) >= GATE["overlap_precision"]):
            eligible.append(rule)
    return max(eligible, key=lambda r: (results[r]["ORGANIZATION"]["exact"]["f1"] or 0, r), default=None)


def _load_r2_dev(data_cache: Path, private_root: Path | None) -> tuple[list[dict], dict[str, set], dict]:
    import annotation
    import real_data

    registry = real_data.load_registry()
    item = next(d for d in registry["datasets"] if d["id"] == "kk-fresh-dev-r2-20261217")
    if private_root is not None:
        os.environ["PRIVACYGUARD_PRIVATE_RELEASES"] = str(private_root)
    data = real_data.fetch(item, data_cache)
    docs, gold = [], {}
    for row in annotation.release_rows(data, item["format"]):
        docs.append({
            "document_id": row.document_id,
            "source_group": row.source_group,
            "source_record": row.source_record,
            "source_sha256": row.source_sha256,
            "domain": row.domain,
            "language": row.language,
            "segments": [s.text for s in row.segments],
        })
        gold[row.document_id] = {tuple(m[:4]) for m in row.mentions}
    return docs, gold, {"id": item["id"], "sha256": item["sha256"], "documents": len(docs)}


def _load_kaznerd_sample(data_cache: Path, limit: int = 500) -> tuple[list[dict], dict[str, set], dict]:
    import real_data

    registry = real_data.load_registry()
    item = next(d for d in registry["datasets"] if d["id"] == "kaznerd-valid")
    data = real_data.fetch(item, data_cache)
    samples = list(real_data.iter_samples(item, data, None))
    # Deterministic stratified sample: include org-bearing and non-org lines ranked by SHA-256
    with_org = [s for s in samples if any(lbl == "ORGANIZATION" for _, _, lbl in (s[1] or ()))]
    without_org = [s for s in samples if not any(lbl == "ORGANIZATION" for _, _, lbl in (s[1] or ()))]
    with_org.sort(key=lambda s: hashlib.sha256(f"{PROTOCOL}:{s[0]}".encode()).hexdigest())
    without_org.sort(key=lambda s: hashlib.sha256(f"{PROTOCOL}:{s[0]}".encode()).hexdigest())
    chosen = with_org[:limit // 2] + without_org[:limit - limit // 2]
    single_docs, _ = ai.gold_documents("kaznerd-valid", chosen, {"PERSON": "PERSON", "ORGANIZATION": "ORGANIZATION"})
    # Pack 15 single-line KazNERD samples per multi-line document so LLM inference runs ~15x faster
    docs, gold = [], {}
    pack = 15
    for b in range(0, len(single_docs), pack):
        grp = single_docs[b:b + pack]
        doc_id = f"kaznerd-valid-pack-{b // pack:03d}"
        segs, gspans = [], set()
        for idx, sd in enumerate(grp):
            segs.append(sd["segments"][0])
            for _, s, e, cat in sd["gold"]:
                gspans.add((idx, s, e, cat))
        docs.append({"document_id": doc_id, "source_group": doc_id, "domain": "kaznerd-valid", "segments": segs})
        gold[doc_id] = gspans
    return docs, gold, {"id": item["id"], "sha256": item["sha256"], "lines": len(single_docs), "packed_docs": len(docs)}


def cmd_calibrate(args) -> int:
    args.out.mkdir(parents=True, exist_ok=True)
    cache_dir = args.out / "private-cache"
    data_cache = args.data_cache
    data_cache.mkdir(parents=True, exist_ok=True)

    r2_docs, r2_gold, r2_meta = _load_r2_dev(data_cache, args.private_releases)
    e1_docs, e1_gold, e1_meta = _load_kaznerd_sample(data_cache, limit=args.e1_sample)
    all_docs = r2_docs + e1_docs
    n_r2 = len(r2_docs)

    q25_all, q25_stats = run_bnb_teacher("qwen2.5-7b-bnb", all_docs, cache_dir / "qwen25.jsonl", batch_size=args.batch_size)
    p4_all, p4_stats = run_bnb_teacher("phi-4-14b-bnb", all_docs, cache_dir / "phi4.jsonl", batch_size=args.batch_size)
    ens_all = run_kaznerd_ensemble(all_docs, batch_size=16)

    def _eval_split(docs, gold, a_s, b_s, ens_s):
        res = {}
        for rule in RULES:
            acc, unc = {}, {}
            for doc, aa, ab, ae in zip(docs, a_s, b_s, ens_s, strict=True):
                a, u = combine_doc(rule, aa, ab, ae)
                acc[doc["document_id"]], unc[doc["document_id"]] = a, u
            res[rule] = supervision_quality(gold, acc, unc)
        return res

    r2_results = _eval_split(r2_docs, r2_gold, q25_all[:n_r2], p4_all[:n_r2], ens_all[:n_r2])
    e1_results = _eval_split(e1_docs, e1_gold, q25_all[n_r2:], p4_all[n_r2:], ens_all[n_r2:])
    chosen = select_rule(r2_results)

    receipt = {
        "protocol": PROTOCOL,
        "stage": "calibrate",
        "guidelines_sha256": hashlib.sha256(KK_V14_GUIDELINES.encode("utf-8")).hexdigest(),
        "gate": GATE,
        "selection": "highest exact ORGANIZATION F1 on R2 dev among rules passing overlap_precision>=0.90 and fn_sup<=0.10",
        "references": {
            "r2_dev": r2_meta,
            "e1_kaznerd_sample": e1_meta,
        },
        "teachers": {
            "llms": [q25_stats, p4_stats],
            "ensemble": list(ENSEMBLE_TEACHERS),
        },
        "r2_dev_rules": r2_results,
        "e1_kaznerd_rules": e1_results,
        "chosen_rule": chosen,
        "training_gate_passed": chosen is not None,
        "python": platform.python_version(),
    }
    out_file = args.out / "calibration.json"
    out_file.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = {
        "chosen_rule": chosen,
        "training_gate_passed": chosen is not None,
        "r2_dev": {
            r: {
                "exact_f1": r2_results[r]["ORGANIZATION"]["exact"]["f1"],
                "overlap_p": r2_results[r]["ORGANIZATION"]["overlap"]["precision"],
                "overlap_r": r2_results[r]["ORGANIZATION"]["overlap"]["recall"],
                "fn_sup": r2_results[r]["ORGANIZATION"]["false_negative_supervision_rate"],
            }
            for r in RULES
        },
        "e1_kaznerd": {
            r: {
                "exact_f1": e1_results[r]["ORGANIZATION"]["exact"]["f1"],
                "overlap_p": e1_results[r]["ORGANIZATION"]["overlap"]["precision"],
                "overlap_r": e1_results[r]["ORGANIZATION"]["overlap"]["recall"],
                "fn_sup": e1_results[r]["ORGANIZATION"]["false_negative_supervision_rate"],
            }
            for r in RULES
        },
    }
    print(json.dumps(summary, indent=2), flush=True)
    return 0


def cmd_annotate(args) -> int:
    import annotation

    cal = json.loads(args.calibration.read_text(encoding="utf-8"))
    if not cal.get("training_gate_passed") or not cal.get("chosen_rule"):
        raise SystemExit("calibration gate did not pass")
    if cal.get("guidelines_sha256") != hashlib.sha256(KK_V14_GUIDELINES.encode("utf-8")).hexdigest():
        raise SystemExit("guidelines hash mismatch with calibration")
    rule = args.rule or cal["chosen_rule"]
    if rule not in RULES:
        raise SystemExit(f"unknown rule: {rule}")

    pool_bytes = args.pool.read_bytes()
    pool_sha = hashlib.sha256(pool_bytes).hexdigest()
    if args.expect_sha256 and pool_sha != args.expect_sha256:
        raise SystemExit(f"pool sha256 mismatch: {pool_sha} != {args.expect_sha256}")
    docs = [json.loads(line) for line in pool_bytes.decode("utf-8").splitlines() if line.strip()]
    if args.limit:
        docs = docs[:args.limit]

    args.out.mkdir(parents=True, exist_ok=True)
    cache_dir = args.out / "private-cache"
    priv_dir = args.out / "private"
    priv_dir.mkdir(parents=True, exist_ok=True)

    need_q25 = rule in ("qwen25", "llm_agree", "llm_union", "majority_2of3", "llm_or_confirmed")
    need_p4 = rule in ("phi4", "llm_agree", "llm_union", "majority_2of3", "llm_or_confirmed")
    need_ens = rule in ("llm_agree", "llm_union", "majority_2of3", "llm_or_confirmed")

    q25_all, q25_stats = (run_bnb_teacher("qwen2.5-7b-bnb", docs, cache_dir / "qwen25.jsonl", batch_size=args.batch_size)
                          if need_q25 else ([set() for _ in docs], None))
    p4_all, p4_stats = (run_bnb_teacher("phi-4-14b-bnb", docs, cache_dir / "phi4.jsonl", batch_size=args.batch_size)
                        if need_p4 else ([set() for _ in docs], None))
    ens_all = run_kaznerd_ensemble(docs, batch_size=16) if need_ens else [{"mentions": [], "uncertain": []} for _ in docs]

    # Assemble validated ai_documents_v1 release
    release_lines = []
    counts = Counter()
    by_domain = Counter()
    by_domain_org = Counter()
    for doc, a25, ap4, ae in zip(docs, q25_all, p4_all, ens_all, strict=True):
        accepted, uncertain = combine_doc(rule, a25, ap4, ae)
        segs = doc["segments"]
        mentions = []
        for i, s, e, cat in sorted(accepted):
            mentions.append([i, s, e, cat, None, segs[i][s:e]])
            counts[f"mentions:{cat}"] += 1
            if cat == "ORGANIZATION":
                by_domain_org[doc["domain"]] += 1
        unc_list = [list(u) for u in sorted(uncertain)]
        counts["uncertain_regions"] += len(unc_list)
        counts["segments"] += len(segs)
        by_domain[doc["domain"]] += 1
        row = {
            "format": annotation.AI_FORMAT,
            "protocol": PROTOCOL,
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
            "annotation": {
                "method": PROTOCOL,
                "rule": rule,
                "coverage": "complete",
                "ai_verified": True,
            },
        }
        release_lines.append(json.dumps(row, ensure_ascii=False))

    release_bytes = ("\n".join(release_lines) + "\n").encode("utf-8")
    # Strict schema, offset, and verbatim surface validation
    validated = list(annotation.release_rows(release_bytes, annotation.AI_FORMAT))
    if len(validated) != len(docs):
        raise SystemExit(f"validated count mismatch: {len(validated)} != {len(docs)}")

    rel_path = priv_dir / "kk-v14-train-ai.jsonl"
    rel_path.write_bytes(release_bytes)
    rel_sha = hashlib.sha256(release_bytes).hexdigest()

    receipt = {
        "protocol": PROTOCOL,
        "stage": "annotate",
        "rule": rule,
        "calibration_sha256": hashlib.sha256(args.calibration.read_bytes()).hexdigest(),
        "guidelines_sha256": hashlib.sha256(KK_V14_GUIDELINES.encode("utf-8")).hexdigest(),
        "pool_sha256": pool_sha,
        "release_sha256": rel_sha,
        "release_bytes": len(release_bytes),
        "documents": len(validated),
        "counts": dict(counts),
        "by_domain": dict(sorted(by_domain.items())),
        "org_mentions_by_domain": dict(sorted(by_domain_org.items())),
        "teachers": {
            "qwen25": q25_stats,
            "phi4": p4_stats,
            "ensemble": list(ENSEMBLE_TEACHERS) if need_ens else [],
        },
        "python": platform.python_version(),
    }
    (args.out / "annotation-receipt.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    print(json.dumps({
        "documents": len(validated),
        "release_sha256": rel_sha,
        "counts": dict(counts),
        "by_domain": dict(sorted(by_domain.items())),
        "org_mentions_by_domain": dict(sorted(by_domain_org.items())),
    }, indent=2), flush=True)
    return 0


def combine_3fam(rule: str, a25: set, ap4: set, ap: set) -> tuple[set, set]:
    """Combine {Qwen2.5-7B, Phi-4-14B, V6f-pipeline} under calibrated 3-family rule."""
    q_o = {m for m in a25 if m[3] == "ORGANIZATION"}
    p4_o = {m for m in ap4 if m[3] == "ORGANIZATION"}
    pi_o = {m for m in ap if m[3] == "ORGANIZATION"}
    q_p = {m for m in a25 if m[3] == "PERSON"}
    p4_p = {m for m in ap4 if m[3] == "PERSON"}
    pi_p = {m for m in ap if m[3] == "PERSON"}
    q_i, p4_i, pi_i = _index(q_o), _index(p4_o), _index(pi_o)
    qp_i, p4p_i, pip_i = _index(q_p), _index(p4_p), _index(pi_p)
    per = ({m for m in pi_p if _hit(m, p4p_i) or _hit(m, qp_i)}
           | {m for m in p4_p if not _hit(m, pip_i) and _hit(m, qp_i)})
    unc_p = {m[:3] for m in q_p | p4_p | pi_p}
    if rule == "2of3_phi4_pref":
        org = ({m for m in p4_o if _hit(m, q_i) or _hit(m, pi_i)}
               | {m for m in pi_o if not _hit(m, p4_i) and _hit(m, q_i)})
        unc_o = {m[:3] for m in q_o | p4_o | pi_o}
    elif rule == "2of3_pipe_pref":
        org = ({m for m in pi_o if _hit(m, p4_i) or _hit(m, q_i)}
               | {m for m in p4_o if not _hit(m, pi_i) and _hit(m, q_i)})
        unc_o = {m[:3] for m in q_o | p4_o | pi_o}
    else:
        raise ValueError(rule)
    accepted = set(ai.flat(org | per))
    acc_i = _index(accepted)
    regions = sorted(u for u in (unc_o | unc_p) if not _hit((*u, "?"), acc_i))
    merged = []
    for i, s, e in regions:
        if merged and merged[-1][0] == i and s <= merged[-1][2]:
            merged[-1] = (i, merged[-1][1], max(merged[-1][2], e))
        else:
            merged.append((i, s, e))
    return accepted, set(merged)


def cmd_annotate_llm(args) -> int:
    pool_bytes = args.pool.read_bytes()
    pool_sha = hashlib.sha256(pool_bytes).hexdigest()
    if args.expect_sha256 and pool_sha != args.expect_sha256:
        raise SystemExit(f"pool sha256 mismatch: {pool_sha} != {args.expect_sha256}")
    docs = [json.loads(line) for line in pool_bytes.decode("utf-8").splitlines() if line.strip()]
    shard = [d for i, d in enumerate(docs) if i % args.num_shards == args.shard_idx]
    args.out.mkdir(parents=True, exist_ok=True)
    cache_dir = args.out / "private-cache"
    _, q25_stats = run_bnb_teacher("qwen2.5-7b-bnb", shard, cache_dir / "qwen25.jsonl", batch_size=args.batch_size)
    _, p4_stats = run_bnb_teacher("phi-4-14b-bnb", shard, cache_dir / "phi4.jsonl", batch_size=args.batch_size)
    summary = {
        "protocol": PROTOCOL,
        "stage": "annotate-llm",
        "pool_sha256": pool_sha,
        "shard_idx": args.shard_idx,
        "num_shards": args.num_shards,
        "documents": len(shard),
        "teachers": {"qwen25": q25_stats, "phi4": p4_stats},
    }
    (args.out / f"shard-{args.shard_idx}-stats.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    print(json.dumps(summary, indent=2), flush=True)
    return 0


def cmd_assemble_v14(args) -> int:
    import annotation
    import kk_org_teacher as kkt

    cal = json.loads(args.calibration.read_text(encoding="utf-8"))
    if not cal.get("training_gate_passed") or not cal.get("chosen_rule"):
        raise SystemExit("calibration gate did not pass")
    if cal.get("guidelines_sha256") != hashlib.sha256(KK_V14_GUIDELINES.encode("utf-8")).hexdigest():
        raise SystemExit("guidelines hash mismatch with calibration")
    rule = cal["chosen_rule"]

    pool_bytes = args.pool.read_bytes()
    pool_sha = hashlib.sha256(pool_bytes).hexdigest()
    if args.expect_sha256 and pool_sha != args.expect_sha256:
        raise SystemExit(f"pool sha256 mismatch: {pool_sha} != {args.expect_sha256}")
    docs = [json.loads(line) for line in pool_bytes.decode("utf-8").splitlines() if line.strip()]

    q25_cache: dict[str, str] = {}
    p4_cache: dict[str, str] = {}
    for cdir in args.caches:
        for fname, target in (("qwen25.jsonl", q25_cache), ("phi4.jsonl", p4_cache)):
            p = cdir / fname
            if p.is_file():
                for line in p.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        rec = json.loads(line)
                        target[rec["key"]] = rec["response"]

    def _decode(model_id: str, cache: dict[str, str]) -> tuple[list[set], int, int]:
        out, ok, miss = [], 0, 0
        for doc in docs:
            spans = set()
            for indices in ai.chunks(doc, limit=1600, lines=16):
                ct = ai.numbered(doc, indices)
                ck = hashlib.sha256(f"{PROTOCOL}:{model_id}:{ct}".encode("utf-8")).hexdigest()[:24]
                if ck not in cache:
                    miss += 1
                    continue
                s, parsed_ok = _locate_chunk_entities(doc, indices, cache[ck])
                ok += int(parsed_ok)
                spans.update(s)
            out.append(set(ai.flat(spans)))
        return out, ok, miss

    q25_all, q25_ok, q25_miss = _decode("qwen2.5-7b-bnb", q25_cache)
    p4_all, p4_ok, p4_miss = _decode("phi-4-14b-bnb", p4_cache)
    if q25_miss or p4_miss:
        raise SystemExit(f"missing cached chunks: qwen25={q25_miss}, phi4={p4_miss}")
    pipe_all = kkt.pipeline_pass(docs)

    release_lines = []
    counts = Counter()
    by_domain = Counter()
    by_domain_org = Counter()
    for doc, a25, ap4, ap in zip(docs, q25_all, p4_all, pipe_all, strict=True):
        accepted, uncertain = combine_3fam(rule, a25, ap4, set(map(tuple, ap)))
        segs = doc["segments"]
        mentions = []
        for i, s, e, cat in sorted(accepted):
            mentions.append([i, s, e, cat, None, segs[i][s:e]])
            counts[f"mentions:{cat}"] += 1
            if cat == "ORGANIZATION":
                by_domain_org[doc["domain"]] += 1
        unc_list = [list(u) for u in sorted(uncertain)]
        counts["uncertain_regions"] += len(unc_list)
        counts["segments"] += len(segs)
        by_domain[doc["domain"]] += 1
        row = {
            "format": annotation.AI_FORMAT,
            "protocol": cal["protocol"],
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
            "annotation": {
                "method": cal["protocol"],
                "rule": rule,
                "coverage": "complete",
                "ai_verified": True,
            },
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
        "stage": "assemble-v14",
        "rule": rule,
        "calibration_sha256": hashlib.sha256(args.calibration.read_bytes()).hexdigest(),
        "guidelines_sha256": hashlib.sha256(KK_V14_GUIDELINES.encode("utf-8")).hexdigest(),
        "pool_sha256": pool_sha,
        "release_sha256": rel_sha,
        "release_bytes": len(release_bytes),
        "documents": len(validated),
        "counts": dict(counts),
        "by_domain": dict(sorted(by_domain.items())),
        "org_mentions_by_domain": dict(sorted(by_domain_org.items())),
        "decoded_ok_chunks": {"qwen25": q25_ok, "phi4": p4_ok},
        "python": platform.python_version(),
    }
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    args.receipt.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "documents": len(validated),
        "release_sha256": rel_sha,
        "counts": dict(counts),
        "by_domain": dict(sorted(by_domain.items())),
        "org_mentions_by_domain": dict(sorted(by_domain_org.items())),
    }, indent=2), flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_cal = sub.add_parser("calibrate")
    p_cal.add_argument("--out", type=Path, required=True)
    p_cal.add_argument("--data-cache", type=Path, default=Path("/kaggle/temp/cache"))
    p_cal.add_argument("--private-releases", type=Path, default=None)
    p_cal.add_argument("--e1-sample", type=int, default=500)
    p_cal.add_argument("--batch-size", type=int, default=8)

    p_ann = sub.add_parser("annotate")
    p_ann.add_argument("--pool", type=Path, required=True)
    p_ann.add_argument("--expect-sha256", type=str, default=None)
    p_ann.add_argument("--calibration", type=Path, required=True)
    p_ann.add_argument("--rule", type=str, default=None)
    p_ann.add_argument("--out", type=Path, required=True)
    p_ann.add_argument("--limit", type=int, default=None)
    p_ann.add_argument("--batch-size", type=int, default=8)

    # 3-family consensus (Qwen2.5-7B + Phi-4-14B + V6f-pipeline), calibrated in teacher-calibration.json
    p_llm = sub.add_parser("annotate-llm")
    p_llm.add_argument("--pool", type=Path, required=True)
    p_llm.add_argument("--expect-sha256", type=str, default=None)
    p_llm.add_argument("--shard-idx", type=int, default=0)
    p_llm.add_argument("--num-shards", type=int, default=1)
    p_llm.add_argument("--batch-size", type=int, default=4)
    p_llm.add_argument("--out", type=Path, required=True)

    p_asm = sub.add_parser("assemble-v14")
    p_asm.add_argument("--pool", type=Path, required=True)
    p_asm.add_argument("--expect-sha256", type=str, default=None)
    p_asm.add_argument("--calibration", type=Path, required=True)
    p_asm.add_argument("--caches", type=Path, nargs="+", required=True)
    p_asm.add_argument("--out", type=Path, required=True)
    p_asm.add_argument("--receipt", type=Path, required=True)

    args = parser.parse_args()
    if args.cmd == "calibrate":
        return cmd_calibrate(args)
    if args.cmd == "annotate-llm":
        return cmd_annotate_llm(args)
    if args.cmd == "assemble-v14":
        return cmd_assemble_v14(args)
    return cmd_annotate(args)


if __name__ == "__main__":
    raise SystemExit(main())
