"""Export the preselected span head with its frozen encoder. Verify both conversions."""
import json
import shutil
import sys
from pathlib import Path

import torch
from safetensors.torch import load_file

import v28 as v
from v28 import pv
from v28_train import Head, features, encoder, tensors, Tokenizer
from train_transformer import quantize_embeddings_per_row


class Graph(torch.nn.Module):
    def __init__(self, model, head):
        super().__init__()
        self.model, self.head = model, head

    def forward(self, ids, mask, first, last):
        return self.head(features(self.model, (ids, mask, first, last)))


def load(root, arm):
    folder = root/arm
    meta = v.read(root/"train.json")["models"][arm]
    record = pv.require_parent_integrity(folder, allow_research=False)
    v.require(pv.file_sha256(folder/pv.FILE) == meta["provenance"] and
              record["artifact"]["sha256"] == meta["sha256"], "HEAD")
    head = Head(arm == "bio")
    head.load_state_dict(load_file(folder/"head.safetensors"))
    return head.eval(), record


def export(root):
    v.verify()
    head, source = load(root, "span")
    model = Graph(encoder(), head).eval()
    tok = Tokenizer.from_file(str(v.BASE/"tokenizer.json"))
    texts = [r["text"] for r in v.select(True)[0][:4]]
    _, args = tensors(tok, texts)
    result = {}
    for arm, stage in (("fp32", "export"), ("int8", "quantize")):
        folder = root/arm
        folder.mkdir()
        path = folder/"model.onnx"
        if arm == "fp32":
            names = ["ids", "mask", "first", "last"]
            axes = {name: {0: "batch", 1: "pieces" if i < 2 else "words"} for i, name in enumerate(names)}
            torch.onnx.export(model, tuple(x.cpu() for x in args), str(path), input_names=names,
                              output_names=["scores"], dynamic_axes={**axes, "scores": {0: "batch", 1: "words",
                              2: "words"}}, opset_version=17, dynamo=False)
        else:
            quantize_embeddings_per_row(root/"fp32/model.onnx", path)
        shutil.copyfile(v.BASE/"tokenizer.json", folder/"tokenizer.json")
        pv.stamp(folder, pv.derive(stage, source=source, settings=dict(variant=arm,
                 code=pv.file_sha256(Path(__file__)), opset=17)))
        source = pv.require_parent_integrity(folder, allow_research=False)
        result[arm] = dict(sha256=source["artifact"]["sha256"], provenance=pv.file_sha256(folder/pv.FILE),
                           bytes=sum(p.stat().st_size for p in folder.iterdir()), model=pv.file_sha256(path),
                           ancestry=pv.assess(source)["ancestry_status"])
        print(arm, result[arm], flush=True)
    (root/"export.json").write_text(json.dumps(result))


if __name__ == "__main__":
    export(Path(sys.argv[1]))
