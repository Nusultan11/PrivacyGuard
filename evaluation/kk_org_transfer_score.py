"""Score V13 artifacts through the mixed application pipeline using development evidence."""

import argparse
import json
import platform
import re
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from pathlib import Path

import numpy as np

import annotation
import provenance
import real_data
from doc_quality import _build_document_ir, _load_documents, evaluate_cohort
from kk_org_fusion import AI, ORG, application, gold, measure, overlap
from kk_org_transfer import CORPUS
from privacyguard.detection import Detector
from privacyguard.detection_ner import (
    KAZAKH_LETTERS, LABELS, MODEL_LABELS, MODEL_SCOPE, NerModel, OnnxNerModel, RoutedNerModel, glue_view, model_digest,
    packaged_model, view_offsets,
)
from privacyguard.ingestion import analyze_document
from privacyguard.linking import _same_org_word
from privacyguard.policies import Action, PolicyEngine, Profile


E1 = "kaznerd-valid"
R2 = "kk-fresh-dev-r2-20261217"
REGRESSION = {"factrueval-2016", "uner-en-ewt-dev"}
ORG_TAGS = {LABELS.index("B-ORGANIZATION"), LABELS.index("I-ORGANIZATION")}


def read_release(path, item):
    data = path.read_bytes()
    if annotation.digest(data) != item["sha256"]:
        raise ValueError(f"unexpected digest for {item['id']}")
    return data


def development(directory, data):
    _, digest = provenance.require_corpus_integrity(
        directory, allow_research=False, require_fresh=True, require_files=("development.jsonl",))
    if digest != CORPUS:
        raise ValueError("unexpected V12 refreshed corpus")
    domains = defaultdict(set)
    uncertain = set()
    for doc in annotation.release_rows(data, annotation.AI_FORMAT):
        for segment in doc.segments:
            for text in segment.text.split("\n"):
                domains[text].add(doc.domain)
        for index, _, _ in doc.uncertain:
            uncertain.update(doc.segments[index].text.split("\n"))
    groups = defaultdict(list)
    lines = []
    with (directory / "development.jsonl").open(encoding="utf-8") as stream:
        for row in map(json.loads, stream):
            dataset, text = row["dataset"], row["text"]
            if row.get("unknown") or row["annotation"]["coverage"] != "complete":
                continue
            if dataset == AI and (not row["annotation"].get("ai_verified") or text in uncertain
                                  or len(domains[text]) != 1):
                continue
            if dataset not in (AI, E1) and dataset not in REGRESSION:
                continue
            groups[dataset].append(len(lines))
            if dataset == AI:
                groups[next(iter(domains[text]))].append(len(lines))
            if (dataset in {AI, E1} and not KAZAKH_LETTERS.isdisjoint(text)
                    and any(char.isascii() and char.isalpha() for char in text)):
                groups["kk-with-latin"].append(len(lines))
            lines.append(row)
    if not {AI, E1, *REGRESSION} <= groups.keys():
        raise ValueError("missing eligible development cohort")
    return lines, groups


def token_winners(model, text):
    """Raw winning BIO tags on original offsets, before span decoding."""
    line, origin = glue_view(text)
    encoded = model._tokenizer.encode(line)
    winners = []
    for window in (encoded, *encoded.overflowing):
        ids = np.asarray([window.ids], dtype=np.int64)
        feed = {"input_ids": ids, "attention_mask": np.ones_like(ids)}
        if "token_type_ids" in model._inputs:
            feed["token_type_ids"] = np.zeros_like(ids)
        logits = model._session.run(["logits"], feed)[0][0]
        for (start, end), special, tag in zip(
                window.offsets, window.special_tokens_mask, logits.argmax(axis=-1), strict=True):
            if start < end and not special:
                winners.append((*view_offsets(origin, start, end), int(tag)))
    return winners


