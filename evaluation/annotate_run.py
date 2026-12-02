"""Runtime-neutral driver of the AI-assisted annotation workflow (evaluation/ai_annotation.py, QR-15).

    python evaluation/annotate_run.py smoke|pilot|annotate --out DIR --profile kaggle [--shards DIR]
        [--selection FILE] [--cache DIR] [--source DIR ...]

`evaluation/modal_annotate.py` calls `execute` with remote Modal GPU classes. On Kaggle the same
`execute` runs with `Servers`: one local vLLM OpenAI-compatible server per model, started on demand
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
import os
import platform
import subprocess
import sys
import time
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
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
    "modal": {"extractors": ["gpt-oss-120b", "qwen3-32b", "qwen3-235b-a22b-instruct-2507-fp8"],
              "adjudicator": "qwen3-235b-a22b-instruct-2507-fp8", "verifier": "gpt-oss-120b"},
    "kaggle": {"extractors": ["mistral-nemo-12b", "qwen3-14b-awq", "qwen3-32b-awq"],
               "adjudicator": "qwen3-32b-awq", "verifier": "mistral-nemo-12b"},
}


def choose_roles(pilot, specs):
    """Roles fixed by rule from a pilot report, before any target corpus is labelled: every model
    extracts; the adjudicator is the model with the highest mean single-annotator overlap F1 over both
    categories and both FactRuEval parts; the verifier is the best model of another repository owner
    (family), or the runner-up when all share one."""
    def mean(model):
        values = [result["single_annotators"][model][category]["overlap"]["f1"] or 0.0
                  for result in pilot["quality_against_human"].values() for category in ai.CATEGORIES]
        return sum(values) / len(values)

    ranked = sorted(specs, key=lambda model: (-mean(model), model))
    family = specs[ranked[0]]["repo"].split("/")[0]
    others = [model for model in ranked[1:] if specs[model]["repo"].split("/")[0] != family] or ranked[1:]
    return {"extractors": sorted(specs), "adjudicator": ranked[0], "verifier": others[0],
            "rule": "adjudicator: best mean single overlap F1 on the pilot; verifier: best of another family",
            "pilot_mean_overlap_f1": {model: round(mean(model), 4) for model in ranked}}


def registry_specs(profile):
    models = json.loads((ROOT / "evaluation" / "models.json").read_text(encoding="utf-8"))
    return {entry["id"]: entry for entry in models["annotation_models"] if profile in entry["runtime"]["profiles"]}


def execute(stage, out, specs, roles, backend, *, cache, data_cache, shards=None, selection=None, commit=lambda: None):
    """Run one stage; returns the aggregate report. `backend(model)` returns a callable
    (conversations, max_tokens, temperature, seed) -> {"device", "texts"}."""
    private = out / "private"
    private.mkdir(parents=True, exist_ok=False)
    started = time.time()
    usage = {}
    log = (out / "run.log").open("w", encoding="utf-8")

    def note(message):
        line = f"{time.time() - started:8.1f}s {message}"
        log.write(line + "\n")
        log.flush()
        print(line, flush=True)  # counts only

    def cached(model, conversation, max_tokens, temperature, seed):
        digest = hashlib.sha256(json.dumps([specs[model]["revision"], conversation, max_tokens, temperature, seed],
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
                for start in range(0, len(missing), 256):
                    batch = missing[start:start + 256]
                    answer = call([conversations[i] for i in batch], max_tokens, temperature, seed)
                    usage.setdefault(model, {"calls": 0, "seconds": 0.0})["device"] = answer["device"]
                    for i, text in zip(batch, answer["texts"]):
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
                          ai.entities(value, with_line) if value is not None else None)
                if parsed is None:
                    still.append(i)
                else:
                    results[i] = parsed
            note(f"{model} {key} attempt {attempt}: {len(pending) - len(still)}/{len(pending)} parsed, "
                 f"{len(pending) - len(missing)} cached")
            pending = still
        return results, len(pending)

    def run(sets, roles):
        docs = [(name, k) for name, documents in sets.items() for k in range(len(documents))]
        doc = {key: sets[key[0]][key[1]] for key in docs}
        tasks = [(key, indices) for key in docs for indices in ai.chunks(doc[key])]
        counts = {"chunks": len(tasks), "segments": sum(len(doc[k]["segments"]) for k in docs)}
        passes = {}
        for model in roles["extractors"]:
            responses, failed = generate(model, [ai.extract_prompt(doc[k], idx) for k, idx in tasks],
                                         "entities", with_line=True)
            c = Counter()
            found = {key: set() for key in docs}
            for (key, indices), response in zip(tasks, responses):
                if response is not None:
                    found[key] |= ai.map_entities(doc[key], indices, response, c)
            passes[model] = {key: set(ai.flat(found[key])) for key in docs}
            counts[f"extract:{model}"] = {"failed_chunks": failed, **dict(c),
                                          "mentions": sum(len(v) for v in passes[model].values())}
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

        def adjudicate(items, label):
            prompts = []
            for key, cluster in items:
                i, s, e = ai.cluster_region(cluster)
                line = doc[key]["segments"][i]
                prompts.append(ai.adjudicate_prompt(doc[key], i, s, e, sorted({(line[m[1]:m[2]], m[3])
                                                                               for m in cluster})))
            responses, failed = generate(roles["adjudicator"], prompts, "entities", with_line=False)
            outcome, kinds = Counter({"unresolved": failed}), defaultdict(Counter)
            for (key, cluster), response in zip(items, responses):
                kind = ai.disagreement(doc[key]["segments"][cluster[0][0]], cluster)
                if response is None:
                    kinds[kind]["unresolved"] += 1
                    continue
                result = ai.resolve(doc[key], ai.cluster_region(cluster), response, accepted[key])
                accepted[key] |= result
                candidates = set(cluster)
                decision = ("rejected_all" if not result else "kept_option" if result <= candidates
                            else "corrected" if not result & candidates else "kept_and_corrected")
                outcome[decision] += 1
                kinds[kind][decision] += 1
            counts[label] = {**dict(outcome), "by_kind": {k: dict(v) for k, v in sorted(kinds.items())}}

        adjudicate(clusters, "adjudication")
        repeats = [(key, cluster) for key in docs for cluster in ai.unlabeled_repeats(doc[key], accepted[key])]
        counts["repeat_candidates"] = len(repeats)
        adjudicate(repeats, "repeat_adjudication")
        reviews, failed = generate(roles["adjudicator"],
                                   [ai.review_prompt(doc[k], idx, accepted[k]) for k, idx in tasks],
                                   "entities", with_line=True)
        c = Counter({"failed_chunks": failed})
        proposals = []
        for (key, indices), response in zip(tasks, reviews):
            for m in ai.flat(ai.map_entities(doc[key], indices, response or [], c)):
                if not any(a[0] == m[0] and a[1] < m[2] and m[1] < a[2] for a in accepted[key]):
                    proposals.append((key, [m]))
        prompts = [ai.adjudicate_prompt(doc[k], *ai.cluster_region(cl), [(doc[k]["segments"][cl[0][0]][
            cl[0][1]:cl[0][2]], cl[0][3])]) for k, cl in proposals]
        verdicts, failed = generate(roles["verifier"], prompts, "entities", with_line=False)
        c.update({"proposed": len(proposals), "verifier_unresolved": failed})
        for (key, cluster), response in zip(proposals, verdicts):
            if response is None:
                continue
            result = {m for m in ai.resolve(doc[key], ai.cluster_region(cluster), response, accepted[key])
                      if m[3] == cluster[0][3]}
            c["confirmed" if result else "rejected"] += 1
            accepted[key] |= result
        counts["omission_review"] = dict(c)
        final = {key: ai.flat(accepted[key]) for key in docs}
        link_items = []
        for key in docs:
            surfaces = sorted({doc[key]["segments"][m[0]][m[1]:m[2]] for m in final[key] if m[3] == "PERSON"})
            if len(surfaces) > 1:
                link_items.append((key, surfaces))
        responses, failed = generate(roles["adjudicator"], [ai.link_prompt(s) for _, s in link_items], "groups",
                                     count=[len(s) for _, s in link_items])
        counts["linking"] = {"documents": len(link_items), "unresolved": failed}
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
        (private / "annotations.records").write_text(json.dumps({
            "passes": {m: {f"{k[0]}|{k[1]}": sorted(v) for k, v in per.items()} for m, per in passes.items()},
            "final": {f"{k[0]}|{k[1]}": sorted(v) for k, v in final.items()},
            "links": {f"{k[0]}|{k[1]}": [[*span, n] for span, n in sorted(v.items())] for k, v in links.items()}},
            ensure_ascii=False), encoding="utf-8")
        commit()
        return final, links, passes, counts

    def gold_sets(names):
        import real_data

        datasets = {item["id"]: item for item in real_data.load_registry()["datasets"]}
        sets, notes = {}, {}
        for name, dataset, part, pack in names:
            item = datasets[dataset]
            data = real_data.fetch(item, data_cache)
            samples = real_data.dataset_samples(item, data, part if item.get("split") else None)
            documents, crossing = ai.gold_documents(name, samples, item["labels"])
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
                result[name] = {"workflow": ai.score(gold, keyed(name, final)),
                                "single_annotators": {m: ai.score(gold, keyed(name, passes[m]))
                                                      for m in roles["extractors"]}}
        return result

    def pairwise(sets, passes, roles):
        models = roles["extractors"]
        return {name: {f"{models[a]}|{models[b]}": ai.agreement(keyed(name, passes[models[a]]),
                                                                 keyed(name, passes[models[b]]))
                       for a in range(len(models)) for b in range(a + 1, len(models))} for name in sets}

    every = {**roles, "extractors": sorted(specs)}
    used = sorted(specs) if stage in {"smoke", "pilot"} else sorted(
        set(roles["extractors"]) | {roles["adjudicator"], roles["verifier"]})
    report = {"stage": stage, "protocol": ai.PROTOCOL, "roles": every if stage != "annotate" else roles,
              "guidelines_sha256": hashlib.sha256(ai.GUIDELINES.encode()).hexdigest(),
              "models": {m: {k: specs[m][k] for k in ("repo", "revision", "licence")} for m in used}}
    if stage == "smoke":
        line = {"segments": ["Директор ООО «Звезда» Петров О.И. направил письмо в Министерство финансов."]}
        report["smoke"] = {}
        for model in used:
            responses, failed = generate(model, [ai.extract_prompt(line, [0])], "entities", with_line=True)
            report["smoke"][model] = {"failed": failed, "entities": len(responses[0] or [])}
    elif stage == "pilot":
        sets, notes = gold_sets([("factrueval-development", "factrueval-2016", "development", 0),
                                 ("factrueval-training", "factrueval-2016", "training", 0)])
        final, links, passes, counts = run(sets, every)
        report.update({"sets": notes, "counts": counts, "quality_against_human": measured(sets, final, passes, every),
                       "pairwise_agreement": pairwise(sets, passes, every)})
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
        final, links, passes, counts = run(sets, roles)
        releases = {}
        for name, inventory, raw in (("cohort", cohort, cohort_bytes), ("extension", extension, extension_bytes)):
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


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("stage", choices=("smoke", "pilot", "annotate", "full"),
                        help="full: pilot, roles by choose_roles, then annotate in one runtime session")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--profile", choices=("kaggle",), default="kaggle")
    parser.add_argument("--cache", type=Path, default=Path("/kaggle/working/private-cache"))
    parser.add_argument("--data-cache", type=Path, default=Path("/kaggle/temp/datasets"))
    parser.add_argument("--shards", type=Path)
    parser.add_argument("--selection", type=Path)
    parser.add_argument("--resume", nargs="*", default=[], type=Path,
                        help="cache folders of earlier runs to copy into --cache first")
    args = parser.parse_args()
    specs = registry_specs(args.profile)
    for folder in args.resume:
        if folder.is_dir():
            subprocess.run(["cp", "-rn", f"{folder}/.", str(args.cache)], check=True) if args.cache.exists() else \
                subprocess.run(["cp", "-r", str(folder), str(args.cache)], check=True)
    args.cache.mkdir(parents=True, exist_ok=True)
    servers = Servers(specs, args.profile, logs=args.out / "server-logs")
    try:
        if args.stage != "full":
            execute(args.stage, args.out, specs, ROLES[args.profile], servers, cache=args.cache,
                    data_cache=args.data_cache, shards=args.shards, selection=args.selection)
        else:
            pilot = execute("pilot", args.out / "pilot", specs, ROLES[args.profile], servers, cache=args.cache,
                            data_cache=args.data_cache)
            roles = choose_roles(pilot, specs)
            (args.out / "roles.json").write_text(json.dumps(roles, indent=1) + "\n", encoding="utf-8")
            execute("annotate", args.out / "annotate", specs, {k: roles[k] for k in ("extractors", "adjudicator",
                                                                                      "verifier")},
                    servers, cache=args.cache, data_cache=args.data_cache, shards=args.shards,
                    selection=args.selection)
    finally:
        servers.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
