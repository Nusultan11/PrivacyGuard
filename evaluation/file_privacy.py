"""Private installed Workspace measurements. Never serialize document content or error details."""
import argparse
import hashlib
import json
import platform
import re
import sys
import tempfile
from collections import Counter
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
DIAGNOSTICS = ("cap-us-court-r2-dev-20261214", "kk-fresh-dev-r2-20261217", "ru-admin-reselect-20261202")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def check(ok, code):
    if not ok:
        raise ValueError(code)


def lines(doc):
    """Project registered text into TXT, retaining offsets across CRLF and empty lines."""
    values, gold = [], []
    for i, segment in enumerate(doc.segments):
        for line in re.finditer(r"[^\r\n]*(?:\r\n?|\n|$)", segment.text):
            if line.start() == len(segment.text) and segment.text and segment.text[-1] not in "\r\n":
                break
            value = line.group().rstrip("\r\n")
            for j, start, end, label, _ in doc.mentions:
                if i == j and line.start() <= start < end <= line.start() + len(value):
                    gold.append((len(values), start - line.start(), end - line.start(), label))
            values.append(value)
    check(len(gold) == len(doc.mentions) and not doc.uncertain, "INCOMPLETE_GOLD")
    return values, gold


def score(values, gold, predictions, masks, output, labels):
    """Directional overlap as in real_data. Full protection also requires final-file absence."""
    normalized = "\n".join(output).casefold()
    counts = {}
    for category in sorted(set(labels) | {"ALL"}):
        g = [row for row in gold if category in ("ALL", row[3])]
        p = [row for row in predictions if row[3] in labels and category in ("ALL", row[3])]
        c = Counter(gold=len(g), predicted=len(p), chars=sum(map(len, values)), full=0, found=0, exact=0)
        repeated = {}
        hit = set()
        for i, a, b, label in g:
            same = [r for r in predictions if r[0] == i and r[1] < b and a < r[2]]
            typed = [r for r in same if r[3] == label]
            hit.update(typed)
            c["found"] += bool(typed)
            c["exact"] += (i, a, b, label) in typed
            c["boundary"] += bool(typed) and (i, a, b, label) not in typed
            c["wrong_type"] += bool(same) and not typed
            c["miss"] += not same
            intervals = sorted((max(a, s), min(b, e)) for j, s, e in masks if j == i and s < b and a < e)
            cursor = a
            for s, e in intervals:
                if s > cursor:
                    break
                cursor = max(cursor, e)
            remains = values[i][a:b].casefold() in normalized
            c["residual"] += remains
            c["partial"] += bool(intervals) and cursor < b
            c["unmasked"] += not intervals
            c["policy_gap"] += bool(same) and not intervals
            protected = cursor == b and not remains
            c["full"] += protected
            repeated.setdefault((label, values[i][a:b].casefold()), []).append(protected)
        c["repeat_values"] = sum(len(flags) > 1 for flags in repeated.values())
        c["inconsistent_coverage"] = sum(any(flags) and not all(flags) for flags in repeated.values())
        c.update(correct=len(hit), fp=len(p) - len(hit), positive=int(bool(g)),
                 clean=int(bool(g) and c["full"] == len(g)))
        counts[category] = dict(c)
    return counts


def spans(analysis):
    from privacyguard.policies import Action
    pred, masks = [], []
    for i, (_, decision) in enumerate(analysis.decisions):
        for span in decision.spans:
            f = span.finding
            pred.append((i, f.start, f.end, f.entity_type))
            if span.action in (Action.TOKENIZE, Action.MASK):
                masks.append((i, f.start, f.end))
    return pred, masks


def texts(ir):
    check(ir.complete, "PARTIAL")
    return [el.segment.text for el in ir.elements]


def measure(workspace, sandbox, name, data, values, gold, labels, review=None):
    from privacyguard import protection
    from privacyguard.ingestion import ingest_document
    from e2e_doc_quality import REVERSIBLE_FORMATS, EXT_TO_FORMAT
    fmt = EXT_TO_FORMAT[Path(name).suffix.lower()]
    session = None
    stage = "EXTRACTION"
    try:
        check(texts(ingest_document(data, fmt, sandbox=sandbox)) == values, "SOURCE_MISMATCH")
        stage = "ANALYSIS"
        session = workspace.analyze(name, data)
        check(texts(session.document) == values, "SOURCE_MISMATCH")
        pred, _ = spans(session.analysis)
        if review is not None:
            stage = "REVIEW"
            review(workspace, session)
        stage = "POLICY"
        reversible = fmt in REVERSIBLE_FORMATS
        masks = []
        original = workspace._render
        verify = workspace._verify

        def observe(current, reviewed, labels):
            nonlocal stage
            stage = "RENDER"
            edits, expected = original(current, reviewed, labels)
            for i, (path, _) in enumerate(reviewed.decisions):
                masks.extend((i, a, b) for a, b, _ in edits.get(path, ()))
            stage = "EXPORT"
            return edits, expected

        def verify_file(*args, **kwargs):
            nonlocal stage
            stage = "VERIFY"
            verify(*args, **kwargs)
            stage = "VERIFIED"

        with patch.object(workspace, "_render", observe), patch.object(workspace, "_verify", verify_file):
            product = workspace.protect(session.session_id, reversible=reversible)
        check(stage == "VERIFIED", "MISSING_VERIFICATION")
        stage = "VERIFY"
        check(product.content and Path(product.name).suffix.lower() == Path(name).suffix.lower(),
              "INVALID_EXPORT")
        output = texts(ingest_document(product.content, fmt, sandbox=sandbox))
        counts = score(values, gold, pred, masks, output + [product.name], labels)
        restore = "NA"
        if reversible and protection.LABEL.search("\n".join(output)):
            restore = "FAILED"
            try:
                restored = workspace.restore(product.name, product.content, record_id=product.record_id)
                if texts(ingest_document(restored.content, fmt, sandbox=sandbox)) == values:
                    restore = "PASS"
            except Exception:
                pass
        return dict(status="MEASURED", restore=restore, counts=counts)
    except Exception:
        return dict(status=stage + "_FAILED")
    finally:
        if session is not None:
            workspace.close(session.session_id)


