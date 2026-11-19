"""Reproduce exact-span errors and local protection without exporting source values."""

import argparse
import gzip
import json
import platform
import re
from collections import Counter, defaultdict
from contextlib import nullcontext
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from statistics import mean
from time import perf_counter, process_time
from unicodedata import normalize

from privacyguard.detection import Detector
from privacyguard.document_ir import DocumentFormat, IngestionError
from privacyguard.ingestion import ParserSandbox, ingest_document
from privacyguard.policies import Action, Channel, POLICY_VERSION, PolicyContext, PolicyEngine
from privacyguard.segments import Segment

from run_detection_quality import FRESH_SOURCES, common_development_fingerprints, fingerprint, synthetic
from run_stage3 import DATA
from run_stage9 import Case, corpus, expected_metadata, expected_origin, metrics, render
from run_stage9_external import SOURCES, kaznerd, load_cases, mix
from run_stage12 import EN_MAP, INPUTS, KK_LIMIT, RU_MAP, disjoint, english, russian, shape


PERSONAS = {
    "morgan_morgan_stanley.jsonl": "2ed6f67b8c61bb9d4f7f302d00f3f688b0d59dc5dcf6b223d56fe194e8f6e956",
    "morgan_morgan_stanley_documents.jsonl": "a7457fba729b05a3bdc27f3eb51acb0684debc2d13fdb0ce0bbe298e9310c870",
    "renee_tyson_foods.jsonl": "976552b51eaef7399a62e724f13cf922970f47904965ef1fe016723b912460b3",
    "renee_tyson_foods_documents.jsonl": "e05624d45f538234211aebb699215c54c62d8279fc0854873f05dbcac19435c0",
}
CONFIRMATION_URL = SOURCES["privacybench"]["url"].rsplit("/", 1)[0] + "/"
FINAL_SOURCES = {
    "alrosa-ru.jsonl": {
        "url": "https://huggingface.co/datasets/alrosait/pii-synthetic-ru/resolve/"
               "f4ca8b47473e6130fb9ff5b84e41a2844644c9fd/synthetic_pii.jsonl",
        "sha256": "205a6fad30babb1e4a0f58f40cd93139f6ed6929dc7d483a6d51e1b3c3323016",
        "license": "MIT",
    },
    "redactionbench.parquet": {
        "url": "https://huggingface.co/datasets/A10Networks/RedactionBench/resolve/"
               "726821f52b3881c2af7d5fea93cc65a0fb2d50d5/data/test-00000-of-00001.parquet",
        "sha256": "b25b2a2583e1ba0d64242df85c8967d2751d4c0fc4d574ff4b768ff0073c03f9",
        "license": "CC BY 4.0",
    },
}
_ALROSA_MAP = {"NAME": "PERSON", "ADDRESS": "ADDRESS"}
_TEMPLATE_TOKENS = re.compile(r"\d+|[^\W\d_]+")


def verified(directory, filename, checksum):
    raw = (directory / filename).read_bytes()
    if sha256(raw).hexdigest() != checksum:
        raise ValueError(f"Pinned source checksum differs: {filename}")
    return raw