def diagnostics(model, rows, findings, raw, baseline):
    counts = Counter()
    for row, pred, spans, before in zip(rows, findings, raw, baseline, strict=True):
        text = row["text"]
        current = [(a, b) for a, b, category in pred if category == ORG]
        previous = [(a, b) for a, b, category in before if category == ORG]
        winners = None
        for a, b in gold(row):
            match = (a, b)
            covered = any(s <= a and b <= e for s, e in current)
            missing = not overlap(match, current)
            was_missing = not overlap(match, previous)
            counts["complete_misses"] += missing
            counts["partial_misses"] += not missing and not covered
            counts["prior_complete_misses_now_fully_covered"] += was_missing and covered
            counts["prior_complete_misses_now_partial"] += was_missing and not missing and not covered
            counts["new_complete_misses"] += not was_missing and missing
            words = text[a:b].split()
            if len(words) >= 4:
                counts["long_gold"] += 1
                counts["long_fully_covered"] += covered
            if words and words[0].isupper() and len(words[0]) >= 2:
                counts["uppercase_initial_word_gold"] += 1
                counts["uppercase_initial_word_fully_covered"] += covered
            if not missing:
                continue
            proposals = [p for p in spans if p[2] == ORG and overlap(match, [p[:2]])]
            if not model.applies_to(text):
                counts["miss_out_of_scope"] += 1
            elif any(p[3] >= .70 for p in proposals):
                counts["miss_after_accepted_proposal"] += 1
            elif proposals:
                counts["miss_below_confidence"] += 1
            else:
                if winners is None:
                    winners = token_winners(model, text)
                tags = {tag for s, e, tag in winners if overlap(match, [(s, e)])}
                if tags & ORG_TAGS:
                    counts["miss_between_winning_token_and_decoded_proposal"] += 1
                elif not tags:
                    counts["miss_without_token_offsets"] += 1
                elif tags == {0}:
                    counts["miss_all_tokens_outside"] += 1
                else:
                    counts["miss_other_label_wins"] += 1
        expected = gold(row)
        locations = gold(row, "LOCATION") if row["annotation"].get("human_verified") else []
        for a, b in current:
            if not overlap((a, b), expected):
                counts["unmatched_organization"] += 1
                counts["unmatched_over_human_location"] += overlap((a, b), locations)
    return dict(sorted(counts.items()))


def variant_coverage(item, data, engine):
    """Measure suffix-like pairs inside annotated R2 identities as a morphology proxy."""
    docs, _ = _load_documents(item, data)
    counts = Counter(documents=0, gold=0, fully_covered=0, complete_misses=0)
    for index, doc in enumerate(docs):
        identities = defaultdict(list)
        for segment, mentions in doc["spans_by_seg"].items():
            for start, end, category, entity_id in mentions:
                if category == ORG and entity_id:
                    surface = doc["segments"][segment][start:end]
                    words = re.findall(r"[^\W_]+", surface.casefold())
                    identities[entity_id].append((segment, start, end, words))
        selected = set()
        for group in identities.values():
            for a, b in combinations(group, 2):
                left, right = a[3], b[3]
                if len(left) == len(right) and left != right and all(
                        x == y or _same_org_word(x, y) for x, y in zip(left, right, strict=True)):
                    selected.update((a[:3], b[:3]))
        if not selected:
            continue
        ir = _build_document_ir(f"variant-development-{index}", doc["segments"])
        analysis = analyze_document(ir, access_granted=True, profile=Profile.FINANCIAL_ANALYSIS, engine=engine)
        counts["documents"] += 1
        for segment, start, end in selected:
            _, decision = analysis.decisions[segment]
            protected = [(span.finding.start, span.finding.end) for span in decision.spans
                         if span.finding.entity_type == ORG and span.action in (Action.MASK, Action.TOKENIZE)]
            counts["gold"] += 1
            counts["fully_covered"] += any(a <= start and end <= b for a, b in protected)
            counts["complete_misses"] += not overlap((start, end), protected)
    return dict(counts)


