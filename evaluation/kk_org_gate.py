"""Fit a nonlexical ORGANIZATION verifier using public KazNERD cross-fit errors."""
import base64
import hashlib
import json
import sys
import zlib
from pathlib import Path

import numpy as np


def vector(text, start, end, confidence):
    if not 0 <= start < end <= len(text) or not .7 <= confidence <= 1:
        raise ValueError("invalid proposal")
    span = text[start:end]
    words = span.split()
    if not words:
        raise ValueError("empty proposal")
    left, right = text[:start].split(), text[end:].split()
    return [1., (confidence - .85) * 6, min(len(words), 6) / 6, min(len(span), 50) / 50,
            len(words) == 1, span.isupper(), "-" in span, any(x.isdigit() for x in span),
            any("a" <= x <= "z" for x in span.lower()), words[0][0].isupper(),
            sum(w[0].isupper() for w in words) / len(words), words[-1].islower(),
            any(c in span for c in '"«»'), not left, not right,
            bool(left and left[-1][0].isupper()), bool(right and right[0][0].isupper()),
            bool(right and right[0][0].isalpha()), bool(left and left[-1].endswith((",", ":"))),
            span.lower().endswith(("ның", "нің", "дың", "дің", "тың", "тің")),
            any(c in span.lower() for c in "әғқңөұүһі")]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def prepare(work, root, *, context=None):
    import kk_org_oof as oof
    import provenance

    receipt = json.loads((Path(__file__).parents[1] / "docs/quality/ml/kk-org-v10-20261219/training.json").read_bytes())
    pins = {key: receipt["runs"]["enriched/" + key]["output_sha256"] for key in "ab"}
    _, rows, _ = oof.load(work)
    folder = root / "enriched"
    oof.replay(rows, folder, pins)
    data = []
    for key in pins:
        origin = provenance.require_parent_integrity(folder / key, allow_research=False)
        if origin["source"] or origin["settings"]["revision"] != oof.REV:
            raise ValueError("unexpected fold origin")
        for i, spans in json.loads((folder / (key + "-pred.json")).read_bytes()).items():
            row = rows[int(i)]
            for a, b, score in spans:
                label = int(oof.overlap((a, b), oof.gold(row)))
                data.append([*vector(row["text"], a, b, score), label])
                if context is not None:
                    context.append(context_ids(row["text"], a, b))
    matrix = np.asarray(data, dtype="<f4")
    if matrix.shape != (1196, 22) or matrix[:, -1].sum() != 935 or not np.isfinite(matrix).all():
        raise ValueError("unexpected cross-fit support")
    return matrix


def design(x, mode):
    if mode == "cpu":
        return x
    if mode == "gpu":
        a, b = np.triu_indices(x.shape[1] - 1, 1)
        return np.column_stack((x, x[:, a + 1] * x[:, b + 1]))
    if mode == "tpu":
        rng = np.random.default_rng(121)
        w = rng.normal(0, .55, (x.shape[1], 128)).astype(np.float32)
        return np.column_stack((x, np.cos(x @ w)))
    raise ValueError("unknown hardware")


def fit(blob, checksum, mode, output):
    import jax
    import jax.numpy as jnp

    data = zlib.decompress(base64.b64decode(blob))
    if sha(data) != checksum:
        raise ValueError("training digest")
    mat = np.frombuffer(data, dtype="<f4").reshape(1196, 22)
    device = jax.devices(mode)[0]
    x = jax.device_put(design(mat[:, :-1], mode), device)
    y = jax.device_put(mat[:, -1], device)

    def loss(w):
        z = x @ w
        return (jnp.logaddexp(0., z) - y * z).mean() + .002 * (w[1:] ** 2).sum()

    def step(_, w):
        return w - .08 * jax.grad(loss)(w)

    with jax.default_device(device):
        weights = jax.lax.fori_loop(0, 2000, step, jnp.zeros(x.shape[1], dtype=jnp.float32))
        value = float(loss(weights))
    host = np.asarray(weights, dtype="<f4")
    if not np.isfinite(host).all() or not np.isfinite(value) or weights.device.platform != mode:
        raise ValueError("invalid run")
    result = dict(input_sha256=checksum, backend=mode, hardware=device.device_kind,
                  jax=jax.__version__, loss=value, weights=host.tolist(), sha256=sha(host.tobytes()))
    output.write_text(json.dumps(result), encoding="utf8")
    print(mode, device.device_kind, value, result["sha256"])


def worker_source(data, mode):
    source = Path(__file__).read_text(encoding="utf8")
    worker = source[:source.index("def vector")] + source[source.index("def sha"):source.index("def prepare")]
    worker += source[source.index("def design"):source.index("def worker_source")]
    payload = base64.b64encode(zlib.compress(data)).decode()
    return worker + f"fit('{payload}', '{sha(data)}', '{mode}', Path('v11-{mode}.json'))\n"


