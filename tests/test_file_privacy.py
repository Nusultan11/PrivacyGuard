"""E2 only. All documents and review identities here are fixtures."""
import copy
import json

import pytest

import annotation as a
import confirmation as cf
import effective_recipe
import file_privacy as fp
import privacy_report as pr


def test_historical_evidence_classification():
    ml = fp.ROOT / "docs/quality/ml"
    v24 = ml / "v24-multilingual-20261228"

    def rows(path):
        return {r["dataset"]: r for r in json.loads(path.read_bytes())["results"]}

    old = rows(ml / "person-v8-20261216/confirm-person-test-prec.json")["mapa-en-test"]
    current = rows(v24 / "confirm-v24-test.json")
    assert old["sha256"] == current["mapa-en-test"]["sha256"]
    assert old["metrics"]["ORGANIZATION"]["gold"] == current["mapa-en-test"]["metrics"]["ORGANIZATION"]["gold"] == 43
    panels = [r for key, r in current.items() if "v24-confirm-e1ai" in key]
    assert len(panels) == 3 and sum(r["samples"] for r in panels) == 25
    assert all(len(r["exposure"]["shared_teachers"]) == 3 for r in panels)
    pools = json.loads((v24 / "v24-corpus-quality-audit.json").read_bytes())["training.jsonl"]["datasets"]
    draws = json.loads((v24 / "train-v24-arm-b.json").read_bytes())["training_rows_by_dataset"]
    assert "cap-us-court-ai-v2" not in pools.keys() | draws.keys()
    v20 = ml / "v20-multilingual-20261225"
    for arm, leaked in (("v18", 9), ("v20-xlmr", 11)):
        metric = rows(v20 / f"confirm-{arm}-r2.json")["cuad-contracts-r2-confirm-20261214"]["metrics"]["ORGANIZATION"]
        assert metric["documents_with_gold"] == 17
        assert round(metric["document_leakage_rate"] * 17) == leaked


def test_original_status_never_promotes_partial_or_failed():
    from original_replay import status
    row = dict(protect_error=None, reextract_error=None, protected_bytes=10,
               extraction_complete=False, format="pdf", output_format="txt")
    assert status(row) == "PARTIAL_TXT"
    assert status(dict(row, output_format="pdf")) == "INVALID_EXPORT"
    assert status(dict(row, reextract_error="failed")) == "OUTPUT_FAILED"
    assert status(dict(row, protect_error="OUTPUT_UNVERIFIED")) == "OUTPUT_UNVERIFIED"


def test_actual_draws_and_coverage():
    row = dict(dataset="cap", text="fixture", annotation={"coverage": "complete"}, spans=[])
    spec = {"cap": (None, 2)}
    assert effective_recipe.verify([row], [row, row], spec, "complete")["cap"]["draws"] == 2
    with pytest.raises(ValueError, match="EMPTY_OR_INVALID_SOURCE"):
        effective_recipe.verify([], [], spec, "complete")
    with pytest.raises(ValueError, match="SAMPLER_MISMATCH"):
        effective_recipe.verify([row], [row], spec, "complete")
    with pytest.raises(ValueError, match="SUPERVISION_MISMATCH"):
        effective_recipe.verify([row], [row, row], spec, "partial")
    assert effective_recipe.fingerprint([row]) != effective_recipe.fingerprint([dict(row, unknown=[[0, 2]])])


def test_review_overlap_is_symmetric():
    one = {(0, 0, 10, "PERSON")}
    two = {(0, 0, 2, "PERSON"), (0, 4, 8, "PERSON")}
    assert a._overlap_counts(one, two, "PERSON") == (1, 0, 1)
    assert a._overlap_counts(two, one, "PERSON") == (1, 1, 0)


def test_output_overrides_span_success():
    g = [(0, 0, 4, "PERSON"), (0, 5, 9, "PERSON")]
    result = fp.score(["Test Test"], g, [(0, 0, 4, "ORGANIZATION"), (0, 5, 8, "PERSON")],
                      [(0, 0, 4), (0, 5, 8)], ["[X] [Y]t", "TEST"], {"PERSON", "ORGANIZATION"})
    assert result["ALL"]["full"] == 0 and result["ALL"]["residual"] == 2
    assert result["PERSON"]["partial"] == result["PERSON"]["boundary"] == result["PERSON"]["wrong_type"] == 1
    assert result["ORGANIZATION"]["fp"] == 1
    pr.validate(result["ORGANIZATION"])
    with pytest.raises(ValueError, match="INVALID_COUNT"):
        pr.validate(dict(result["PERSON"], full=2))


