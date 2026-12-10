"""Runtime-neutral driver of the AI-assisted annotation workflow (evaluation/ai_annotation.py, QR-15).

    python evaluation/annotate_run.py smoke|pilot|annotate --out DIR --profile kaggle [--shards DIR]
        [--selection FILE] [--cache DIR] [--source DIR ...]

On Kaggle `execute` runs with `Servers`: one local vLLM OpenAI-compatible server per model, started on demand
on the kernel's GPUs and stopped before the next model loads.

Stages:
- `smoke`: every model of the profile answers one synthetic line (E2, no corpus text).
- `pilot`: every model of the profile and the whole workflow run on the FactRuEval training and
  development parts against their human labels, to choose the roles.
- `annotate`: with the frozen roles of the profile, label the held-out cohort and its extension
  (inventories rebuilt from the pinned shards and the registered selection) and the independent
  human parts FactRuEval reported_before and Universal NER Russian PUD.

`DIR/report.json` and `DIR/run.log` hold counts only. Documents, responses, annotations and releases
are written under `DIR/private/` and the cache folder with suffixes that the research runners never
return to the workstation (`.jsonl`, `.resp`, `.records`).
"""

import argparse
import hashlib
import json
import multiprocessing
import os
import platform
import subprocess
import sys
import time
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))
sys.path.insert(0, str(ROOT / "src"))
import ai_annotation as ai  # noqa: E402
import annotation  # noqa: E402

COHORT_INVENTORY_SHA256 = "ed8dfac9fa13d119e403698fc7dccf3bf09234d8f0f3814f528b857756a11553"
# The registered selection (`selection_sha256` 5ff76e06…) without its `script_sha256` field: a rerun of
# `heldout_cohort.py select` after an unrelated script change reproduces this content exactly.
SELECTION_CONTENT_SHA256 = "12c5fd212b5e6061a87e13f9f4d6181ee12f770611cc957483fbc6963703d0d6"


def selection_content(data):
    value = json.loads(data)
    return hashlib.sha256(json.dumps({k: v for k, v in value.items() if k != "script_sha256"},
                                     ensure_ascii=False, sort_keys=True).encode()).hexdigest()
# Frozen roles per runtime profile, chosen from that profile's pilot (docs/quality/README.md §21).
ROLES = {
    "kaggle": {"extractors": ["mistral-nemo-12b", "qwen3-14b-awq", "qwen3-32b-awq"],
               "adjudicator": "qwen3-32b-awq", "verifier": "mistral-nemo-12b"},
    "kazakh": {"extractors": ["xlm-roberta-large-kaznerd", "kk-bert-small-morph-bpe-kaznerd", "kk-bert-small-unigram-kaznerd"],
               "adjudicator": "qwen3-14b-awq", "verifier": "phi-4-bnb"},
    "kazakh-cpu": {"extractors": ["xlm-roberta-large-kaznerd", "kk-bert-small-morph-bpe-kaznerd", "kk-bert-small-unigram-kaznerd"],
                   "adjudicator": "qwen2.5-1.5b-instruct-gguf", "verifier": "phi-4-mini-gguf"},
    "russian-cpu": {"extractors": ["xlm-roberta-large-ner-ru", "sberbank-rubert-base-ner-ru", "rubert-tiny-news-ner-ru"],
                    "adjudicator": "qwen2.5-1.5b-instruct-gguf", "verifier": "phi-4-mini-gguf"},
    "russian-gpu": {"extractors": ["xlm-roberta-large-ner-ru", "sberbank-rubert-base-ner-ru", "rubert-collection3-ner-ru"],
                    "adjudicator": "qwen2.5-7b-bnb", "verifier": "phi-4-mini-fp16"},
    "russian-cpu-v2": {"extractors": ["sberbank-rubert-base-ner-ru", "gliner-multi-v2.1", "xlm-roberta-large-ner-ru"],
                       "adjudicator": "qwen2.5-1.5b-instruct-gguf", "verifier": "phi-4-mini-gguf"},
}


def choose_roles(pilot, specs):
    """Roles fixed by rule from a pilot report, before any target corpus is labelled: every model
    extracts; the adjudicator is the generative model with the highest mean single-annotator overlap
    F1 over both categories; the verifier is the best generative model of another repository owner
    (family), or the runner-up when all share one."""
    def mean(model):
        values = [result["single_annotators"][model][category]["overlap"]["f1"] or 0.0
                  for result in pilot["quality_against_human"].values() for category in ai.CATEGORIES]
        return sum(values) / len(values)

    generative = [m for m in specs if specs[m].get("runtime", {}).get("backend") != "hf_ner"] or list(specs)
    ranked = sorted(generative, key=lambda model: (-mean(model), model))
    family = specs[ranked[0]]["repo"].split("/")[0]
    others = [model for model in ranked[1:] if specs[model]["repo"].split("/")[0] != family] or ranked[1:]
    return {"extractors": sorted(specs), "adjudicator": ranked[0], "verifier": others[0],
            "rule": "adjudicator: best mean single overlap F1 on the pilot (generative); verifier: best of another family",
            "pilot_mean_overlap_f1": {model: round(mean(model), 4) for model in sorted(specs, key=lambda m: (-mean(m), m))}}


def registry_specs(profile):
    models = json.loads((ROOT / "evaluation" / "models.json").read_text(encoding="utf-8"))
    return {entry["id"]: entry for entry in models["annotation_models"] if profile in entry["runtime"]["profiles"]}


def kk_legal_inventory(data_cache, limit):
    import real_data
    from kk_legal_eda import SOURCE

    item = next(item for item in real_data.load_registry()["datasets"] if item["id"] == SOURCE)
    data = real_data.fetch(item, data_cache)
    excluded, regions, sentences = real_data.kk_legal_exclusions()
    if regions:
        raise SystemExit("The pinned cohort-disjoint selection is required.")
    acts = defaultdict(list)
    for record, text, _ in real_data.kk_legal_sentences(data, excluded, labels=False, exclude_regions=False,
                                                       excluded_sentences=sentences, source_order=True):
        acts[record].append(text)
    if sum(map(len, acts.values())) != item["parsed_samples"]:
        raise SystemExit("The pinned legal sentence count did not reproduce.")
    families = defaultdict(list)
    for record, segs in acts.items():
        if 3 <= len(segs) <= 60:
            families[record[0]].append(record)
    for family in families.values():
        family.sort(key=lambda record: hashlib.sha256(record.encode()).digest(), reverse=True)
    selected, seen_norms = [], set()
    while len(selected) < min(limit, sum(len(f) for f in families.values()) + len(selected)):
        progressed = False
        for _, family in sorted(families.items()):
            while family:
                record = family.pop()
                norms = [real_data.normalized(s) for s in acts[record]]
                if norms and sum(1 for n in norms if n in seen_norms) / len(norms) > 0.5:
                    continue
                seen_norms.update(norms)
                selected.append(record)
                progressed = True
                break
            if len(selected) == limit:
                break
        if not progressed:
            break
    return [
        {"document_id": f"kk-legal-{record.lower()}", "source_group": f"adilet-{record.lower()}",
         "source_record": f"adilet-{record.lower()}", "source_sha256": item["sha256"],
         "domain": f"adilet-{record[0].lower()}", "language": "kk", "segments": acts[record]}
        for record in selected
    ]


def kk_calibration_passed(report):
    benchmark = report["quality_against_human"]["kaznerd-valid"]["workflow"]
    incomplete = report["counts"]["incomplete_documents"].get("kaznerd-valid", 0)
    return incomplete <= 0.02 * report["sets"]["kaznerd-valid"]["documents"] and all(
        metrics["gold"] >= 50 and
        all((metrics[scheme][metric] or 0) >= threshold
            for scheme, threshold in (("overlap", 0.85), ("exact", 0.80))
            for metric in ("precision", "recall"))
        for metrics in (benchmark[category] for category in ai.CATEGORIES)
    )


def ru_calibration_passed(report):
    benchmark = report["quality_against_human"]["factrueval-development"]["workflow"]
    incomplete = report["counts"]["incomplete_documents"].get("factrueval-development", 0)
    per = benchmark["PERSON"]
    org = benchmark["ORGANIZATION"]
    return (
        incomplete <= 0.30 * report["sets"]["factrueval-development"]["documents"]
        and per["gold"] >= 50 and org["gold"] >= 50
        and (per["overlap"]["precision"] or 0) >= 0.85 and (per["overlap"]["recall"] or 0) >= 0.85
        and (org["overlap"]["precision"] or 0) >= 0.80 and (org["overlap"]["recall"] or 0) >= 0.55
    )


