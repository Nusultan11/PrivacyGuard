"""Local, one-use, human-reviewed original-file confirmation. No product promotion."""
import argparse
import importlib.util
import sys
import tempfile
from pathlib import Path

from file_privacy import ROOT, build, check, digest, measure


def install(runtime):
    sys.path.insert(0, str(runtime / "Lib/site-packages"))
    import privacyguard
    check(Path(privacyguard.__file__).resolve().is_relative_to(runtime.resolve()), "NOT_INSTALLED")
    spec = importlib.util.spec_from_file_location("privacyguard.storage", ROOT / "src/privacyguard/storage.py")
    module = sys.modules[spec.name] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)


def load(path):
    import annotation as a
    return a.decode(a.read(path))


def publish(path, value):
    import annotation as a
    a.publish_local(path, a.encode(value))


def prepare(folder, sandbox):
    """A curator provides an authorized original-file manifest with no predictions."""
    import annotation as a
    from e2e_doc_quality import EXT_TO_FORMAT
    from privacyguard.ingestion import ingest_document
    manifest = load(folder / "manifest.json")
    check(manifest["status"] == "approved_public_redistribution", "RIGHTS_REQUIRED")
    rows = manifest["documents"]
    check(rows and len({r["source_sha256"] for r in rows}) == len(rows), "DUPLICATE_SOURCE")
    for r in rows:
        check(a.slug(r["source_record"]) and "segments" not in r, "BAD_SOURCE")
        data = a.read(folder / "raw" / r["source_record"])
        check(a.digest(data) == r["source_sha256"], "BAD_SOURCE")
        ir = ingest_document(data, EXT_TO_FORMAT[Path(r["source_record"]).suffix.lower()], sandbox=sandbox)
        check(ir.complete, "PARTIAL")
        r["segments"] = [el.segment.text for el in ir.elements]
    inventory = a.encode(dict(format=a.FORMAT, categories=manifest["categories"], documents=rows))
    records = a.inventory(inventory)
    rights = dict(manifest["rights"], status=manifest["status"], inventory_sha256=a.digest(inventory))
    publish(folder / "rights.json", rights)
    a.verify_sources(records, a.digest(inventory), folder / "rights.json", folder / "raw")
    a.publish_local(folder / "inventory.json", inventory)
    for team in ("first", "second"):
        dest = folder / team
        dest.mkdir()
        publish(dest / "review.json", dict(inventory_sha256=a.digest(inventory), reviewer=team,
                documents={key: dict(complete=False, mentions=[]) for key in records}))
        a.publish_local(dest / "inventory.json", inventory)


def adjudicated(folder):
    """Rebuild the release from the two sealed originals, even when assemble ran previously."""
    import annotation as a
    raw = a.read(folder / "inventory.json")
    records, sha = a.inventory(raw), a.digest(raw)
    a.verify_sources(records, sha, folder / "rights.json", folder / "raw")
    reviews = [a.read(folder / team / "review.json") for team in ("first", "second")]
    (one, first), (two, second) = [a.review(records, sha, data, records.keys()) for data in reviews]
    check(one != two and not {one, two} & {"first", "second"}, "REVIEWER_CONFLICT")
    disputes = {k for k in records if first[k] != second[k]}
    agreement = a.agreement(records, first, second, disputes)["_iaa"]
    ids = [one, two]
    if disputes:
        reviews.append(a.read(folder / "adjudication.json"))
        third, resolution = a.review(records, sha, reviews[-1], disputes)
        check(third not in ids, "REVIEWER_CONFLICT")
        ids.append(third)
        first.update(resolution)
    release = b"".join(a.encode(dict(format=a.FORMAT, categories=sorted(records[k][0].targets),
                                     document=records[k][1], mentions=first[k])) for k in sorted(records))
    return release, dict(inventory=sha, reviewers=ids, agreement=agreement, release=a.digest(release),
                         rights=a.digest(a.read(folder / "rights.json")), reviews=list(map(a.digest, reviews)))