def test_decision_support_and_regression():
    assert pr.required_groups(1) == 299
    cell = dict(positive_groups=600, required=500, unsafe_groups=0, newly_leaking=0, improved_groups=10,
                rules={"fp": 3}, shipped={"fp": 2})
    assert cf.verdict([cell]) == "ACCEPT"
    assert cf.verdict([cell, dict(cell, unsafe_groups=1)]) == "REJECT"
    assert cf.verdict([dict(cell, positive_groups=1)]) == "NOT_EVALUATED"
    assert cf.verdict([dict(cell, improved_groups=2)]) == "NOT_EVALUATED"


def test_private_review_and_replay_lock(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "d.txt").write_bytes(b"Fixture")
    row = dict(document_id="doc", source_record="d.txt", source_group="group", domain="test",
               language="mixed", source_sha256=a.digest(b"Fixture"), segments=["Fixture"])
    inventory = dict(format=a.FORMAT, categories=["PERSON"], documents=[row])
    cf.publish(tmp_path / "inventory.json", inventory)
    sha = a.digest(a.encode(inventory))
    cf.publish(tmp_path / "rights.json", dict(inventory_sha256=sha, status="approved_public_redistribution",
               content_terms="https://example.org", annotation_terms="https://example.org",
               review_record="https://example.org"))
    for team, mentions in (("first", []), ("second", [[0, 0, 7, "PERSON", 1, "Fixture"]])):
        (tmp_path / team).mkdir()
        cf.publish(tmp_path / team / "review.json", dict(inventory_sha256=sha, reviewer="test-" + team,
                   documents={"doc": dict(complete=True, mentions=mentions)}))
    with pytest.raises(FileNotFoundError):
        cf.adjudicated(tmp_path)
    cf.publish(tmp_path / "adjudication.json", dict(inventory_sha256=sha, reviewer="third",
               documents={"doc": dict(complete=True, mentions=[])}))
    release, approval = cf.adjudicated(tmp_path)
    assert approval["agreement"]["disputed"] == 1
    docs = list(a.release_rows(release))
    frozen = dict(plan=dict(decision="test", dataset="test", models=["a"]), approval=approval,
                  family="group", labels=["PERSON"])
    cf.claim(tmp_path, frozen, "base", docs)
    cf.claim(tmp_path, frozen, "candidate", docs)
    with pytest.raises(FileExistsError):
        cf.claim(tmp_path, frozen, "base", docs)
    with pytest.raises(ValueError, match="EXPOSED"):
        cf.claim(tmp_path, dict(frozen, family="other"), "base", docs)
    (raw / "d.txt").write_bytes(b"Other")
    with pytest.raises(a.AnnotationError, match="SOURCE_CHECKSUM_MISMATCH"):
        cf.adjudicated(tmp_path)


def test_pair_replay(tmp_path):
    frozen = dict(labels=["PERSON"], documents=1, panel=fp.digest([("d", "g")]), plan={"strata": ["office/.txt"]})
    counts = fp.score(["Test"], [(0, 0, 4, "PERSON")], [], [], ["Test"], {"PERSON"})
    row = dict(id="d", group="g", evidence="E1", domain="office", format=".txt",
               result=dict(counts=counts, restore="NA", status="MEASURED"))
    pins = []
    for arm in ("base", "candidate"):
        receipt = dict(protocol=fp.digest(frozen), arm=arm, rows=[row])
        pins.append(fp.digest(receipt))
        cf.publish(tmp_path / (arm + ".json"), receipt)
    assert cf.compare(tmp_path, frozen, pins)["outcome"] == "NOT_EVALUATED"
    with pytest.raises(ValueError, match="CORRUPT_RECEIPT"):
        cf.compare(tmp_path, frozen, pins[::-1])
    broken = copy.deepcopy(receipt)
    broken["rows"][0]["result"] = {"status": "VERIFY_FAILED"}
    (tmp_path / "candidate.json").write_bytes(a.encode(broken))
    assert cf.compare(tmp_path, frozen, [pins[0], fp.digest(broken)])["reason"] == "INCOMPLETE"