def ru_corpus_inventory(data_cache, sources, limit, *, pack=10, offset=0):
    """Build a deterministic, deduplicated, leakage-aware inventory of real Russian sentences from
    admitted deployable_training sources, packed into multi-sentence documents for QR-15 annotation."""
    import re
    import real_data

    reg = {item["id"]: item for item in real_data.load_registry()["datasets"]}
    sent_split = re.compile(r"(?<=[.!?])\s+(?=[А-ЯЁA-Z0-9«\"(])")
    per_source = {}
    for sid in sources:
        item = reg.get(sid)
        if not item or item.get("language") != "ru" or not item.get("deployable_training"):
            raise SystemExit(f"Russian training source not eligible: {sid}")
        data = real_data.fetch(item, data_cache)
        cands = []
        seen_local = set()
        for text, _ in real_data.PARSERS[item["format"]](data):
            # Split long legal acts into clean sentences; keep short/medium sentences as-is.
            parts = [p.strip() for p in re.split(r"\n+", text) if p.strip()]
            pieces = []
            for p in parts:
                if len(p) <= 320:
                    pieces.append(p)
                else:
                    pieces.extend(s.strip() for s in sent_split.split(p) if s.strip())
            for seg in pieces:
                if not (35 <= len(seg) <= 380):
                    continue
                if not any("а" <= ch.lower() <= "я" or ch.lower() == "ё" for ch in seg):
                    continue
                norm = real_data.normalized(seg)
                if not norm or norm in seen_local:
                    continue
                seen_local.add(norm)
                cands.append((hashlib.sha256(f"{sid}:{norm}".encode()).digest(), seg, norm))
        cands.sort(key=lambda x: x[0])
        per_source[sid] = (item, cands)

    # Round-robin across sources after skipping `offset` sentences per source.
    cursors = {sid: min(offset, len(cands)) for sid, (_, cands) in per_source.items()}
    chosen = defaultdict(list)
    seen_global = set()
    total = 0
    while total < limit:
        progressed = False
        for sid in sources:
            item, cands = per_source[sid]
            while cursors[sid] < len(cands):
                _, seg, norm = cands[cursors[sid]]
                cursors[sid] += 1
                if norm in seen_global:
                    continue
                seen_global.add(norm)
                chosen[sid].append(seg)
                total += 1
                progressed = True
                break
            if total >= limit:
                break
        if not progressed:
            break

    docs = []
    for sid in sources:
        item, _ = per_source[sid]
        segs = chosen[sid]
        for idx in range(0, len(segs), pack):
            chunk = segs[idx:idx + pack]
            docs.append({
                "document_id": f"ru-ai-{sid}-o{offset}-{idx // pack:05d}" if offset else f"ru-ai-{sid}-{idx // pack:05d}",
                "source_group": f"ru-ai-{sid}-o{offset}-{idx // pack:05d}" if offset else f"ru-ai-{sid}-{idx // pack:05d}",
                "source_record": f"{sid}-o{offset}-{idx}-{idx + len(chunk)}",
                "source_sha256": item["sha256"],
                "domain": item["domain"],
                "language": "ru",
                "segments": chunk,
            })
    return docs