def historical(directory):
    """Reconstruct the historical splits including stage 12 selection order."""
    raw = {name: verified(directory, name, source["sha256"]) for name, source in INPUTS.items()}
    seen, templates = common_development_fingerprints(), set()
    for prefix, sources in (("sources", FRESH_SOURCES), ("excluded_sources", SOURCES)):
        _, groups = load_cases({name: directory / f"{prefix}-{name}" for name in sources}, sources)
        for name, (language, cases, exclusions) in groups.items():
            seen.update(fingerprint(case.text) for case in cases)
            templates.update(shape(case) for case in cases)
            yield f"{prefix}/{name}", language, cases, set(SOURCES[name]["mapping"].values()), exclusions
        yield f"{prefix}/mixed", "mixed", list(mix(groups["kaznerd"][1], groups["hivetrace"][1])), {"PERSON"}, Counter()

    kk_skip, ru_skip, en_skip, prior_skip = (Counter() for _ in range(4))
    kk = sorted(kaznerd(raw["kk.txt"], kk_skip), key=lambda case: (fingerprint(case.text), case.id))
    kk = list(disjoint(kk, seen, templates, kk_skip))
    kk_skip["OUTSIDE_FIXED_SAMPLE"] = max(0, len(kk) - KK_LIMIT)
    kk = kk[:KK_LIMIT]
    ru = list(disjoint(russian(raw["red.csv"].decode("utf-8-sig"), ru_skip), seen, templates, ru_skip))
    prior = list(english(raw["en.jsonl"].decode("utf-8"), prior_skip))
    seen.update(fingerprint(case.text) for case in prior)
    templates.update(shape(case) for case in prior)
    en = list(disjoint(english(raw["en-final.jsonl"].decode("utf-8"), en_skip), seen, templates, en_skip))
    yield "stage12/kk", "kk", kk, set(SOURCES["kaznerd"]["mapping"].values()), kk_skip
    yield "stage12/ru", "ru", ru, set(RU_MAP.values()) | {"ADDRESS"}, ru_skip
    yield "stage12/en-development", "en", prior, set(EN_MAP.values()), prior_skip
    yield "stage12/en", "en", en, set(EN_MAP.values()), en_skip
    yield "stage12/mixed", "mixed", list(mix(kk, ru)), {"PERSON"}, Counter()


def local_corpora():
    grouped = {}
    for line in DATA.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        grouped.setdefault(row["language"], []).append(Case(
            str(row["id"]), row["text"], tuple((item["entity"], item["start"], item["end"])
                                             for item in row["spans"]),
        ))
    for name, groups in (("stage3", grouped), ("stage9/fixture", corpus())):
        for language, cases in groups.items():
            yield name, language, cases, None, Counter()


def overlap(first, second):
    return max(0, min(first[2], second[2]) - max(first[1], second[1]))


def reconcile(gold, actual):
    """Remove exact matches first, then pair remaining overlaps deterministically."""
    left, right = gold - actual, actual - gold
    pairs = sorted(
        (expected[0] != found[0], -common, abs(expected[1] - found[1]) + abs(expected[2] - found[2]),
         expected, found)
        for expected in left for found in right if (common := overlap(expected, found))
    )
    for other_type, _, distance, expected, found in pairs:
        if expected in left and found in right:
            left.remove(expected)
            right.remove(found)
            kind = ("classification_and_boundary" if distance else "classification") if other_type else "boundary"
            yield kind, expected, found
    for expected in sorted(left):
        yield "miss", expected, None
    for found in sorted(right):
        yield "unexpected", None, found


def receipt_case(case, decision, gold, actual, extraction_error):
    evidence = {
        (span.finding.entity_type, span.finding.start, span.finding.end): span.finding
        for span in decision.spans
    } if decision is not None else {}
    for kind, expected, found in reconcile(gold, actual):
        finding = evidence.get(found)
        related = tuple(item for candidate in evidence.values() for item in candidate.evidence
                        if candidate is finding or (expected and overlap(expected, (item.entity_type, item.start, item.end))))
        if extraction_error:
            component = extraction_error
        elif decision.report is None:
            component = "scan_failed"
        elif expected and any((item.entity_type, item.start, item.end) == expected for item in related):
            component = "exact_evidence_changed_by_resolution"
        elif kind == "unexpected":
            component = "unmatched_prediction_review_gold"
        elif related:
            component = "nonexact_candidate_review_rule_and_gold"
        else:
            component = "no_exposed_candidate_review_recognizer_and_gold"
        yield {
            "row": case.id, "error": kind, "expected": expected, "actual": found,
            "component": component, "evidence": [
                [item.rule_id, item.entity_type, item.start, item.end, item.validation]
                for item in related
            ],
            "policy_action": decision.action if decision is not None else Action.BLOCK,
            "span_actions": [[span.action, span.finding.start, span.finding.end, span.reasons]
                             for span in decision.spans
                             if any(item and overlap(
                                 item, (span.finding.entity_type, span.finding.start, span.finding.end)
                             ) for item in (expected, found))] if decision is not None else [],
        }