def eligible(item, models, registry):
    import annotation as a
    import real_data
    import provenance
    real_data.check_admission(item)
    check(item["role"] == "held_out" and item["format"] == a.FORMAT and item["annotation"]["human_verified"]
          and item["annotation"]["coverage"] == "complete" and item.get("source_family")
          and not item.get("reported_in") and not item.get("teacher_models") and not item.get("contaminated_for")
          and not item.get("exposure") and not item.get("deployable_training")
          and "reserve" not in item["id"], "INELIGIBLE")
    check(all(other == item or (other.get("sha256") != item["sha256"]
              and other.get("source_family") != item["source_family"]) for other in registry["datasets"]),
          "RELATED_SOURCE")
    registered = provenance._models()["models"]
    known = {m["id"] for m in registered}
    historical = {part for entry in registered for role in ("training", "development", "test")
                  for part in entry.get("exposure", {}).get(role, ())}
    historical.update(part for entry in registered for part in entry.get("historical_exposure", ()))
    check(not any(part.split("/")[0] == item["id"] for part in historical), "EXPOSED")
    check(models and set(models) <= known, "UNKNOWN_MODEL")
    for model in models:
        exposure = provenance.lineage_exposure(model, include_test=True)
        check(not provenance.exposed("held_out", item["id"], exposure), "EXPOSED")
        info = real_data.evaluation_exposure(item, "held_out", registry, exposure,
                                             provenance.lineage_test_exposure(model))
        check(not any(info.values()), "EXPOSED")


def verify_scan(scan, item, registry):
    import provenance
    check(scan["format"] == "privacyguard_leakage_scan_audit_v1"
          and scan["scan_version"] == provenance.LEAKAGE_POLICY["scan_version"]
          and scan["leakage_code_sha256"] == provenance.leakage_code_digest()
          and scan["protected_fingerprint"] == provenance.protected_partitions_fingerprint(registry=registry)
          and scan["datasets_register_sha256"] == provenance.file_sha256(ROOT / "evaluation/datasets.json")
          and scan["scan"]["status"] == "complete" and scan["scan"]["incomplete_sources"] == []
          and scan["source"]["src_modified"] is False, "INVALID_SCAN")
    check({d["id"]: d["sha256"] for d in scan["inventory"]} ==
          {d["id"]: d["sha256"] for d in registry["datasets"]}, "INCOMPLETE_SCAN")
    part = scan["parts"][item["id"] + "/held_out"]
    check(part["sha256"] == item["sha256"] and part["eligible"] == part["samples"] == item["parsed_samples"],
          "CONTAMINATED")


def verify_training(expected, record):
    """The first fitted ancestor must carry the complete frozen trainer settings."""
    import annotation as a
    while record and record["stage"] not in {"train", "continue"}:
        record = record.get("source")
    check(record and record["settings"] == expected and expected["effective_sources"]
          and all(a.SHA256.fullmatch(expected[k]) for k in
                  ("fit_sha256", "fit_dev_sha256", "corpus_sha256", "recipe_sha256")), "RECIPE")
    for source, actual in expected["effective_sources"].items():
        check(0 < actual["selected"] <= actual["available"]
              and actual["selected"] == min(actual["available"], actual["cap"] or actual["available"])
              and actual["repeat"] >= 1 and actual["draws"] == actual["selected"] * actual["repeat"]
              and actual["coverage"] in {"complete", "partial"}
              and a.SHA256.fullmatch(actual["selected_sha256"])
              and expected["training_rows_by_dataset"][source] >= actual["draws"], "INVALID_DRAWS")
    check(expected["training_rows_by_dataset"].keys() == expected["effective_sources"].keys()
          and sum(expected["training_rows_by_dataset"].values()) == expected["training_rows_total"], "RECIPE")


