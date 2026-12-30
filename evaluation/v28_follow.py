"""Controlled continuation probes and independent export of the masked arm."""
import json
import shutil
import sys
from pathlib import Path

import v28 as v
import v28_runtime as rt
from v28 import pv


def graph(root, arm):
    from safetensors.torch import load_file
    from v28_export import Graph, load, encoder
    model = Graph(encoder(), load(root, "span")[0])
    record = pv.require_parent_integrity(root/arm, allow_research=False)
    meta = v.read(root/"tune.json")["models"][arm]
    v.require(pv.file_sha256(root/arm/pv.FILE) == meta["provenance"] and
              record["artifact"]["sha256"] == meta["sha256"], "PIN")
    state = load_file(root/arm/"delta.safetensors")
    required = {k for k, p in model.named_parameters() if k.startswith("head.") or
                (arm != "continued" and k.startswith(tuple(f"model.encoder.layer.{i}." for i in (5, 6, 7))))}
    v.require(set(state) == required, "PARAMETERS")
    model.load_state_dict(state, strict=False)
    return model.eval(), record


def run(root):
    import torch
    from v28_export import tensors, Tokenizer, quantize_embeddings_per_row
    from v28_tune import ARMS
    from v28_dev import finish
    v.verify()
    tok = Tokenizer.from_file(str(v.BASE/"tokenizer.json"))
    rows, _ = v.select(False)
    texts = [r["text"] for r in rows]
    predictions = {}
    for arm in ARMS:
        model, source = graph(root, arm)
        model.cuda()
        out = [[] for _ in rows]
        with torch.no_grad():
            for group in rt.batches(texts):
                lines, args = tensors(tok, [t for _, _, t in group])
                rt.collect(out, group, lines, model(*args).cpu().numpy())
        predictions[arm] = [sorted(line) for line in out]
        model.cpu()
        print(arm, flush=True)
    target = root/"follow"
    target.mkdir()
    exports = {}
    for name, stage in (("fp32", "export"), ("int8", "quantize")):
        folder = target/name
        folder.mkdir()
        path = folder/"model.onnx"
        if name == "fp32":
            names = ["ids", "mask", "first", "last"]
            axes = {key: {0: "batch", 1: "pieces" if i < 2 else "words"} for i, key in enumerate(names)}
            torch.onnx.export(model, tuple(x.cpu() for x in args), str(path), input_names=names,
                              output_names=["scores"], dynamic_axes={**axes, "scores": {0: "batch", 1: "words",
                              2: "words"}}, opset_version=17, dynamo=False)
        else:
            quantize_embeddings_per_row(target/"fp32/model.onnx", path)
        shutil.copyfile(v.BASE/"tokenizer.json", folder/"tokenizer.json")
        pv.stamp(folder, pv.derive(stage, source=source, settings=dict(variant=name,
                 code=pv.file_sha256(Path(__file__)), opset=17)))
        source = pv.require_parent_integrity(folder, allow_research=False)
        exports[name] = dict(sha256=source["artifact"]["sha256"], provenance=pv.file_sha256(folder/pv.FILE),
                             bytes=sum(p.stat().st_size for p in folder.iterdir()), model=pv.file_sha256(path),
                             ancestry=pv.assess(source)["ancestry_status"])
        print(exports[name], flush=True)
    (target/"export.json").write_text(json.dumps(exports))
    for k in rt.PINS:
        rt.PINS[k] = exports[k]["sha256"]
        predictions[k] = rt.session(target, k)(texts)
    v.ARMS.update(dict.fromkeys(ARMS, v.CORE+v.EXTRA))
    predictions["span"] = predictions["masked"]
    finish(target, rows, predictions, "probes.json")
    report = v.read(target/"probes.json")
    for cell in report["cells"].values():
        del cell["arms"]["span"]
    (target/"probes.json").write_text(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