def evaluate(engine, source, language, cases, categories, exclusions, receipts, document=None):
    counts, errors, protection = Counter(), Counter(), Counter()
    coverage_only = categories == set()
    context = PolicyContext(channel=Channel.LOCAL, access_granted=True)
    start, cpu = perf_counter(), process_time()
    document_info, elements = document if document else ({"format": "text"}, {})
    for index, case in enumerate(cases, 1):
        path = expected_origin(document_info["format"], index) if document else None
        segment = elements.pop(path, None) if document else Segment(case.id, case.text)
        extraction_error = None
        if segment is None:
            extraction_error = "SEGMENT_MISSING"
        elif segment.text != case.text:
            extraction_error = "TEXT_MISMATCH"
        decision = None if extraction_error else engine.evaluate(
            segment, language=language, profile="financial_analysis", context=context,
        )
        gold = set(case.gold)
        findings = {(span.finding.entity_type, span.finding.start, span.finding.end)
                    for span in decision.spans} if decision is not None else set()
        actual = findings if categories is None else {item for item in findings if item[0] in categories}
        scope = {"source": source, "language": language, "format": document_info["format"], "path": path}
        if not coverage_only:
            for outcome, items in (("tp", gold & actual), ("fp", actual - gold), ("fn", gold - actual)):
                counts.update((category, outcome) for category, _, _ in items)
            for row in receipt_case(case, decision, gold, actual, extraction_error):
                kind, expected, found = row["error"], row["expected"], row["actual"]
                errors[(expected or found)[0], kind, row["component"]] += 1
                if receipts:
                    receipts.write(json.dumps({**scope, **row}) + "\n")

        if extraction_error:
            protection[f"extraction/{extraction_error}"] += 1
        blocked = decision is None or decision.action is Action.BLOCK or bool(document_info.get("issues"))
        protection["blocked"] += blocked
        if decision is not None and decision.action is Action.BLOCK:
            protection.update(f"blocked/{reason}" for reason in decision.reasons)
        protection["scan_failures"] += decision is not None and decision.report is None
        protection["source_chars"] += len(case.text)
        held = [("BLOCK", 0, len(case.text))] if blocked else [
            (span.action, span.finding.start, span.finding.end) for span in decision.spans
            if span.action in {Action.MASK, Action.TOKENIZE}
        ]
        protection["unavailable_chars"] += sum(end - begin for _, begin, end in held)
        protection["gold_spans"] += len(gold)
        for item in gold:
            covered = sum(overlap(item, decision_span) for decision_span in held)
            protection["fully_protected_spans"] += covered == item[2] - item[1]
            protection["partially_protected_spans"] += 0 < covered < item[2] - item[1]
            if coverage_only and covered < item[2] - item[1]:
                error = "partially_protected" if covered else "unprotected"
                errors[item[0], error, "local_policy_projection"] += 1
                if receipts:
                    receipts.write(json.dumps({
                        **scope, "row": case.id, "error": error, "expected": item,
                        "actual": [span for span in held if overlap(item, span)], "covered_chars": covered,
                    }) + "\n")
        # Count annotations as a union to avoid double-counting overlapping gold.
        annotated_chars = set().union(*(range(begin, end) for _, begin, end in gold))
        protection["unavailable_outside_mapped_gold_chars"] += sum(
            index not in annotated_chars for _, begin, end in held for index in range(begin, end)
        )
        for action, begin, end in held:
            protection[f"{action}_chars"] += end - begin
    if document:
        metadata = expected_metadata(document_info["format"], len(cases))
        for path, segment in elements.items():
            expected_text = metadata.pop(path, None)
            if expected_text is None:
                protection["extraction/EXTRA_SEGMENT"] += 1
            elif segment.text != expected_text:
                protection["extraction/METADATA_MISMATCH"] += 1
            decision = engine.evaluate(segment, language=language, profile="financial_analysis", context=context)
            actual = {(span.finding.entity_type, span.finding.start, span.finding.end) for span in decision.spans}
            counts.update((category, "fp") for category, _, _ in actual)
            for row in receipt_case(Case("metadata", "", ()), decision, set(), actual, None):
                errors[row["actual"][0], row["error"], row["component"]] += 1
                if receipts:
                    receipts.write(json.dumps({
                        "source": source, "language": language, "format": document_info["format"], "path": path, **row,
                    }) + "\n")
        protection["extraction/METADATA_MISSING"] += len(metadata)
    categories = sorted({label for label, _ in counts} if categories is None else categories)
    breakdown = {category: metrics(counts, (category,)) for category in categories}
    return {
        "source": source, "language": language, **document_info,
        "segments": len(cases), "exclusions": exclusions,
        "micro": None if coverage_only else metrics(counts, categories),
        "categories": breakdown,
        "macro": {key: mean(values) if (values := [item[key] for item in breakdown.values()
                                                  if item[key] is not None]) else None
                  for key in ("precision", "recall", "f1")},
        "errors": {"/".join(key): n for key, n in sorted(errors.items())},
        "protection": protection, "wall_s": perf_counter() - start, "cpu_s": process_time() - cpu,
    }