def freeze(folder, dataset, decision):
    import annotation as a
    import real_data
    import provenance
    from privacy_report import required_groups
    registry = real_data.load_registry()
    item = next(d for d in registry["datasets"] if d["id"] == dataset)
    plan = load(folder / "plan.json")
    check(a.slug(decision) and plan["decision"] == decision and plan["dataset"] == dataset, "BAD_PLAN")
    eligible(item, plan["models"], registry)
    release, approval = adjudicated(folder)
    check(approval == load(folder / "approved.json") and approval["release"] == item["sha256"], "UNAPPROVED")
    docs = real_data.registered_samples(item, release)
    check(all(d.language in {"en", "kk", "ru", "mixed"} for d in docs), "INVALID_LANGUAGE")
    check(len(set(real_data.normalized(tuple(d)[0]) for d in docs)) == len(docs), "DUPLICATE_DOCUMENT")
    check(len({d.source_sha256 for d in docs}) == len(docs), "DUPLICATE_SOURCE")
    labels = sorted(item["labels"])
    strata = sorted({d.domain + "/" + Path(d.source_record).suffix.lower() for d in docs})
    check(strata == plan["strata"] and plan["labels"] == labels, "SCOPE_MISMATCH")
    for stratum in strata:
        subset = [d for d in docs if d.domain + "/" + Path(d.source_record).suffix.lower() == stratum]
        for label in labels:
            groups = {d.source_group for d in subset if any(m[3] == label for m in d.mentions)}
            check(len(groups) >= required_groups((len(labels) + 1) * len(strata)), "UNDERPOWERED")
            check(any(not any(m[3] == label for m in d.mentions) for d in subset), "MISSING_NEGATIVES")
    check(set(plan["arms"]) == {"base", "candidate"} and plan["arms"]["base"] != plan["arms"]["candidate"],
          "BAD_ARMS")
    registry_pins = {name: provenance.file_sha256(ROOT / "evaluation" / name)
                     for name in ("datasets.json", "models.json")}
    for arm in plan["arms"].values():
        check(arm["git"]["src_modified"] is False and arm["git"]["commit"] and arm["models"], "DIRTY")
        check(all(arm["evaluation"][k] == v for k, v in registry_pins.items()), "STALE_REGISTRY")
        for value in arm["models"].values():
            record = provenance.registered(value)
            check(record and record["model"] in plan["models"], "UNREGISTERED")
            provenance.require_deployable(record)
    for name in ("scan", "operations", "recipe", "independence"):
        evidence = load(folder / (name + ".json"))
        check(digest(evidence) == plan[name] and evidence["decision"] == decision
              and evidence["arms"] == digest(plan["arms"]) and evidence["dataset"] == item["sha256"]
              and evidence["status"] == "PASS", "MISSING_EVIDENCE")
        if name == "scan":
            verify_scan(evidence["audit"], item, registry)
        if name == "operations":
            check(evidence["rules_parity"] is True and .99 <= evidence["parity"] <= 1
                  and 0 < evidence["time_ratio"] <= 2 and 0 < evidence["load_seconds"] <= 5
                  and evidence["rss_growth_mb"] <= 600 and evidence["size_growth_mb"] <= 250, "OPERATIONS")
        if name == "recipe":
            changed = set(plan["arms"]["candidate"]["models"].values()) - set(plan["arms"]["base"]["models"].values())
            check(changed and changed == evidence["expected"].keys(), "RECIPE")
            for value in changed:
                verify_training(evidence["expected"][value], provenance.registered(value))
        if name == "independence":
            check(evidence["pretraining"] == "cleared" and evidence["shared_teachers"] == []
                  and evidence["prior_decisions"] == [] and evidence["blind_review"] is True, "EXPOSED")
    check(plan["ledger"] == digest(str(a.local(Path(plan["ledger_path"]))).casefold()), "BAD_LEDGER")
    frozen = dict(plan=plan, approval=approval, family=item["source_family"], labels=labels,
                  panel=digest([(digest(d.document_id), digest(d.source_group)) for d in docs]),
                  implementation=implementation(), documents=len(docs))
    publish(folder / "frozen.json", frozen)
    print(digest(frozen))


def implementation():
    import annotation as a
    return {name: a.digest((ROOT / "evaluation" / (name + ".py")).read_bytes())
            for name in ("confirmation", "file_privacy", "privacy_report", "paired_bootstrap",
                         "provenance", "annotation", "effective_recipe", "real_data")} | {
        name: a.digest((ROOT / "evaluation" / name).read_bytes()) for name in ("datasets.json", "models.json")}