def execute(stage, out, specs, roles, backend, *, cache, data_cache, shards=None, selection=None,
            commit=lambda: None, profile="kaggle", legal_acts=0, calibration=None,
            ru_sources=None, ru_limit=0, ru_offset=0):
    """Run one stage; returns the aggregate report. `backend(model)` returns a callable
    (conversations, max_tokens, temperature, seed) -> {"device", "texts"}."""
    private = out / "private"
    private.mkdir(parents=True, exist_ok=False)
    started = time.time()
    usage = {}
    kazakh = profile in {"kazakh", "kazakh-cpu"}
    russian_v2 = profile == "russian-cpu-v2"
    russian_cpu = profile in {"russian-cpu", "russian-gpu", "russian-cpu-v2"}
    offline_cpu = kazakh or russian_cpu
    guidelines = ai.KK_GUIDELINES if kazakh else ai.RU_V2_GUIDELINES if russian_v2 else ai.GUIDELINES
    log = (out / "run.log").open("w", encoding="utf-8")

    def note(message):
        line = f"{time.time() - started:8.1f}s {message}"
        log.write(line + "\n")
        log.flush()
        print(line, flush=True)  # counts only

    def cached(model, conversation, max_tokens, temperature, seed):
        spec = specs[model]
        config = [ai.PROTOCOL, profile, spec["revision"], spec.get("runtime"), getattr(backend, "environment", None),
                  conversation, max_tokens, temperature, seed]
        digest = hashlib.sha256(json.dumps(config,
                                           ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        return cache / model / digest[:2] / f"{digest}.resp"

    def generate(model, conversations, key, with_line=None, count=None, max_tokens=4096):
        """Parsed responses; a malformed answer is retried once with another seed. Responses are
        cached privately, so a repeated run reuses completed work."""
        results = [None] * len(conversations)
        pending = list(range(len(conversations)))
        for attempt, (temperature, seed) in enumerate(((0.0, 0), (0.3, 1))):
            if not pending:
                break
            begin = time.time()
            texts = {}
            for i in pending:
                path = cached(model, conversations[i], max_tokens, temperature, seed)
                if path.is_file():
                    texts[i] = path.read_text(encoding="utf-8")
            missing = [i for i in pending if i not in texts]
            if missing:
                call = backend(model)
                backend_kind = specs[model].get("runtime", {}).get("backend")
                step = 16 if backend_kind == "llama_cpp" else 32 if backend_kind in {"hf_ner", "gliner"} else 256
                for start in range(0, len(missing), step):
                    batch = missing[start:start + step]
                    answer = call([conversations[i] for i in batch], max_tokens, temperature, seed)
                    usage.setdefault(model, {"calls": 0, "seconds": 0.0})["device"] = answer["device"]
                    for i, text in zip(batch, answer["texts"], strict=True):
                        if not text:
                            texts[i] = ""
                            continue
                        texts[i] = text
                        path = cached(model, conversations[i], max_tokens, temperature, seed)
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_text(text, encoding="utf-8")
                    commit()
            entry = usage.setdefault(model, {"calls": 0, "seconds": 0.0})
            entry["calls"] += len(missing)
            entry["cached"] = entry.get("cached", 0) + len(pending) - len(missing)
            entry["seconds"] = round(entry["seconds"] + time.time() - begin, 1)
            still = []
            for i in pending:
                value = ai.response_json(texts[i], key)
                parsed = (ai.groups(value, count[i]) if key == "groups" else
                          ai.entities(value, with_line, occurrence=kazakh and with_line)
                          if value is not None else None)
                if parsed is None:
                    still.append(i)
                else:
                    results[i] = parsed
            note(f"{model} {key} attempt {attempt}: {len(pending) - len(still)}/{len(pending)} parsed, "
                 f"{len(pending) - len(missing)} cached")
            pending = still
        return results, len(pending)

    def run(sets, roles, *, extract_only=False):
        docs = [(name, k) for name, documents in sets.items() for k in range(len(documents))]
        doc = {key: sets[key[0]][key[1]] for key in docs}
        tasks = [(key, indices) for key in docs for indices in
                 (ai.chunks(doc[key], limit=1600, lines=12) if offline_cpu else ai.chunks(doc[key]))]
        counts = {"chunks": len(tasks), "segments": sum(len(doc[k]["segments"]) for k in docs)}
        incomplete = set()
        passes = {}
        def _kk_clean(key, spans):
            if not (kazakh or russian_v2):
                return spans
            segs = doc[key]["segments"]
            return {m for m in spans if not (len(segs[m[0]][m[1]:m[2]].split()) == 1 and not any(c.isupper() for c in segs[m[0]][m[1]:m[2]]))}

        for model in roles["extractors"]:
            responses, failed = generate(model, [ai.extract_prompt(doc[k], idx, guidelines) for k, idx in tasks],
                                         "entities", with_line=True, max_tokens=1024 if russian_v2 else 768 if offline_cpu else 4096)
            c = Counter()
            found = {key: set() for key in docs}
            for (key, indices), response in zip(tasks, responses):
                if response is None:
                    incomplete.add(key)
                    continue
                mapped = Counter()
                found[key] |= _kk_clean(key, ai.map_entities(doc[key], indices, response, mapped, strict=kazakh))
                if mapped["unmapped"]:
                    incomplete.add(key)
                c.update(mapped)
            passes[model] = {key: set(ai.flat(found[key])) for key in docs}
            counts[f"extract:{model}"] = {"failed_chunks": failed, **dict(c),
                                          "mentions": sum(len(v) for v in passes[model].values())}
        if extract_only:
            counts["incomplete_documents"] = dict(Counter(name for name, _ in sorted(incomplete)))
            return {}, {}, passes, counts, incomplete
        accepted, clusters, votes, minority = {}, [], Counter(), Counter()
        for key in docs:
            agreed, rest = ai.vote({m: passes[m][key] for m in roles["extractors"]})
            accepted[key] = set(agreed)
            for m in agreed:
                votes[f"{m[3]}:{sum(m in passes[x][key] for x in roles['extractors'])}"] += 1
            for m in {m for x in roles["extractors"] for m in passes[x][key]} - set(agreed):
                winner = next((a for a in agreed if a[0] == m[0] and a[1] < m[2] and m[1] < a[2]), None)
                if winner:
                    minority[ai.disagreement(doc[key]["segments"][m[0]], [m, winner])] += 1
            clusters.extend((key, cluster) for cluster in rest)
        counts["minority_resolved_by_majority"] = dict(sorted(minority.items()))
        counts["majority"] = {f"{k}_of_{len(roles['extractors'])}": v for k, v in sorted(votes.items())}
        counts["clusters"] = len(clusters)

        def adjudicate(items, label, *, verify=False, verify_single_only=False):
            prompts = []
            for key, cluster in items:
                i, s, e = ai.cluster_region(cluster)
                line = doc[key]["segments"][i]
                options = sorted({(line[m[1]:m[2]], m[3]) for m in cluster})
                prompts.append(ai.adjudicate_prompt(doc[key], i, s, e, options, guidelines))
            responses, failed = generate(roles["adjudicator"], prompts, "entities", with_line=False,
                                         max_tokens=512 if russian_v2 else 256 if offline_cpu else 4096)
            outcome, kinds = Counter({"unresolved": failed}), defaultdict(Counter)
            pending_verify = []
            for (key, cluster), response in zip(items, responses):
                kind = ai.disagreement(doc[key]["segments"][cluster[0][0]], cluster)
                if response is None:
                    incomplete.add(key)
                    kinds[kind]["unresolved"] += 1
                    continue
                mapped = Counter()
                result = ai.resolve(doc[key], ai.cluster_region(cluster), response, accepted[key], mapped)
                if mapped["unmapped"]:
                    outcome.update(mapped)
                if verify and result and (not verify_single_only or len(cluster) == 1):
                    pending_verify.append((key, cluster, kind, result))
                    continue
                accepted[key] |= result
                candidates = set(cluster)
                decision = ("rejected_all" if not result else "kept_option" if result <= candidates
                            else "corrected" if not result & candidates else "kept_and_corrected")
                outcome[decision] += 1
                kinds[kind][decision] += 1
            if pending_verify:
                v_prompts = []
                for key, cluster, _, result in pending_verify:
                    i, s, e = ai.cluster_region(list(result))
                    line = doc[key]["segments"][i]
                    options = sorted({(line[m[1]:m[2]], m[3]) for m in result})
                    v_prompts.append(ai.adjudicate_prompt(doc[key], i, s, e, options, guidelines,
                                                          omission=(kazakh or russian_v2) and len(cluster) == 1))
                v_responses, v_failed = generate(roles["verifier"], v_prompts, "entities", with_line=False,
                                                 max_tokens=512 if russian_v2 else 256 if offline_cpu else 4096)
                outcome["verifier_unresolved"] += v_failed
                for (key, cluster, kind, result), v_resp in zip(pending_verify, v_responses):
                    if v_resp is None:
                        incomplete.add(key)
                        kinds[kind]["unresolved"] += 1
                        continue
                    v_mapped = Counter()
                    confirmed = ai.resolve(doc[key], ai.cluster_region(list(result)), v_resp, accepted[key], v_mapped)
                    confirmed = _kk_clean(key, {m for m in confirmed if any(
                        r[0] == m[0] and r[1] < m[2] and m[1] < r[2] and r[3] == m[3] for r in result)})
                    accepted[key] |= confirmed
                    candidates = set(cluster)
                    decision = ("rejected_all" if not confirmed else "kept_option" if confirmed <= candidates
                                else "corrected" if not confirmed & candidates else "kept_and_corrected")
                    outcome[decision] += 1
                    kinds[kind][decision] += 1
            counts[label] = {**dict(outcome), "by_kind": {k: dict(v) for k, v in sorted(kinds.items())}}

        adjudicate(clusters, "adjudication", verify=offline_cpu, verify_single_only=russian_v2)
        repeats = [(key, cluster) for key in docs for cluster in ai.unlabeled_repeats(doc[key], accepted[key])]
        counts["repeat_candidates"] = len(repeats)
        adjudicate(repeats, "repeat_adjudication", verify=offline_cpu, verify_single_only=russian_v2)
        if russian_v2:
            counts["omission_review"] = {"skipped": True}
        else:
            reviews, failed = generate(roles["adjudicator"],
                                       [ai.review_prompt(doc[k], idx, accepted[k], guidelines) for k, idx in tasks],
                                       "entities", with_line=True, max_tokens=256 if offline_cpu else 4096)
            c = Counter({"failed_chunks": failed})
            proposals = []
            for (key, indices), response in zip(tasks, reviews):
                if response is None:
                    incomplete.add(key)
                    continue
                mapped = Counter()
                mentions = ai.map_entities(doc[key], indices, response, mapped, strict=False)
                c.update(mapped)
                for m in ai.flat(mentions):
                    if not any(a[0] == m[0] and a[1] < m[2] and m[1] < a[2] for a in accepted[key]):
                        proposals.append((key, [m]))
            prompts = [ai.adjudicate_prompt(doc[k], *ai.cluster_region(cl), [(doc[k]["segments"][cl[0][0]][
                cl[0][1]:cl[0][2]], cl[0][3])], guidelines, omission=kazakh) for k, cl in proposals]
            verdicts, failed = generate(roles["verifier"], prompts, "entities", with_line=False,
                                        max_tokens=256 if offline_cpu else 4096)
            c.update({"proposed": len(proposals), "verifier_unresolved": failed})
            for (key, cluster), response in zip(proposals, verdicts):
                if response is None:
                    incomplete.add(key)
                    continue
                mapped = Counter()
                result = _kk_clean(key, {m for m in ai.resolve(doc[key], ai.cluster_region(cluster), response, accepted[key], mapped)
                          if m[3] == cluster[0][3]})
                if mapped["unmapped"]:
                    incomplete.add(key)
                    c.update(mapped)
                c["confirmed" if result else "rejected"] += 1
                accepted[key] |= result
            counts["omission_review"] = dict(c)
        final = {key: ai.flat(accepted[key]) for key in docs}
        link_items = []
        for key in docs:
            surfaces = sorted({doc[key]["segments"][m[0]][m[1]:m[2]] for m in final[key] if m[3] == "PERSON"})
            if len(surfaces) > 1:
                link_items.append((key, surfaces))
        if russian_v2:
            counts["linking"] = {"documents": len(link_items), "unresolved": 0, "method": "deterministic_stem"}
            grouped = {}
            for key, surfaces in link_items:
                groups_list = []
                for idx_s, surf in enumerate(surfaces, 1):
                    stems = {w.lower()[:5] for w in surf.replace(".", " ").split() if len(w) >= 5}
                    placed = False
                    for g_stems, g_ids in groups_list:
                        if stems and (stems & g_stems):
                            g_stems |= stems
                            g_ids.append(idx_s)
                            placed = True
                            break
                    if not placed:
                        groups_list.append((set(stems), [idx_s]))
                grouped[key] = (surfaces, [g_ids for _, g_ids in groups_list])
        else:
            responses, failed = generate(roles["adjudicator"], [ai.link_prompt(s) for _, s in link_items], "groups",
                                         count=[len(s) for _, s in link_items], max_tokens=512 if offline_cpu else 4096)
            counts["linking"] = {"documents": len(link_items), "unresolved": failed}
            incomplete.update(key for (key, _), response in zip(link_items, responses) if response is None)
            grouped = {key: (surfaces, response) for (key, surfaces), response in zip(link_items, responses)}
        links = {}
        for key in docs:
            people = [m for m in final[key] if m[3] == "PERSON"]
            surfaces, response = grouped.get(key, (sorted({doc[key]["segments"][m[0]][m[1]:m[2]]
                                                           for m in people}), None))
            group_of = {surface: n + 1 for n, surface in enumerate(surfaces)}
            if response:
                group_of = {surfaces[n - 1]: g + 1 for g, group in enumerate(response) for n in group}
            links[key] = {(m[0], m[1], m[2]): group_of[doc[key]["segments"][m[0]][m[1]:m[2]]] for m in people}
        counts["final_mentions"] = sum(len(v) for v in final.values())
        counts["incomplete_documents"] = dict(Counter(name for name, _ in sorted(incomplete)))
        (private / "annotations.records").write_text(json.dumps({
            "passes": {m: {f"{k[0]}|{k[1]}": sorted(v) for k, v in per.items()} for m, per in passes.items()},
            "final": {f"{k[0]}|{k[1]}": sorted(v) for k, v in final.items()},
            "links": {f"{k[0]}|{k[1]}": [[*span, n] for span, n in sorted(v.items())] for k, v in links.items()}},
            ensure_ascii=False), encoding="utf-8")
        commit()
        return final, links, passes, counts, incomplete

    def gold_sets(names, sample_limit=None):
        import real_data

        datasets = {item["id"]: item for item in real_data.load_registry()["datasets"]}
        sets, notes = {}, {}
        for name, dataset, part, pack in names:
            item = datasets[dataset]
            data = real_data.fetch(item, data_cache)
            samples = real_data.dataset_samples(item, data, part if item.get("split") else None)
            if sample_limit is not None:
                samples = sorted(samples, key=lambda sample: hashlib.sha256(sample[0].encode()).digest())[:sample_limit]
            documents, crossing = ai.gold_documents(name, samples, item["labels"], preserve_offsets=kazakh)
            if pack:
                packed = []
                for start in range(0, len(documents), pack):
                    group = documents[start:start + pack]
                    segments, gold = [], []
                    for d in group:
                        gold += [(len(segments) + g[0], *g[1:]) for g in d["gold"]]
                        segments += d["segments"]
                    packed.append({"document_id": group[0]["document_id"], "source_group": group[0]["source_group"],
                                   "domain": name, "segments": segments, "gold": gold})
                documents = packed
            sets[name] = documents
            notes[name] = {"dataset": dataset, "part": part, "sha256": item["sha256"], "documents": len(documents),
                           "segments": sum(len(d["segments"]) for d in documents),
                           "gold_mentions": sum(len(d["gold"]) for d in documents),
                           "mentions_crossing_lines_excluded": crossing}
            commit()
        return sets, notes

    def keyed(name, per_doc):
        # (document:segment, start, end, category): the scorers compare segment-local spans.
        return {(f"{k[1]}:{m[0]}", *m[1:]) for k, ms in per_doc.items() if k[0] == name for m in ms}

    def measured(sets, final, passes, roles):
        result = {}
        for name, documents in sets.items():
            if documents and "gold" in documents[0]:
                gold = {(f"{k}:{m[0]}", *m[1:]) for k, d in enumerate(documents) for m in d["gold"]}
                result[name] = {"single_annotators": {m: ai.score(gold, keyed(name, passes[m]))
                                                      for m in roles["extractors"]}}
                if final:
                    result[name]["workflow"] = ai.score(gold, keyed(name, final))
        return result

    def pairwise(sets, passes, roles):
        models = roles["extractors"]
        return {name: {f"{models[a]}|{models[b]}": ai.agreement(keyed(name, passes[models[a]]),
                                                                 keyed(name, passes[models[b]]))
                       for a in range(len(models)) for b in range(a + 1, len(models))} for name in sets}

    every = {**roles, "extractors": sorted(specs)}
    used = sorted(specs) if stage in {"smoke", "screen", "pilot"} else sorted(
        set(roles["extractors"]) | {roles["adjudicator"], roles["verifier"]})
    report = {"stage": stage, "protocol": ai.PROTOCOL, "roles": roles if stage in {"annotate", "calibrate", "ru-corpus", "legal"} else every,
              "guidelines_sha256": hashlib.sha256(guidelines.encode()).hexdigest(),
              "models": {m: {k: specs[m][k] for k in ("repo", "revision", "licence")} for m in used}}
    if offline_cpu:
        report["inference_environment"] = getattr(backend, "environment", None)
    if stage == "smoke":
        line = {"segments": ["Министр А. Б. Сәрсенов Қаржы министрлігіне хат жіберді." if kazakh else
                             "Директор ООО «Звезда» Петров О.И. направил письмо в Министерство финансов."]}
        report["smoke"] = {}
        for model in used:
            responses, failed = generate(model, [ai.extract_prompt(line, [0], guidelines)], "entities", with_line=True,
                                         max_tokens=256 if offline_cpu else 4096)
            report["smoke"][model] = {"failed": failed, "entities": len(responses[0] or [])}
    elif stage in {"screen", "pilot", "calibrate"}:
        if kazakh:
            benchmark = (("kaznerd-valid", "development", 1600, 10) if stage == "calibrate" else
                         ("kaznerd-train", "training", 480, 0))
            name, part, limit, pack = benchmark
            sets, notes = gold_sets([(name, name, part, pack)], sample_limit=limit)
        elif russian_cpu and stage in {"screen", "calibrate"}:
            sets, notes = gold_sets([("factrueval-development", "factrueval-2016", "development", 0)])
        else:
            sets, notes = gold_sets([("factrueval-development", "factrueval-2016", "development", 0),
                                     ("factrueval-training", "factrueval-2016", "training", 0)])
        active_roles = roles if stage == "calibrate" else every
        final, links, passes, counts, _ = run(sets, active_roles, extract_only=stage == "screen")
        report.update({"sets": notes, "counts": counts, "quality_against_human": measured(sets, final, passes, active_roles),
                       "pairwise_agreement": pairwise(sets, passes, active_roles)})
    elif stage == "ru-corpus":
        if not calibration or not ru_calibration_passed(calibration):
            raise SystemExit("Russian benchmark quality did not meet the frozen training admission criteria.")
        rows = ru_corpus_inventory(data_cache, ru_sources or [], ru_limit, offset=ru_offset)
        name = "ru-corpus"
        sets = {name: ai.document_rows({"documents": rows})}
        final, links, passes, counts, incomplete = run(sets, roles)
        release = b"".join(annotation.encode(ai.release_line(row, final[(name, k)], links[(name, k)],
                                                               annotation.AI_FORMAT))
                           for k, row in enumerate(rows) if (name, k) not in incomplete)
        documents = list(annotation.release_rows(release, annotation.AI_FORMAT)) if release else []
        if documents:
            (private / "ru-corpus-release.jsonl").write_bytes(release)
        report.update({"counts": counts, "pairwise_agreement": pairwise(sets, passes, roles),
                       "calibration_sha256": ai.fingerprint(calibration),
                       "sources": list(ru_sources or []),
                       "offset": ru_offset,
                       "release": {"sha256": annotation.digest(release) if documents else None,
                                   "inventory_sha256": annotation.digest(annotation.encode(rows)),
                                   "selected_documents": len(rows), "released_documents": len(documents),
                                   "released_sentences": sum(len(d.segments) for d in documents),
                                   "counts_by_domain": dict(Counter(d.domain for d in documents)),
                                   "mentions": dict(Counter(m[3] for d in documents for m in d.mentions))}})
    elif stage == "legal":
        if not calibration or not kk_calibration_passed(calibration):
            raise SystemExit("Kazakh benchmark quality did not meet the frozen training admission criteria.")
        rows = kk_legal_inventory(data_cache, legal_acts)
        name = "kk-legalrag-distant-v2"
        sets = {name: ai.document_rows({"documents": rows})}
        final, links, passes, counts, incomplete = run(sets, roles)
        release = b"".join(annotation.encode(ai.release_line(row, final[(name, k)], links[(name, k)],
                                                               annotation.AI_FORMAT))
                           for k, row in enumerate(rows) if (name, k) not in incomplete)
        documents = list(annotation.release_rows(release, annotation.AI_FORMAT)) if release else []
        if documents:
            (private / "kk-legal-release.jsonl").write_bytes(release)
        report.update({"counts": counts, "pairwise_agreement": pairwise(sets, passes, roles),
                       "calibration_sha256": ai.fingerprint(calibration),
                       "release": {"sha256": annotation.digest(release) if documents else None,
                                   "inventory_sha256": annotation.digest(annotation.encode(rows)),
                                   "selected_acts": len(rows), "released_acts": len(documents),
                                   "released_sentences": sum(len(d.segments) for d in documents),
                                   "counts_by_act_code_prefix": dict(Counter(d.domain for d in documents)),
                                   "mentions": dict(Counter(m[3] for d in documents for m in d.mentions))}})
    else:
        import heldout_cohort

        data = selection.read_bytes()
        if selection_content(data) != SELECTION_CONTENT_SHA256:
            raise SystemExit("the selection differs from the registered one")
        chosen = json.loads(data)
        cohort = heldout_cohort.build_inventory(shards, chosen, "documents")
        extension = heldout_cohort.build_inventory(shards, chosen, "extension")
        cohort_bytes, extension_bytes = annotation.encode(cohort), annotation.encode(extension)
        if annotation.digest(cohort_bytes) != COHORT_INVENTORY_SHA256:
            raise SystemExit("the rebuilt cohort inventory differs from the registered one")
        (private / "cohort-inventory.jsonl").write_bytes(cohort_bytes)
        (private / "extension-inventory.jsonl").write_bytes(extension_bytes)
        gold, notes = gold_sets([("factrueval-reported-before", "factrueval-2016", "reported_before", 0),
                                 ("uner-ru-pud-test", "uner-ru-pud-test", None, 20)])
        sets = {"cohort": ai.document_rows(cohort), "extension": ai.document_rows(extension), **gold}
        final, links, passes, counts, _ = run(sets, roles)
        releases = {}
        for name, inventory, raw in (("cohort", cohort, cohort_bytes), ("extension", extension, extension_bytes)):
            if counts["incomplete_documents"].get(name):
                releases[name] = {"status": "rejected_incomplete", "documents": 0}
                continue
            release = b"".join(annotation.encode(ai.release_line(row, final[(name, k)], links[(name, k)],
                                                                 annotation.AI_FORMAT))
                               for k, row in enumerate(inventory["documents"]))
            documents = list(annotation.release_rows(release, annotation.AI_FORMAT))
            path = private / f"{name}-release.jsonl"
            path.write_bytes(release)
            by_family = defaultdict(Counter)
            for k, row in enumerate(inventory["documents"]):
                for m in final[(name, k)]:
                    by_family[row["domain"]][m[3]] += 1
            releases[name] = {
                "inventory_sha256": annotation.digest(raw), "release_sha256": annotation.digest(release),
                "release_bytes": len(release), "documents": len(documents),
                "source_groups": len({d.source_group for d in documents}),
                "segments": sum(len(d.segments) for d in documents),
                "characters": sum(len("\n".join(s.text for s in d.segments)) for d in documents),
                "mentions": {c: sum(1 for d in documents for m in d.mentions if m[3] == c) for c in ai.CATEGORIES},
                "person_entities": sum(len({m[4] for m in d.mentions if m[3] == "PERSON"}) for d in documents),
                "documents_without_mentions": sum(1 for d in documents if not d.mentions),
                "mentions_by_family": {f: dict(c) for f, c in sorted(by_family.items())},
                "private_file": f"private/{path.name}"}
        report.update({"sets": notes, "counts": counts, "releases": releases,
                       "quality_against_human": measured(sets, final, passes, roles),
                       "pairwise_agreement": pairwise(sets, passes, roles)})
    report["usage"] = usage
    if stage == "calibrate":
        report["training_gate_passed"] = ru_calibration_passed(report) if russian_cpu else kk_calibration_passed(report)
    report["environment"] = {"python": platform.python_version(), "platform": platform.platform(),
                             "seconds": round(time.time() - started, 1)}
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    log.close()
    commit()
    return report


class Servers:
    """One local vLLM OpenAI-compatible server at a time, on all visible GPUs (Kaggle profile)."""

    def __init__(self, specs, profile, port=8011, logs=Path("/tmp")):
        self.specs, self.profile, self.port, self.logs = specs, profile, port, logs
        self.model, self.process = None, None

    def __call__(self, model):
        if model != self.model:
            self.stop()
            self.start(model)
        return self.generate

    def start(self, model):
        from huggingface_hub import snapshot_download

        spec = self.specs[model]
        runtime = spec["runtime"][self.profile]
        path = snapshot_download(spec["repo"], revision=spec["revision"],
                                 ignore_patterns=spec["runtime"].get("ignore_patterns"))
        import torch

        gpus = torch.cuda.device_count()
        self.device = f"{gpus}x {torch.cuda.get_device_name(0)}"
        command = [sys.executable, "-m", "vllm.entrypoints.openai.api_server", "--model", path,
                   "--served-model-name", model, "--port", str(self.port), "--host", "127.0.0.1",
                   "--tensor-parallel-size", str(gpus), "--seed", "0", "--disable-log-requests",
                   "--max-model-len", str(runtime.get("max_model_len", 8192))]
        for flag, value in runtime.get("server_args", {}).items():
            command += [f"--{flag}"] if value is True else [f"--{flag}", str(value)]
        self.logs.mkdir(parents=True, exist_ok=True)
        self.log = open(self.logs / f"vllm-{model}.records", "a", encoding="utf-8")  # private, never fetched
        self.process = subprocess.Popen(command, stdout=self.log, stderr=subprocess.STDOUT,
                                        env={**os.environ, "VLLM_NO_USAGE_STATS": "1", "DO_NOT_TRACK": "1"})
        deadline = time.time() + 3600
        while time.time() < deadline:
            if self.process.poll() is not None:
                raise SystemExit(f"{model} server exited ({self.process.returncode})")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/health", timeout=5):
                    break
            except OSError:
                time.sleep(10)
        else:
            raise SystemExit(f"{model} server did not start")
        self.model, self.chat = model, spec["runtime"].get("chat_kwargs", {})

    def stop(self):
        if self.process is not None:
            self.process.terminate()
            try:
                self.process.wait(timeout=120)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
            self.log.close()
            self.process, self.model = None, None
            time.sleep(15)  # let the GPUs release their memory

    def generate(self, conversations, max_tokens, temperature, seed):
        def one(conversation):
            body = {"model": self.model, "messages": conversation, "max_tokens": max_tokens,
                    "temperature": temperature, "seed": seed}
            if self.chat:
                body["chat_template_kwargs"] = self.chat
            request = urllib.request.Request(f"http://127.0.0.1:{self.port}/v1/chat/completions",
                                             data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
            for attempt in range(3):
                try:
                    with urllib.request.urlopen(request, timeout=1800) as response:
                        return json.loads(response.read())["choices"][0]["message"]["content"] or ""
                except OSError:
                    if attempt == 2:
                        return ""
                    time.sleep(5)

        with ThreadPoolExecutor(32) as pool:
            return {"device": self.device, "texts": list(pool.map(one, conversations))}


def offline_engine(spec):
    os.environ["VLLM_NO_USAGE_STATS"] = "1"
    os.environ["VLLM_WORKER_MULTIPROC_METHOD"] = "spawn"
    import torch
    from huggingface_hub import snapshot_download
    from vllm import LLM

    if not torch.cuda.is_available():
        raise RuntimeError("GPU required")
    runtime = spec["runtime"]["kazakh"]
    engine_args = runtime.get("engine_args", {})
    if torch.cuda.device_count() >= 2:
        engine_args = runtime.get("dual_gpu_engine_args", engine_args)
    model_path = snapshot_download(spec["repo"], revision=spec["revision"],
                                   allow_patterns=["*.json", "*.safetensors", "*.model", "*.jinja", "*.txt"])
    kwargs = {"dtype": "half", "max_model_len": 4096, "gpu_memory_utilization": 0.90,
              "max_num_seqs": 16, "enforce_eager": True, "disable_log_stats": True}
    kwargs.update(engine_args)
    model = LLM(model=model_path, **kwargs)
    devices = kwargs.get("tensor_parallel_size", 1)
    return model, f"{devices}x {torch.cuda.get_device_name(0)}"


def _prepare_conversations(conversations, merge_system):
    if not merge_system:
        return conversations
    merged = []
    for conv in conversations:
        if len(conv) >= 2 and conv[0]["role"] == "system" and conv[1]["role"] == "user":
            merged.append([{"role": "user", "content": f"{conv[0]['content']}\n\n{conv[1]['content']}"}, *conv[2:]])
        else:
            merged.append(conv)
    return merged


_NER_LABEL_MAP = {"PERSON": "PERSON", "PER": "PERSON", "ORGANISATION": "ORGANIZATION", "ORGANIZATION": "ORGANIZATION",
                  "ORG": "ORGANIZATION", "MEDIA": "ORGANIZATION"}


def _parse_numbered_lines(conversation):
    import re
    user = conversation[-1]["content"]
    body = user.split("Lines:\n", 1)[1] if "Lines:\n" in user else user
    body = body.split("\n\nAlready annotated:", 1)[0]
    lines = []
    for line in body.splitlines():
        m = re.match(r"^\[(\d+)\] (.*)$", line)
        if m:
            lines.append((int(m.group(1)), m.group(2)))
    return lines


def _encode_ner_response(line_spans):
    """Format [(line_idx, text_str, start, end, category)] into the standard JSON extraction schema
    with exact 1-based occurrence numbers for repeated surfaces on a line."""
    entities = []
    for line_idx, seg, spans in line_spans:
        for s, e, cat in spans:
            span_text = seg[s:e]
            if not span_text.strip():
                continue
            spots = [(a, b) for a, b in ai.occurrences(seg, span_text) if seg[a:b] == span_text]
            occ = None
            if len(spots) > 1:
                for k, (a, b) in enumerate(spots, 1):
                    if a == s and b == e:
                        occ = k
                        break
            entry = {"line": line_idx, "text": span_text, "type": cat}
            if occ is not None:
                entry["occurrence"] = occ
            entities.append(entry)
    return json.dumps({"entities": entities}, ensure_ascii=False)


def _decode_iob_spans(seg, offsets, label_ids, id2label):
    spans = []
    cur_cat, cur_s, cur_e = None, None, None
    for (s, e), lid in zip(offsets, label_ids):
        if s == e:
            continue
        s, e = int(s), int(e)
        while s < e and seg[s].isspace():
            s += 1
        if s >= e:
            continue
        raw = id2label.get(int(lid), "O")
        if raw == "O" or "-" not in raw:
            if cur_cat is not None:
                spans.append((cur_s, cur_e, cur_cat))
                cur_cat = None
            continue
        prefix, tag = raw.split("-", 1)
        cat = _NER_LABEL_MAP.get(tag.upper())
        if cat is None:
            if cur_cat is not None:
                spans.append((cur_s, cur_e, cur_cat))
                cur_cat = None
            continue
        # Continuation subwords inside the same word (s <= cur_e) never split an entity even if tagged B-.
        same_word = cur_cat == cat and s <= cur_e
        if (prefix == "B" and not same_word) or cur_cat != cat:
            if cur_cat is not None:
                spans.append((cur_s, cur_e, cur_cat))
            cur_cat, cur_s, cur_e = cat, s, e
        else:
            cur_e = max(cur_e, e)
    if cur_cat is not None:
        spans.append((cur_s, cur_e, cur_cat))
    # Snap to word boundaries and trim punctuation so subwords never split a Kazakh token.
    snapped = []
    for s, e, cat in spans:
        while s > 0 and ai._word(seg[s - 1]) and ai._word(seg[s]):
            s -= 1
        while e < len(seg) and ai._word(seg[e]) and ai._word(seg[e - 1]):
            e += 1
        s, e = ai.trim(seg, s, e)
        if s < e:
            snapped.append((s, e, cat))
    return [(m[1], m[2], m[3]) for m in ai.flat([(0, s, e, c) for s, e, c in snapped])]


def _decode_word_iob(seg, word_matches, word_tags):
    spans = []
    cur_cat, cur_s, cur_e = None, None, None
    for m, raw in zip(word_matches, word_tags):
        if raw == "O" or "-" not in raw:
            if cur_cat is not None:
                spans.append((cur_s, cur_e, cur_cat))
                cur_cat = None
            continue
        prefix, tag = raw.split("-", 1)
        cat = _NER_LABEL_MAP.get(tag.upper())
        if cat is None:
            if cur_cat is not None:
                spans.append((cur_s, cur_e, cur_cat))
                cur_cat = None
            continue
        if prefix == "B" or cur_cat != cat:
            if cur_cat is not None:
                spans.append((cur_s, cur_e, cur_cat))
            cur_cat, cur_s, cur_e = cat, m.start(), m.end()
        else:
            cur_e = m.end()
    if cur_cat is not None:
        spans.append((cur_s, cur_e, cur_cat))
    snapped = []
    for s, e, cat in spans:
        s, e = ai.trim(seg, s, e)
        if s < e:
            snapped.append((s, e, cat))
    return [(m[1], m[2], m[3]) for m in ai.flat([(0, s, e, c) for s, e, c in snapped])]


def _hf_ner_worker(connection, spec, log_path):
    with log_path.open("ab") as log:
        os.dup2(log.fileno(), 1)
        os.dup2(log.fileno(), 2)
    try:
        import re
        import torch
        from huggingface_hub import snapshot_download
        from tokenizers.processors import Sequence, TemplateProcessing
        from transformers import AutoModelForTokenClassification, AutoTokenizer, PreTrainedTokenizerFast

        device_str = f"1x {torch.cuda.get_device_name(0)}" if torch.cuda.is_available() else "cpu"
        dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        model_path = snapshot_download(spec["repo"], revision=spec["revision"])
        model = AutoModelForTokenClassification.from_pretrained(model_path).to(dev)
        if dev.type == "cuda":
            model = model.half()
        model.eval()
        try:
            tokenizer = AutoTokenizer.from_pretrained(model_path, use_fast=True)
        except ValueError:
            tok_file = Path(model_path) / "tokenizer.json"
            if not tok_file.is_file():
                raise
            tok_cfg = {}
            cfg_file = Path(model_path) / "tokenizer_config.json"
            if cfg_file.is_file():
                tok_cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
            tokenizer = PreTrainedTokenizerFast(tokenizer_file=str(tok_file))
            for attr in ("cls_token", "sep_token", "pad_token", "unk_token", "mask_token"):
                val = tok_cfg.get(attr)
                if isinstance(val, dict):
                    val = val.get("content")
                if isinstance(val, str):
                    setattr(tokenizer, attr, val)
            for attr, candidates in (("cls_token", ("[CLS]", "<cls>", "<bos>", "<s>")),
                                     ("sep_token", ("[SEP]", "<sep>", "<eos>", "</s>")),
                                     ("pad_token", ("[PAD]", "<pad>")),
                                     ("unk_token", ("[UNK]", "<unk>"))):
                if getattr(tokenizer, f"{attr}_id", None) is None:
                    vocab = tokenizer.get_vocab()
                    for cand in candidates:
                        if cand in vocab:
                            setattr(tokenizer, attr, cand)
                            break
            if tokenizer.pad_token_id is None:
                pad_id = getattr(model.config, "pad_token_id", 0) or 0
                tokenizer.pad_token = tokenizer.convert_ids_to_tokens(pad_id) or tokenizer.eos_token or "[PAD]"
            if tokenizer.cls_token_id is not None and tokenizer.sep_token_id is not None:
                if not tokenizer("test")["input_ids"] or tokenizer("test")["input_ids"][0] != tokenizer.cls_token_id:
                    tpl = TemplateProcessing(
                        single=f"{tokenizer.cls_token} $A {tokenizer.sep_token}",
                        pair=f"{tokenizer.cls_token} $A {tokenizer.sep_token} $B:1 {tokenizer.sep_token}:1",
                        special_tokens=[(tokenizer.cls_token, tokenizer.cls_token_id),
                                        (tokenizer.sep_token, tokenizer.sep_token_id)],
                    )
                    existing = tokenizer._tokenizer.post_processor
                    tokenizer._tokenizer.post_processor = Sequence([existing, tpl]) if existing is not None else tpl
        id2label = {int(k): v for k, v in model.config.id2label.items()}
        max_len = min(getattr(model.config, "max_position_embeddings", 512) - 2, 510)
        word_split = bool(spec["runtime"].get("word_split"))
        word_re = re.compile(r"\S+")
    except Exception as error:
        connection.send((False, f"hf_ner startup raised {type(error).__name__}: {error}"))
        raise
    connection.send((True, device_str))
    while (request := connection.recv()) is not None:
        conversations, _max_tokens, _temperature, _seed = request
        parsed = [_parse_numbered_lines(c) for c in conversations]
        flat_items = [(ci, li, seg) for ci, lines in enumerate(parsed) for li, seg in lines]
        per_conv = defaultdict(list)
        batch_size = 64
        with torch.no_grad():
            for start in range(0, len(flat_items), batch_size):
                batch = flat_items[start:start + batch_size]
                if word_split:
                    matches_batch = [list(word_re.finditer(seg)) for _, _, seg in batch]
                    words_batch = [[m.group(0) for m in ms] or [""] for ms in matches_batch]
                    enc = tokenizer(words_batch, is_split_into_words=True, return_overflowing_tokens=True,
                                    truncation=True, max_length=max_len, stride=64, padding=True,
                                    return_tensors="pt")
                    overflow = enc.pop("overflow_to_sample_mapping").tolist()
                    word_id_lists = [enc.word_ids(w) for w in range(len(overflow))]
                    enc = {k: v.to(dev) for k, v in enc.items()}
                    preds = model(**enc).logits.argmax(dim=-1).cpu().tolist()
                    merged = defaultdict(list)
                    for win_idx, sample_idx in enumerate(overflow):
                        ci, li, seg = batch[sample_idx]
                        ms = matches_batch[sample_idx]
                        if not ms:
                            continue
                        wtags = ["O"] * len(ms)
                        seen = set()
                        for wid, pid in zip(word_id_lists[win_idx], preds[win_idx]):
                            if wid is not None and wid < len(ms) and wid not in seen:
                                seen.add(wid)
                                wtags[wid] = id2label.get(int(pid), "O")
                        merged[(ci, li, seg)].extend(_decode_word_iob(seg, ms, wtags))
                    for (ci, li, seg), spans in merged.items():
                        flat_spans = [(m[1], m[2], m[3]) for m in ai.flat([(0, s, e, c) for s, e, c in spans])]
                        per_conv[ci].append((li, seg, flat_spans))
                else:
                    texts = [seg for _, _, seg in batch]
                    enc = tokenizer(texts, return_offsets_mapping=True, return_overflowing_tokens=True,
                                    truncation=True, max_length=max_len, stride=64, padding=True,
                                    return_tensors="pt")
                    overflow = enc.pop("overflow_to_sample_mapping").tolist()
                    offsets = enc.pop("offset_mapping").tolist()
                    enc = {k: v.to(dev) for k, v in enc.items()}
                    preds = model(**enc).logits.argmax(dim=-1).cpu().tolist()
                    merged = defaultdict(list)
                    for win_idx, sample_idx in enumerate(overflow):
                        ci, li, seg = batch[sample_idx]
                        merged[(ci, li, seg)].extend(_decode_iob_spans(seg, offsets[win_idx], preds[win_idx], id2label))
                    for (ci, li, seg), spans in merged.items():
                        flat_spans = [(m[1], m[2], m[3]) for m in ai.flat([(0, s, e, c) for s, e, c in spans])]
                        per_conv[ci].append((li, seg, flat_spans))
        connection.send([_encode_ner_response(sorted(per_conv[ci])) for ci in range(len(conversations))])


def _llama_cpp_worker(connection, spec, log_path):
    with log_path.open("ab") as log:
        os.dup2(log.fileno(), 1)
        os.dup2(log.fileno(), 2)
    try:
        from huggingface_hub import hf_hub_download
        from llama_cpp import Llama

        gguf_file = spec["runtime"]["gguf_file"]
        model_path = hf_hub_download(spec["repo"], filename=gguf_file, revision=spec["revision"])
        threads = max(1, os.cpu_count() or 4)
        n_gpu_layers = int(spec["runtime"].get("gpu_layers", 0))
        llm = Llama(model_path=model_path, n_ctx=4096, n_threads=threads, n_batch=512,
                    n_gpu_layers=n_gpu_layers, verbose=False)
        device_str = f"gpu (n_gpu_layers={n_gpu_layers})" if n_gpu_layers else f"cpu ({threads} threads)"
    except Exception as error:
        connection.send((False, f"llama_cpp startup raised {type(error).__name__}: {error}"))
        raise
    no_think = bool(spec["runtime"].get("no_think"))
    connection.send((True, device_str))
    while (request := connection.recv()) is not None:
        conversations, max_tokens, temperature, seed = request
        out = []
        for conv in conversations:
            msgs = [dict(m) for m in conv]
            if no_think and msgs and msgs[-1]["role"] == "user":
                msgs[-1]["content"] = msgs[-1]["content"] + " /no_think"
            resp = llm.create_chat_completion(messages=msgs, max_tokens=max_tokens,
                                              temperature=temperature, seed=seed,
                                              response_format={"type": "json_object"})
            choice = resp["choices"][0]
            out.append((choice["message"].get("content") or "") if choice.get("finish_reason") == "stop" else "")
        connection.send(out)


def _hf_bnb_worker(connection, spec, log_path):
    with log_path.open("ab") as log:
        os.dup2(log.fileno(), 1)
        os.dup2(log.fileno(), 2)
    try:
        import torch
        from huggingface_hub import snapshot_download
        from transformers import AutoModelForCausalLM, AutoTokenizer

        model_path = snapshot_download(spec["repo"], revision=spec["revision"])
        tokenizer = AutoTokenizer.from_pretrained(model_path, padding_side="left")
        if tokenizer.pad_token_id is None:
            tokenizer.pad_token = tokenizer.eos_token
        model = AutoModelForCausalLM.from_pretrained(
            model_path, device_map="auto", torch_dtype=torch.float16,
        )
        model.eval()
        device_str = f"1x {torch.cuda.get_device_name(0)}" if torch.cuda.is_available() else "cpu"
        batch_size = int(spec["runtime"].get("russian-gpu", {}).get("batch_size", 4))
    except Exception as error:
        connection.send((False, f"hf_bnb startup raised {type(error).__name__}: {error}"))
        raise
    connection.send((True, device_str))
    while (request := connection.recv()) is not None:
        conversations, max_tokens, temperature, seed = request
        torch.manual_seed(seed)
        prompts = [tokenizer.apply_chat_template(c, tokenize=False, add_generation_prompt=True)
                   for c in conversations]
        out = []
        with torch.no_grad():
            for start in range(0, len(prompts), batch_size):
                batch_prompts = prompts[start:start + batch_size]
                enc = tokenizer(batch_prompts, return_tensors="pt", padding=True, truncation=True, max_length=3072)
                enc = {k: v.to(model.device) for k, v in enc.items()}
                in_len = enc["input_ids"].shape[1]
                gen_kwargs = {"max_new_tokens": min(int(max_tokens), 768), "pad_token_id": tokenizer.pad_token_id}
                if temperature and temperature > 0:
                    gen_kwargs.update({"do_sample": True, "temperature": float(temperature)})
                else:
                    gen_kwargs["do_sample"] = False
                ids = model.generate(**enc, **gen_kwargs)
                for row in ids:
                    out.append(tokenizer.decode(row[in_len:], skip_special_tokens=True).strip())
        connection.send(out)


_GLINER_LABELS = [
    "person",
    "organization", "company", "government agency", "bank", "university", "political party", "media outlet",
    "country", "city", "location", "job title", "law",
]
_GLINER_MAP = {
    "person": "PERSON",
    "organization": "ORGANIZATION",
    "company": "ORGANIZATION",
    "government agency": "ORGANIZATION",
    "bank": "ORGANIZATION",
    "university": "ORGANIZATION",
    "political party": "ORGANIZATION",
    "media outlet": "ORGANIZATION",
}


def _gliner_worker(connection, spec, log_path):
    with log_path.open("ab") as log:
        os.dup2(log.fileno(), 1)
        os.dup2(log.fileno(), 2)
    try:
        import torch
        from gliner import GLiNER
        from huggingface_hub import snapshot_download

        device_str = f"1x {torch.cuda.get_device_name(0)}" if torch.cuda.is_available() else "cpu"
        dev = "cuda" if torch.cuda.is_available() else "cpu"
        model_path = snapshot_download(spec["repo"], revision=spec["revision"])
        model = GLiNER.from_pretrained(model_path).to(dev)
        model.eval()
        threshold = float(spec["runtime"].get("gliner_threshold", 0.45))
    except Exception as error:
        connection.send((False, f"gliner startup raised {type(error).__name__}: {error}"))
        raise
    connection.send((True, device_str))
    while (request := connection.recv()) is not None:
        conversations, _max_tokens, _temperature, _seed = request
        parsed = [_parse_numbered_lines(c) for c in conversations]
        flat_items = [(ci, li, seg) for ci, lines in enumerate(parsed) for li, seg in lines]
        per_conv = defaultdict(list)
        batch_size = 32
        with torch.no_grad():
            for start in range(0, len(flat_items), batch_size):
                batch = flat_items[start:start + batch_size]
                texts = [seg for _, _, seg in batch]
                preds = model.batch_predict_entities(texts, _GLINER_LABELS, threshold=threshold, flat_ner=True)
                for (ci, li, seg), ents in zip(batch, preds):
                    snapped = []
                    for ent in ents:
                        cat = _GLINER_MAP.get(str(ent.get("label", "")).lower())
                        if cat is None:
                            continue
                        s, e = int(ent["start"]), int(ent["end"])
                        while s > 0 and ai._word(seg[s - 1]) and ai._word(seg[s]):
                            s -= 1
                        while e < len(seg) and ai._word(seg[e]) and ai._word(seg[e - 1]):
                            e += 1
                        s, e = ai.trim(seg, s, e)
                        if s < e:
                            snapped.append((s, e, cat))
                    flat_spans = [(m[1], m[2], m[3]) for m in ai.flat([(0, s, e, c) for s, e, c in snapped])]
                    per_conv[ci].append((li, seg, flat_spans))
        connection.send([_encode_ner_response(sorted(per_conv[ci])) for ci in range(len(conversations))])


def offline_worker(connection, spec, log_path):
    backend = spec["runtime"].get("backend")
    if backend == "hf_ner":
        return _hf_ner_worker(connection, spec, log_path)
    if backend == "gliner":
        return _gliner_worker(connection, spec, log_path)
    if backend == "llama_cpp":
        return _llama_cpp_worker(connection, spec, log_path)
    if backend == "hf_bnb":
        return _hf_bnb_worker(connection, spec, log_path)
    with log_path.open("ab") as log:
        os.dup2(log.fileno(), 1)
        os.dup2(log.fileno(), 2)
    try:
        model, device = offline_engine(spec)
    except Exception as error:
        connection.send((False, f"model startup raised {type(error).__name__}: {error}"))
        raise
    from vllm import SamplingParams

    merge_system = bool(spec["runtime"].get("merge_system"))
    connection.send((True, device))
    while (request := connection.recv()) is not None:
        conversations, max_tokens, temperature, seed = request
        prepared = _prepare_conversations(conversations, merge_system)
        outputs = model.chat(prepared, SamplingParams(max_tokens=max_tokens, temperature=temperature, seed=seed),
                             chat_template_kwargs=spec["runtime"].get("chat_kwargs"), use_tqdm=False)
        connection.send([item.outputs[0].text if item.outputs[0].finish_reason == "stop" else "" for item in outputs])


class OfflineModels:
    """One model subprocess at a time so switching releases the GPU allocation."""

    def __init__(self, specs, logs):
        import torch

        self.specs = specs
        self.logs = logs
        self.logs.mkdir(parents=True, exist_ok=True)
        self.model = self.process = self.connection = None
        from importlib.metadata import PackageNotFoundError
        pkgs = {}
        for name in ("torch", "vllm", "transformers", "bitsandbytes", "llama-cpp-python"):
            try:
                pkgs[name] = version(name)
            except PackageNotFoundError:
                pass
        self.environment = {
            "visible_gpus": [torch.cuda.get_device_name(i) for i in range(torch.cuda.device_count())],
            "cuda": torch.version.cuda,
            "packages": pkgs,
        }

    def __call__(self, model):
        if model != self.model:
            self.stop()
            context = multiprocessing.get_context("spawn")
            self.connection, child = context.Pipe()
            self.process = context.Process(target=offline_worker,
                                           args=(child, self.specs[model], self.logs / f"{model}.records"))
            self.process.start()
            child.close()
            self.model = model
            ready, detail = self.receive()
            if not ready:
                raise SystemExit(f"{model}: {detail}")
            self.device = detail
        return self.generate

    def receive(self):
        if not self.connection.poll(1500):
            raise SystemExit(f"{self.model}: inference timed out")
        try:
            return self.connection.recv()
        except EOFError:
            raise SystemExit(f"{self.model}: inference process exited") from None

    def generate(self, conversations, max_tokens, temperature, seed):
        self.connection.send((conversations, max_tokens, temperature, seed))
        return {"device": self.device, "texts": self.receive()}

    def stop(self):
        if self.process is None:
            return
        if self.process.is_alive():
            try:
                self.connection.send(None)
            except (BrokenPipeError, EOFError):
                pass
            self.process.join(20)
            if self.process.is_alive():
                self.process.terminate()
                self.process.join()
        self.connection.close()
        self.process.close()
        self.model = self.process = self.connection = None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("stage", choices=("smoke", "screen", "pilot", "annotate", "calibrate", "legal", "ru-corpus", "full"),
                        help="full: pilot, frozen role selection, then Russian annotation or Kazakh calibration")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--profile", choices=ROLES, default="kaggle")
    parser.add_argument("--model", help="single-model Kazakh smoke or screen")
    parser.add_argument("--encoders-only", action="store_true", help="screen only hf_ner/gliner encoders")
    parser.add_argument("--legal-acts", type=int, default=0, help="maximum acts after passing Kazakh calibration")
    parser.add_argument("--ru-sources", default="", help="comma-separated Russian training dataset IDs for stage=ru-corpus")
    parser.add_argument("--ru-limit", type=int, default=0, help="maximum Russian sentences for stage=ru-corpus")
    parser.add_argument("--ru-offset", type=int, default=0, help="per-source sentence offset for sharded stage=ru-corpus")
    parser.add_argument("--calibration", type=Path, help="passed calibrate report.json for stage=legal or stage=ru-corpus")
    parser.add_argument("--cache", type=Path, default=Path("/kaggle/working/private-cache"))
    parser.add_argument("--data-cache", type=Path, default=Path("/kaggle/temp/datasets"))
    parser.add_argument("--shards", type=Path)
    parser.add_argument("--selection", type=Path)
    parser.add_argument("--resume", nargs="*", default=[], type=Path,
                        help="cache folders of earlier runs to copy into --cache first")
    args = parser.parse_args()
    specs = registry_specs(args.profile)
    is_kk = args.profile in {"kazakh", "kazakh-cpu"}
    is_ru_cpu = args.profile in {"russian-cpu", "russian-gpu", "russian-cpu-v2"}
    is_offline = is_kk or is_ru_cpu
    if args.model:
        if not is_offline or args.stage not in {"smoke", "screen"}:
            parser.error("--model applies only to offline smoke and screen")
        if args.model not in specs:
            parser.error(f"unknown model for profile {args.profile}: {args.model}")
        specs = {args.model: specs[args.model]}
    if args.encoders_only:
        specs = {k: v for k, v in specs.items() if v.get("runtime", {}).get("backend") in {"hf_ner", "gliner"}}
    if is_kk and args.stage == "annotate":
        parser.error("Run fresh Kazakh calibration before annotating legal texts.")
    if args.profile == "kaggle" and args.stage in {"screen", "calibrate", "ru-corpus"}:
        parser.error("Screen, calibration, and ru-corpus are available for offline profiles.")
    if args.legal_acts and (args.stage not in {"full", "legal"} or not is_kk or args.legal_acts < 1):
        parser.error("--legal-acts requires the Kazakh full or legal workflow")
    if args.stage == "legal" and (not is_kk or not args.calibration or args.legal_acts < 1):
        parser.error("stage=legal requires a Kazakh profile, --calibration, and --legal-acts >= 1")
    ru_sources = [s.strip() for s in args.ru_sources.split(",") if s.strip()]
    if args.stage == "ru-corpus" and (not is_ru_cpu or not args.calibration or not ru_sources or args.ru_limit < 1):
        parser.error("stage=ru-corpus requires --profile russian-cpu, --calibration, --ru-sources, and --ru-limit >= 1")
    for folder in args.resume:
        if folder.is_dir():
            subprocess.run(["cp", "-rn", f"{folder}/.", str(args.cache)], check=True) if args.cache.exists() else \
                subprocess.run(["cp", "-r", str(folder), str(args.cache)], check=True)
    args.cache.mkdir(parents=True, exist_ok=True)
    servers = (OfflineModels(specs, args.out / "engine-logs") if is_offline else
               Servers(specs, args.profile, logs=args.out / "server-logs"))
    try:
        if args.stage != "full":
            cal = json.loads(args.calibration.read_text(encoding="utf-8")) if args.calibration else None
            execute(args.stage, args.out, specs, ROLES[args.profile], servers, cache=args.cache,
                    data_cache=args.data_cache, shards=args.shards, selection=args.selection, profile=args.profile,
                    legal_acts=args.legal_acts, calibration=cal,
                    ru_sources=ru_sources, ru_limit=args.ru_limit, ru_offset=args.ru_offset)
        else:
            pilot = execute("pilot", args.out / "pilot", specs, ROLES[args.profile], servers, cache=args.cache,
                            data_cache=args.data_cache, profile=args.profile)
            roles = choose_roles(pilot, specs)
            (args.out / "roles.json").write_text(json.dumps(roles, indent=1) + "\n", encoding="utf-8")
            stage = "calibrate" if args.profile == "kazakh" else "annotate"
            active = {key: roles[key] for key in ("extractors", "adjudicator", "verifier")}
            calibration = execute(stage, args.out / stage, specs, active,
                    servers, cache=args.cache, data_cache=args.data_cache, shards=args.shards,
                    selection=args.selection, profile=args.profile)
            if args.legal_acts:
                execute("legal", args.out / "legal", specs, active, servers, cache=args.cache,
                        data_cache=args.data_cache, profile=args.profile, legal_acts=args.legal_acts,
                        calibration=calibration)
    finally:
        servers.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