def documents(engine, parser_image, font, receipts):
    sandbox = ParserSandbox(parser_image)
    for kind in DocumentFormat:
        for language, cases in corpus().items():
            blob = render(kind, cases, font)
            options = {"encoding": "utf-8", "delimiter": ","} if kind is DocumentFormat.CSV else {}
            try:
                document = ingest_document(blob, kind, sandbox=sandbox, **options)
            except IngestionError as error:
                issues, elements = [str(error.code)], {}
            else:
                issues = sorted({str(issue) for _, issue in document.coverage.unsupported})
                if not document.complete and not issues:
                    issues = ["COVERAGE_INCOMPLETE"]
                elements = {item.locator.path: item.segment for item in document.elements}
            yield evaluate(engine, "stage9/document", language, cases, None, Counter(), receipts, (
                {"format": kind, "sha256": sha256(blob).hexdigest(), "issues": issues}, elements,
            ))


def template_shingles(case):
    chunks, last = [], 0
    for _, start, end in sorted(case.gold, key=lambda item: (item[1], item[2])):
        if start >= last:
            chunks.extend((case.text[last:start], " entity "))
            last = end
    chunks.append(case.text[last:])
    tokens = ["0" if token.isdecimal() else token for token in
              _TEMPLATE_TOKENS.findall(normalize("NFKC", "".join(chunks)).casefold())]
    return frozenset(zip(tokens, tokens[1:], tokens[2:], tokens[3:]))


def alrosa(directory):
    name = "alrosa-ru.jsonl"
    data = verified(directory, name, FINAL_SOURCES[name]["sha256"]).decode("utf-8")
    groups = defaultdict(list)
    exclusions = Counter()
    for index, line in enumerate(data.splitlines(), 1):
        if index <= 100:
            exclusions["PUBLIC_PREVIEW_EXCLUDED"] += 1
            continue
        row = json.loads(line)
        text = row["text"]
        gold = []
        for item in row["entities"]:
            label = _ALROSA_MAP.get(item["type"])
            value = item["text"]
            start = text.find(value) if label and value else -1
            if start < 0 or text.find(value, start + 1) >= 0:
                exclusions["NONUNIQUE_OR_MISSING_GOLD_TEXT"] += 1
                break
            gold.append((label, start, start + len(value)))
        else:
            if len(set(gold)) != len(gold):
                exclusions["DUPLICATE_GOLD_SPAN"] += 1
            else:
                groups[row["domain"]].append(Case(f"alrosa-{index}", text, tuple(gold)))
    yield "ALROSA/exclusions", "ru", [], set(_ALROSA_MAP.values()), exclusions
    for domain, cases in sorted(groups.items()):
        yield f"ALROSA/{domain}", "ru", cases, set(_ALROSA_MAP.values()), Counter()


def redactionbench(directory):
    import duckdb

    name = "redactionbench.parquet"
    verified(directory, name, FINAL_SOURCES[name]["sha256"])
    path = str((directory / name).resolve())
    with duckdb.connect() as connection:
        connection.execute("SET allowed_paths = ?", [[path]])
        connection.execute("SET enable_external_access = false")
        result = connection.execute(
            "SELECT document_id, category, text, offset_unit, entities FROM read_parquet(?) "
            "WHERE is_synthetic ORDER BY document_id", [path],
        ).fetchall()
    groups, skipped = defaultdict(list), Counter()
    for row_id, category, text, offset_unit, entities in result:
        gold = tuple(("MANDATORY", span["start"], span["end"])
                     for entity in entities if entity["policy_class"] == "mandatory"
                     for span in entity["content_spans"])
        if offset_unit != "unicode_codepoint" or any(not 0 <= a < b <= len(text) for _, a, b in gold):
            skipped[f"INVALID_OFFSET_UNIT_OR_BOUNDS/{offset_unit}"] += 1
        else:
            groups[category].append(Case(row_id, text, tuple(sorted(set(gold)))))
    skipped["NON_SYNTHETIC_EXCLUDED"] = 200 - len(result)
    yield "RedactionBench/exclusions", "en", [], set(), skipped
    for category, cases in sorted(groups.items()):
        yield f"RedactionBench/{category}", "en", cases, set(), Counter()