class PreparedLineModel(NerModel):
    """Cache only ONNX predictions; the application still builds and resolves evidence."""

    def __init__(self, model, texts, jobs):
        self.model = model
        self.entities, self.scope, self.sha256 = model.entities, model.scope, model.sha256
        self.require_upper = model.require_upper
        pending = [text for text in dict.fromkeys(texts) if model.applies_to(text)]
        batches = [pending[i:i + 256] for i in range(0, len(pending), 256)]
        self.raw = {}
        with ThreadPoolExecutor(max_workers=jobs) as executor:
            for batch, output in zip(batches, executor.map(model.predict, batches), strict=True):
                self.raw.update(zip(batch, output, strict=True))

    def applies_to(self, text):
        return self.model.applies_to(text)

    def prefetch(self, texts):
        pass

    def release(self):
        self.model.release()

    def artifacts(self, text):
        if text in self.raw:
            return self.model._make(self.raw[text], text)
        return self.model.artifacts(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("corpus", "ai-release", "output"):
        parser.add_argument("--" + option, type=Path, required=True)
    parser.add_argument("--r2-development", type=Path)
    parser.add_argument("--candidate", type=Path, action="append", default=[])
    parser.add_argument("--wait-seconds", type=int, default=0,
                        help="wait for an in-progress candidate export after scoring earlier arms")
    parser.add_argument("--jobs", type=int, choices=range(1, 5), default=1,
                        help="parallel batches of independent development documents")
    args = parser.parse_args()
    registry = {item["id"]: item for item in real_data.load_registry()["datasets"]}
    rows, groups = development(args.corpus, read_release(args.ai_release, registry[AI]))
    r2 = read_release(args.r2_development, registry[R2]) if args.r2_development else None
    person, org = packaged_model()
    v6f, non_kk = org._models
    texts = [row["text"] for row in rows]
    if args.jobs > 1:
        prepared_person = RoutedNerModel("PERSON", tuple(
            PreparedLineModel(model, texts, args.jobs) for model in person._models))
        prepared_non_kk = PreparedLineModel(non_kk, texts, args.jobs)
    report = {
        "git": real_data.git_state(), "host": platform.platform(), "corpus": CORPUS,
        "script_sha256": provenance.file_sha256(Path(__file__)),
        "rule_inventory_sha256": real_data.rule_inventory(),
        "qualification": "development_only", "jobs": args.jobs, "runs": {},
    }
    baseline = None
    for directory in (None, *args.candidate):
        if directory is None:
            name, model = "V6f", v6f
            load_seconds = None
        else:
            if args.wait_seconds:
                deadline = time.monotonic() + args.wait_seconds
                while not (directory.parent / "export.json").is_file():
                    if time.monotonic() >= deadline:
                        raise TimeoutError(directory.name)
                    time.sleep(5)
            started = time.perf_counter()
            name = directory.parent.parent.name
            provenance.require_parent_integrity(directory, allow_research=True)
            model = OnnxNerModel(directory, model_digest(directory), labels=MODEL_LABELS,
                                 scope=MODEL_SCOPE, threshold=.70)
            load_seconds = time.perf_counter() - started
        started = time.perf_counter()
        lineup = person, RoutedNerModel(ORG, (model, non_kk))
        prepared = PreparedLineModel(model, texts, args.jobs)
        raw = [prepared.raw.get(text, []) for text in texts]
        if args.jobs > 1:
            cached_lineup = prepared_person, RoutedNerModel(ORG, (prepared, prepared_non_kk))
            sample = rows[::max(1, len(rows) // 256)]
            if application(sample, lineup) != application(sample, cached_lineup):
                raise ValueError("batched application replay did not match the normal inference route")
            findings = application(rows, cached_lineup)
        else:
            findings = application(rows, lineup)
        if baseline is None:
            baseline = findings
        cohorts = {}
        for group, indices in groups.items():
            vals = [[source[i] for i in indices] for source in (rows, findings, raw, baseline)]
            cohorts[group] = {
                "ORGANIZATION": measure(vals[0], vals[1], ORG),
                "PERSON": measure(vals[0], vals[1], "PERSON"),
                "changed_non_organization": sum(
                    [s for s in a if s[2] != ORG] != [s for s in b if s[2] != ORG]
                    for a, b in zip(vals[1], vals[3], strict=True)),
                "diagnostics": diagnostics(model, *vals),
            }
        full_document = None
        if r2 is not None:
            engine = PolicyEngine(Detector(ner_model=lineup))
            full_document = evaluate_cohort(registry[R2], r2, engine)
            admissibility = full_document["admissibility"]
            admissibility["text_level_independent_allowed"] = False
            admissibility["disqualifications"].append("previously_scored_development_reference")
            full_document["suffix_variant_proxy"] = variant_coverage(registry[R2], r2, engine)
        report["runs"][name] = {
            "model_sha256": model.sha256, "research_load_seconds": load_seconds,
            "replay_seconds": time.perf_counter() - started, "line_cohorts": cohorts,
            "full_document_development_r2": full_document,
        }
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