def build(runtime):
    import privacyguard
    import real_data
    from doc_quality import _active_model_digests
    from privacyguard.policies import POLICY_VERSION
    package = Path(privacyguard.__file__).parent.resolve()
    check(package.is_relative_to(runtime.resolve()), "NOT_INSTALLED")

    def tree(folder):
        return digest({p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in sorted(folder.rglob("*")) if p.is_file() and "__pycache__" not in p.parts
                       and p.suffix != ".pyc"})

    return dict(privacyguard=privacyguard.__version__, policy=POLICY_VERSION,
                rule_inventory_sha256=real_data.rule_inventory(), models=_active_model_digests(),
                python=platform.python_version(), platform=platform.platform(), git=real_data.git_state(),
                package=tree(package), runtime=tree(runtime),
                evaluation={p: hashlib.sha256((ROOT / "evaluation" / p).read_bytes()).hexdigest()
                            for p in ("file_privacy.py", "annotation.py", "real_data.py", "doc_quality.py",
                                      "e2e_doc_quality.py", "datasets.json", "models.json")})


def run(runtime, folder, limit):
    import annotation
    import real_data
    from privacyguard import protection, detection
    from privacyguard.storage import CloudStorage, resolve_storage_root
    from e2e_doc_quality import _build_sandbox
    registry = {d["id"]: d for d in real_data.load_registry()["datasets"]}
    storage = CloudStorage(resolve_storage_root(None, repo_root=ROOT))
    sandbox = _build_sandbox(runtime)
    info = build(runtime)
    folder = annotation.local(folder)
    folder.mkdir(parents=True, exist_ok=False)
    check(limit > 0, "INVALID_LIMIT")
    rows, sources, inventory = [], {}, []
    for key in DIAGNOSTICS:
        entry = registry[key]
        real_data.check_admission(entry)
        check(entry["role"] == "reference" and entry["format"] == annotation.AGENT_FORMAT
              and entry["annotation"]["self_verified"] and real_data.private_release(entry), "NOT_DIAGNOSTIC")
        docs = real_data.registered_samples(entry, real_data.fetch(entry, None, storage=storage))
        sources[key] = entry["sha256"]
        check(len(docs) >= limit, "SHORT_PANEL")
        for doc in docs[:limit]:
            values, gold = lines(doc)
            data = "\n".join(values).encode()
            uid = "d" + str(len(rows))
            check(doc.targets == {"PERSON", "ORGANIZATION"}, "UNEXPECTED_SCOPE")
            row = dict(dataset=key, language=doc.language, domain=doc.domain, format="txt", evidence="R2",
                       group=digest([key, doc.source_group]), id=uid)
            inventory.append(dict(document_id=uid, source_record=uid + ".txt", source_group="g" + row["group"],
                                  source_sha256=hashlib.sha256(data).hexdigest(), language=doc.language,
                                  domain=doc.domain, segments=values))
            annotation.publish_local(folder / (uid + ".txt"), data)
            rows.append((row, values, gold, data, doc.targets))
    blank = annotation.encode(dict(format=annotation.FORMAT, documents=inventory,
                                   categories=["PERSON", "ORGANIZATION"]))
    annotation.inventory(blank)
    annotation.publish_local(folder / "inventory.json", blank)
    init = detection.Detector.__init__

    def rules(self, *args, **kwargs):
        init(self, *args, **dict(kwargs, ner_model=None))

    for arm in ("rules", "shipped"):
        with tempfile.TemporaryDirectory() as tmp, (
                patch.object(detection.Detector, "__init__", rules) if arm == "rules" else nullcontext()):
            workspace = protection.Workspace(Path(tmp) / "vault", sandbox=sandbox)
            for row, values, gold, data, labels in rows:
                row[arm] = measure(workspace, sandbox, "document.txt", data, values, gold, labels)
                print(arm, row["id"], row[arm]["status"], flush=True)
    check(build(runtime) == info, "BUILD_CHANGED")
    result = dict(build=info, sources=sources, limit=limit, inventory=annotation.digest(blank),
                  method="automatic registered TXT projection, paired rules vs shipped, R2 diagnostic",
                  command=f"python evaluation/file_privacy.py RUNTIME PRIVATE --limit {limit}",
                  rows=[r[0] for r in rows])
    annotation.publish_local(folder / "counts.json", annotation.encode(result))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("runtime", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--limit", type=int, default=8)
    args = parser.parse_args()
    from confirmation import install
    try:
        install(args.runtime)
        run(args.runtime, args.folder, args.limit)
    except (Exception, SystemExit) as error:
        import traceback
        print(type(error).__name__, [(Path(f.filename).name, f.lineno) for f in traceback.extract_tb(error.__traceback__)])
        sys.exit(1)