def test_file_roundtrip_and_rejections(workspace):
    data = b"demo@example.org"
    args = (workspace, workspace._sandbox, "d.txt", data)
    result = fp.measure(*args, [data.decode()], [(0, 0, len(data), "EMAIL")], {"EMAIL"})
    assert result["status"] == "MEASURED" and result["restore"] == "PASS"
    assert result["counts"]["ALL"]["full"] == 1
    assert fp.measure(*args, ["wrong"], [], set()) == {"status": "EXTRACTION_FAILED"}
    assert fp.measure(workspace, workspace._sandbox, "bad.pdf", data, [], [], set()) == {
        "status": "EXTRACTION_FAILED"}


def test_automatic_and_operator_runs_stay_separate(workspace):
    args = (workspace, workspace._sandbox, "d.txt", b"fixture", ["fixture"],
            [(0, 0, 7, "PERSON")], {"PERSON"})
    automatic = fp.measure(*args)
    reviewed = fp.measure(*args, review=lambda ws, s: ws.mark(s.session_id, "PERSON", [(0, 0, 7)]))
    assert automatic["counts"]["ALL"]["full"] == 0
    assert reviewed["counts"]["ALL"]["full"] == 1
    assert reviewed["counts"]["ALL"]["found"] == 0
    bad = fp.measure(*args, review=lambda ws, s: ws.mark(s.session_id, "PERSON", [(0, 0, 9)]))
    assert bad == {"status": "REVIEW_FAILED"}


def test_provenance_and_contamination(monkeypatch):
    import real_data
    import provenance
    item = dict(id="panel", sha256="a" * 64, parsed_samples=3)
    registry = {"datasets": [item]}
    monkeypatch.setattr(provenance, "protected_partitions_fingerprint", lambda **kwargs: "pin")
    monkeypatch.setattr(provenance, "leakage_code_digest", lambda: "code")
    scan = dict(format="privacyguard_leakage_scan_audit_v1", scan_version=provenance.LEAKAGE_POLICY["scan_version"],
                leakage_code_sha256="code", protected_fingerprint="pin",
                datasets_register_sha256=provenance.file_sha256(fp.ROOT / "evaluation/datasets.json"),
                scan=dict(status="complete", incomplete_sources=[]), source=dict(src_modified=False),
                inventory=[item], parts={"panel/held_out": dict(sha256=item["sha256"], samples=3, eligible=3)})
    cf.verify_scan(scan, item, registry)
    scan["parts"]["panel/held_out"]["eligible"] = 2
    with pytest.raises(ValueError, match="CONTAMINATED"):
        cf.verify_scan(scan, item, registry)
    with pytest.raises(ValueError, match="RECIPE"):
        cf.verify_training({}, None)
    registry = real_data.load_registry()
    for name in ("mapa-en-test", *fp.DIAGNOSTICS):
        with pytest.raises(ValueError, match="INELIGIBLE"):
            cf.eligible(next(d for d in registry["datasets"] if d["id"] == name), [], registry)


def test_failed_verification_is_not_a_measurement(workspace, monkeypatch):
    def fail(*args):
        raise ValueError("fixture")

    monkeypatch.setattr(workspace, "_verify", fail)
    assert fp.measure(workspace, workspace._sandbox, "d.txt", b"fixture", ["fixture"], [], set()) == {
        "status": "VERIFY_FAILED"}


@pytest.mark.parametrize("suffix", ["docx", "xlsx", "pptx", "pdf", "csv"])
def test_structured_outputs(workspace, suffix):
    from conftest import make_pptx
    from test_product import docx_bytes, run, xlsx_bytes, pdf_bytes
    from privacyguard.ingestion import ingest_document
    from e2e_doc_quality import EXT_TO_FORMAT
    data = {"docx": lambda: docx_bytes([run("demo@example.org")], core_author="Fixture Author"),
            "xlsx": xlsx_bytes, "pptx": make_pptx, "pdf": lambda: pdf_bytes("demo@example.org"),
            "csv": lambda: b"name,mail\nrow,demo@example.org\n"}[suffix]()
    ir = ingest_document(data, EXT_TO_FORMAT["." + suffix], sandbox=workspace._sandbox)
    values = fp.texts(ir)
    gold = [(i, 0, len(v), "PERSON") for i, v in enumerate(values) if v == "Fixture Author"]
    result = fp.measure(workspace, workspace._sandbox, "file." + suffix, data, values, gold, {"PERSON"})
    assert result["status"] == "MEASURED"
    if suffix == "docx":
        assert gold and result["counts"]["ALL"]["full"] == 1