def bundle(work, root, out):
    data = prepare(work, root).tobytes()
    out.mkdir(parents=True, exist_ok=False)
    for mode in ("cpu", "gpu", "tpu"):
        script = worker_source(data, mode)
        folder = out / mode
        folder.mkdir()
        path = folder / "worker.py"
        path.write_text(script, encoding="utf8", newline="\n")
        print(mode, sha(path.read_bytes()))
    print("matrix", sha(data))


def context_ids(text, a, b):
    """Hash affixes in the head, first word and immediate context into a local sparse vector."""
    words = text[a:b].casefold().split()
    left = ("^ " + text[:a].casefold()).split()[-1]
    right = (text[b:].casefold() + " $").split()[0]
    return [int(sha(f"{i}/{j}/{token}".encode())[:4], 16)
            for i, word in enumerate((words[0], words[-1], left, right))
            for j, token in enumerate((word[:3], word[:5], word[-3:], word[-5:]))]


def fit_context(matrix, indices, path):
    """Train a regularized residual on sparse features. Keep even hashed affixes local."""
    ids = np.asarray(indices)
    x, y = matrix[:, :-1].astype(float), matrix[:, -1]
    if ids.shape != (len(y), 16):
        raise ValueError("context alignment")
    w = np.zeros(21)
    sparse = np.zeros(65536)
    for _ in range(800):
        logits = x @ w + sparse[ids].sum(axis=1)
        error = (1 / (1 + np.exp(-logits)) - y) / len(y)
        w -= .2 * (x.T @ error + .004 * w)
        sparse *= 1 - 2 * .001
        np.add.at(sparse, ids, -2 * error[:, None])
    weights = np.concatenate((w, sparse)).astype("<f4")
    if not np.isfinite(weights).all():
        raise ValueError("nonfinite context model")
    data = weights.tobytes()
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError("different context artifact")
    else:
        with path.open("xb") as stream:
            stream.write(data)
    return weights


def result(path, matrix_sha, mode):
    report = json.loads(path.read_bytes())
    weights = np.asarray(report["weights"], dtype="<f4")
    width = design(np.zeros((1, 21), dtype=np.float32), mode).shape[1]
    if (report["input_sha256"] != matrix_sha or report["backend"] != mode
            or weights.shape != (width,) or not np.isfinite(weights).all() or not np.isfinite(report["loss"])
            or report["sha256"] != sha(weights.tobytes())):
        raise ValueError("invalid gate receipt")
    return report


def select(text, base, protected, proposals, mode, weights, *, guarded=False):
    from kk_org_fusion import overlap

    kept = list(base)
    occupied = [(a, b) for a, b, _ in (*protected, *base)]
    for a, b, score in proposals:
        if overlap((a, b), occupied):
            continue
        if guarded and (len(text[a:b].split()) < 2 or score < .90):
            continue
        x = np.array([vector(text, a, b, score)], dtype=np.float32)
        if mode == "context":
            logit = (x @ weights[:21])[0] + weights[21:][context_ids(text, a, b)].sum()
        else:
            logit = (design(x, mode) @ weights)[0]
        if logit >= np.log(7. / 3 if guarded else 9.):
            kept.append([a, b, score])
            occupied.append((a, b))
    return sorted(kept)