def claim(ledger, frozen, arm, docs):
    """Atomic per-unit claims survive interruption. Never release a failed run for reuse."""
    import annotation as a
    ledger = a.local(ledger)
    check(ledger.is_dir(), "LEDGER_REQUIRED")
    plan = frozen["plan"]
    event = dict(protocol=digest(frozen), decision=plan["decision"], dataset=plan["dataset"],
                 models=plan["models"], categories=frozen["labels"], arm=arm)
    keys = {("family", frozen["family"]), ("release", frozen["approval"]["release"])}
    for doc in docs:
        keys.update({("source", doc.source_sha256), ("group", doc.source_group),
                     ("text", " ".join(" ".join(s.text for s in doc.segments).casefold().split()))})
    for key in sorted(digest(k) for k in keys):
        path = ledger / (key + ".json")
        if not path.exists():
            publish(path, {"protocol": event["protocol"]})
        check(load(path) == {"protocol": event["protocol"]}, "EXPOSED")
    publish(ledger / (event["protocol"] + "-" + arm + ".json"), event)


def execute(folder, runtime, sandbox, frozen, arm, ledger):
    import annotation as a
    from privacyguard.protection import Workspace
    plan = frozen["plan"]
    check(digest(str(a.local(ledger)).casefold()) == plan["ledger"], "BAD_LEDGER")
    check(build(runtime) == plan["arms"][arm], "BUILD_MISMATCH")
    release, approval = adjudicated(folder)
    check(approval == frozen["approval"], "REVIEW_CHANGED")
    docs = list(a.release_rows(release))
    claim(ledger, frozen, arm, docs)
    rows = []
    reviews = None
    if "operator_review" in plan:
        reviews = load(folder / "operator.json")
        check(digest(reviews) == plan["operator_review"] and reviews["inventory"] == approval["inventory"]
              and a.slug(reviews["operator"]) and reviews["operator"] not in approval["reviewers"]
              and set(reviews["documents"]) == {d.document_id for d in docs}, "BAD_OPERATOR")
    with tempfile.TemporaryDirectory() as tmp:
        workspace = Workspace(Path(tmp) / "vault", sandbox=sandbox)
        for doc in docs:
            raw = a.read(folder / "raw" / doc.source_record)
            check(a.digest(raw) == doc.source_sha256, "BAD_SOURCE")
            result = measure(workspace, sandbox, doc.source_record, raw, [s.text for s in doc.segments],
                             [m[:4] for m in doc.mentions], doc.targets)
            if reviews is not None:
                marks = reviews["documents"][doc.document_id]

                def review(ws, session):
                    for index, start, end, category in marks:
                        ws.mark(session.session_id, category, [(index, start, end)])

                result["reviewed"] = measure(workspace, sandbox, doc.source_record, raw,
                                             [s.text for s in doc.segments], [m[:4] for m in doc.mentions],
                                             doc.targets, review=review)
            rows.append(dict(id=digest(doc.document_id), group=digest(doc.source_group),
                             language=doc.language, domain=doc.domain, format=Path(doc.source_record).suffix,
                             evidence="E1", dataset=plan["dataset"], result=result))
    check(build(runtime) == plan["arms"][arm], "BUILD_CHANGED")
    receipt = dict(arm=arm, protocol=digest(frozen), rows=rows)
    publish(folder / (arm + ".json"), receipt)
    print(digest(receipt))


def verdict(cells):
    """Absolute zero-event bound and exact paired sign test on independent source groups."""
    if not cells or any(not c["positive_groups"] or c["positive_groups"] < c["required"] for c in cells):
        return "NOT_EVALUATED"
    if any(c["unsafe_groups"] or c["newly_leaking"] or c["shipped"]["fp"] > c["rules"]["fp"]
           for c in cells):
        return "REJECT"
    # With zero candidate leaks all discordant positive groups favour the candidate.
    if not any(2 ** -c["improved_groups"] <= .05 / len(cells) for c in cells):
        return "NOT_EVALUATED"
    return "ACCEPT"