def privacybench_personas(directory):
    for name, digest in PERSONAS.items():
        exclusions = Counter()
        rows = english(verified(directory, name, digest).decode("utf-8"), exclusions)
        yield name, "en", rows, set(EN_MAP.values()), exclusions


def fresh(development, inputs):
    seen = {fingerprint(case.text) for _, _, rows, _, _ in development for case in rows}
    templates = {shape(case) for _, _, rows, _, _ in development for case in rows}
    values = {fingerprint(case.text[a:b]) for _, _, rows, _, _ in development
              for case in rows for _, a, b in case.gold}
    templates_index = defaultdict(list)
    sizes = []
    unique_shingles = set()
    for _, _, rows, _, _ in development:
        for case in rows:
            shingles = template_shingles(case)
            if len(shingles) < 4 or shingles in unique_shingles:
                continue
            unique_shingles.add(shingles)
            for shingle in shingles:
                templates_index[shingle].append(len(sizes))
            sizes.append(len(shingles))
    for name, language, rows, categories, exclusions in inputs:
        def independent():
            for case in rows:
                shingles = template_shingles(case)
                matches = Counter(index for shingle in shingles for index in templates_index.get(shingle, ()))
                if any(fingerprint(case.text[a:b]) in values for _, a, b in case.gold):
                    exclusions["SHARED_MAPPED_VALUE"] += 1
                elif len(shingles) >= 4 and any(
                    9 * hits >= 4 * (len(shingles) + sizes[index]) for index, hits in matches.items()
                ):
                    exclusions["NEAR_MASKED_TEMPLATE"] += 1
                else:
                    yield case

        yield name, language, list(disjoint(independent(), seen, templates, exclusions)), categories, exclusions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--receipts", type=Path, help="Local-only gzip JSONL of mismatches and rule evidence")
    parser.add_argument("--mode", choices=("diagnostic", "confirmation", "final", "documents"), default="diagnostic")
    parser.add_argument("--parser-image")
    parser.add_argument("--pdf-font", type=Path)
    args = parser.parse_args()
    engine = PolicyEngine(Detector())
    receipt_file = gzip.open(args.receipts, "wt", encoding="utf-8") if args.receipts else nullcontext()
    with receipt_file as receipts:
        if args.mode == "documents":
            if not args.parser_image or not args.pdf_font:
                parser.error("Document mode requires --parser-image and --pdf-font")
            scores = list(documents(engine, args.parser_image, args.pdf_font, receipts))
        else:
            if not args.inputs:
                parser.error("Text modes require --inputs")
            groups = [*local_corpora(), *historical(args.inputs)]
            synthetic_groups = defaultdict(list)
            for index, (language, notation, text, gold) in enumerate(synthetic()):
                synthetic_groups[language, notation].append(Case(f"stage11-{index}", text, gold))
            groups.extend((f"stage11/{notation}", language, cases, None, Counter())
                          for (language, notation), cases in synthetic_groups.items())
            if args.mode in {"confirmation", "final"}:
                personas = list(fresh(groups, privacybench_personas(args.inputs)))
                if args.mode == "confirmation":
                    groups = personas
                else:
                    groups = list(fresh(groups + personas, [*alrosa(args.inputs), *redactionbench(args.inputs)]))
            scores = [evaluate(engine, *group, receipts) for group in groups]
    output = {
        "mode": args.mode, "policy_version": POLICY_VERSION, "python": platform.python_version(),
        "dependencies": {key: version(key) for key in ("duckdb", "regex", "phonenumbers", "presidio-analyzer")},
        "confirmation_source": {"url_base": CONFIRMATION_URL, "license": "CC BY 4.0", "sha256": PERSONAS},
        "final_sources": FINAL_SOURCES,
        "scores": scores,
    }
    args.output.write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