def screen(work, root, folder, cache, output, modes):
    import platform
    import real_data
    from kk_org_fusion import ai_rows, inputs, changed_application, measure, ORG
    from kk_org_oof import digest

    indices = []
    features = prepare(work, root, context=indices)
    matrix = features.tobytes()
    matrix_sha = sha(matrix)
    source = Path(__file__).parents[1] / "docs/quality/ml/kk-org-v10-20261219"
    previous = json.loads((source / "development.json").read_bytes())
    train = json.loads((source / "training.json").read_bytes())
    if real_data.rule_inventory() != previous["rule_inventory_sha256"]:
        raise ValueError("different rules")
    data = inputs(work)[16000:] + ai_rows(work)
    labels = ["kaznerd-valid"] * 10980 + json.loads((cache / "v10-domains.json").read_bytes())
    before, base = (json.loads((cache / f"v10-{k}.json").read_bytes()) for k in ("raw", "base"))
    data_path = root / "repair-dev.json"
    if sha(data_path.read_bytes()) != train["runs"]["repair"]["output_sha256"]:
        raise ValueError("unverified repair output")
    proposals = json.loads(data_path.read_bytes())
    focus = (root / "focus-dev.json").read_bytes()
    if sha(focus) != train["runs"]["focus"]["output_sha256"]:
        raise ValueError("unverified focus output")
    consensus = [[s for s in repair if any(s[:2] == f[:2] for f in other)]
                 for repair, other, domain in zip(proposals, json.loads(focus), labels, strict=True) if domain]
    if digest(before) != previous["runs"]["V6f"]["proposals"]:
        raise ValueError("unverified baseline proposals")
    rows = [(row, domain, old, findings, preds) for row, domain, old, findings, preds
            in zip(data, labels, before, base, proposals, strict=True) if domain]
    if len(rows) != 13759:
        raise ValueError("unexpected cohort size")
    data, labels, before, base, proposals = zip(*rows)

    def metrics(values):
        scores = {}
        for key in sorted(set(labels)) + ["AI"]:
            subset, pred = zip(*[(row, value) for row, value, domain in zip(data, values, labels, strict=True)
                                 if domain == key or (key == "AI" and domain != "kaznerd-valid")])
            scores[key] = {cat: measure(subset, pred, cat) for cat in (ORG, "PERSON")}
        return scores
    baseline = metrics(base)
    if any(v != previous["runs"]["V6f"][k] for k, v in baseline.items()):
        raise ValueError("application baseline mismatch")
    receipt = {k: previous[k] for k in ("privacyguard", "policy", "rule_inventory_sha256", "datasets", "corpus")}
    receipt.update(git=real_data.git_state(), python=platform.python_version(), platform=platform.platform(),
                   matrix_sha256=matrix_sha, runs={}, method="Development-only mixed document replay, V10 repair proposals",
                   command="python evaluation/kk_org_gate.py score <v8> <v10> <bundle> <cache> <output> " + " ".join(modes))
    receipt["scores"] = {}

    def models(mode):
        if mode == "context":
            weights = fit_context(features, indices, folder / "context.f32")
            checksum = sha(weights.tobytes())
            yield "local", dict(backend=mode, sha256=checksum, artifact_sha256=checksum,
                                indices_sha256=sha(np.asarray(indices, dtype="<u2").tobytes()),
                                numpy=np.__version__), weights
            return
        worker = (folder / mode / "worker.py").read_text(encoding="utf8")
        if worker != worker_source(matrix, mode):
            raise ValueError("worker mismatch")
        for provider in ("kaggle", "colab"):
            if provider == "kaggle":
                path = folder / ("kaggle-" + mode) / ("v11-" + mode + ".json")
                if not path.exists():
                    continue
                directory = folder / ("pulled-" + mode)
                meta = json.loads((directory / "kernel-metadata.json").read_bytes())
                if (meta["id"] != f"nurs2005/pg-oof-v11-{mode}-1221"
                        or not meta["is_private"] or meta["enable_internet"]
                        or meta["enable_gpu"] != (mode == "gpu") or meta["enable_tpu"] != (mode == "tpu")
                        or next(directory.glob("*.py")).read_text(encoding="utf8") != worker):
                    raise ValueError("Kaggle source or settings mismatch")
            else:
                path = folder / ("colab-" + mode + ".json")
                if not path.exists():
                    continue
            run = result(path, matrix_sha, mode)
            weights = np.asarray(run.pop("weights"), dtype=np.float32)
            run.update(worker_sha256=sha(worker.encode()), artifact_sha256=sha(path.read_bytes()))
            if provider == "kaggle":
                run["kernel"] = meta["id"] + "/1"
            yield provider, run, weights

    for mode in modes:
        for provider, run, weights in models(mode):
            receipt["runs"][provider + "-" + mode] = run
            if run["sha256"] in receipt["scores"]:
                continue
            scores = receipt["scores"][run["sha256"]] = {}
            for policy in ("standalone", "guarded", "consensus"):
                extra = consensus if policy == "consensus" else proposals
                after = [select(row["text"], old, findings, spans, mode, weights, guarded=policy != "standalone")
                         for row, old, findings, spans in zip(data, before, base, extra, strict=True)]
                output_rows, count = changed_application(data, base, before, after)
                measured = metrics(output_rows)
                scores[policy] = dict(replayed=count, changes={
                    key: {cat: values for cat, values in cats.items() if values != baseline[key][cat]}
                    for key, cats in measured.items() if cats != baseline[key]})
                print(provider, mode, policy, count, [(k, measured[k][ORG]["residual_mentions"],
                      measured[k][ORG]["precision"], measured[k]["PERSON"]["residual_mentions"])
                      for k in ("kaznerd-valid", "kk-official-news", "AI")])
        if not any(run["backend"] == mode for run in receipt["runs"].values()):
            raise ValueError("no trained verifier")
    with output.open("x", encoding="utf8", newline="\n") as stream:
        json.dump(receipt, stream, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    if sys.argv[1] == "score":
        screen(*map(Path, sys.argv[2:7]), sys.argv[7:])
    else:
        bundle(*map(Path, sys.argv[1:]))