def compare(folder, frozen, pins):
    from privacy_report import summarize
    receipts = [load(folder / (arm + ".json")) for arm in ("base", "candidate")]
    check([digest(r) for r in receipts] == pins and all(
        r["protocol"] == digest(frozen) and r["arm"] == arm and len(r["rows"]) == frozen["documents"]
        for r, arm in zip(receipts, ("base", "candidate"))), "CORRUPT_RECEIPT")
    rows = []
    for left, right in zip(*(r["rows"] for r in receipts), strict=True):
        base, candidate = left.pop("result"), right.pop("result")
        check(left == right and left["evidence"] == "E1", "UNPAIRED")
        if any(r["status"] != "MEASURED" or r["restore"] not in {"PASS", "NA"} for r in (base, candidate)):
            return {"outcome": "NOT_EVALUATED", "reason": "INCOMPLETE"}
        check(all(set(r["counts"]) == set(frozen["labels"]) | {"ALL"} for r in (base, candidate)), "BAD_SCOPE")
        rows.append(dict(left, rules=base, shipped=candidate))
    check(len({r["id"] for r in rows}) == len(rows), "DUPLICATE_DOCUMENT")
    check(digest([(r["id"], r["group"]) for r in rows]) == frozen["panel"], "PANEL_MISMATCH")
    labels = frozen["labels"] + ["ALL"]
    strata = frozen["plan"]["strata"]
    cells = {}
    for key in strata:
        subset = [r for r in rows if r["domain"] + "/" + r["format"].lower() == key]
        check(subset, "MISSING_STRATUM")
        for label in labels:
            cells[key + "/" + label] = summarize(subset, label, len(strata) * len(labels))
    check(all(r["domain"] + "/" + r["format"].lower() in strata for r in rows), "UNEXPECTED_STRATUM")
    result = dict(protocol=digest(frozen), pins=pins, outcome=verdict(list(cells.values())), cells=cells)
    if "operator_review" in frozen["plan"]:
        reviewed = [dict(r, rules=r["rules"]["reviewed"], shipped=r["shipped"]["reviewed"]) for r in rows]
        if all(r[k]["status"] == "MEASURED" and r[k]["restore"] != "FAILED"
               for r in reviewed for k in ("rules", "shipped")):
            result["operator_review"] = {k: summarize(reviewed, k, len(labels)) for k in labels}
        else:
            result["operator_review"] = "NOT_EVALUATED"
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["prepare", "assemble", "identify", "freeze", "base", "candidate", "compare"])
    p.add_argument("folder", type=Path)
    p.add_argument("--runtime", type=Path)
    p.add_argument("--dataset")
    p.add_argument("--decision")
    p.add_argument("--ledger", type=Path)
    p.add_argument("--protocol")
    p.add_argument("--pins", nargs=2)
    args = p.parse_args()
    if args.runtime:
        install(args.runtime)
    import annotation as a
    folder = a.local(args.folder)
    if args.action == "identify":
        return publish(folder / "build.json", build(args.runtime))
    if args.action == "assemble":
        release, approval = adjudicated(folder)
        a.publish_local(folder / "release.jsonl", release)
        return publish(folder / "approval-request.json", approval)
    if args.action == "freeze":
        return freeze(folder, args.dataset, args.decision)
    if args.action != "prepare":
        frozen = load(folder / "frozen.json")
        check(digest(frozen) == args.protocol and frozen["implementation"] == implementation(), "NOT_FROZEN")
        if args.action == "compare":
            result = compare(folder, frozen, args.pins)
            publish(folder / "result.json", result)
            print(result["outcome"])
            return
    from e2e_doc_quality import _build_sandbox
    sandbox = _build_sandbox(args.runtime)
    if args.action == "prepare":
        return prepare(folder, sandbox)
    execute(folder, args.runtime, sandbox, frozen, args.action, args.ledger)


if __name__ == "__main__":
    try:
        main()
    except (Exception, SystemExit) as exc:
        if isinstance(exc, SystemExit) and exc.code == 0:
            raise
        print("CONFIRMATION_BLOCKED", type(exc).__name__)
        sys.exit(1)
