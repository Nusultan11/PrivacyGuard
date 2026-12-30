"""Offline research adapter. LOCATION stays auxiliary."""
import re

import v28 as v
from v28 import pv

PINS = {"int8": "427062af6e8858e6e5a398f4b154438a23acdd70cb9efc028f47bd5d60f725bc",
        "fp32": "9cd2c65c0878df3945188d0eea3529fbffd21755c9bab24f72f2fc7bfd0e6241"}


def batches(texts):
    parts = [(i, m.start()+a, t) for i, text in enumerate(texts)
             for m in re.finditer(r"[^\r\n]+", text) for a, t in v.chunks(m.group())]
    parts.sort(key=lambda p: len(p[2]))
    for j in range(0, len(parts), 32):
        yield parts[j:j+32]


def collect(out, group, lines, scores, bio=False):
    for (i, offset, _), line, z in zip(group, lines, scores, strict=True):
        out[i].extend((a+offset, b+offset, k) for a, b, k in v.decode(line, z, bio))


def session(root, name):
    import onnxruntime as ort
    from tokenizers import Tokenizer
    folder = root/name
    record = pv.require_parent_integrity(folder, allow_research=False)
    v.require(record["artifact"]["sha256"] == PINS[name] and
              pv.file_sha256(folder/pv.FILE) == v.read(root/"export.json")[name]["provenance"], "PIN")
    opt = ort.SessionOptions()
    opt.intra_op_num_threads = 2
    opt.inter_op_num_threads = 1
    runtime = ort.InferenceSession(str(folder/"model.onnx"), opt, providers=["CPUExecutionProvider"])
    tok = Tokenizer.from_file(str(folder/"tokenizer.json"))

    def predict(texts):
        import numpy as np
        out = [[] for _ in texts]
        for group in batches(texts):
            lines, ids, first, last = v.encode(tok, [t for _, _, t in group])
            feed = {}
            for key, seqs in (("ids", ids), ("first", first), ("last", last)):
                a = np.zeros((len(seqs), max(map(len, seqs))), dtype=np.int64)
                for i, seq in enumerate(seqs):
                    a[i, :len(seq)] = seq
                feed[key] = a
            feed["mask"] = (np.arange(feed["ids"].shape[1])[None, :] <
                            np.array(list(map(len, ids)))[:, None]).astype(np.int64)
            scores, = runtime.run(None, feed)
            v.require(np.isfinite(scores).all(), "NONFINITE")
            collect(out, group, lines, scores)
        return [sorted(line) for line in out]
    return predict


def adapter(root):
    from privacyguard import detection_ner as ner
    predict = session(root, "int8")

    class Unified(ner.NerModel):
        entities = frozenset(v.LABELS[:2])
        require_upper = False
        sha256 = PINS["int8"]
        scope = "all"

        def __init__(self):
            self.cache = {}

        def applies_to(self, text):
            return True

        def prefetch(self, texts):
            keys = list(dict.fromkeys(texts))
            self.cache = dict(zip(keys, predict(keys), strict=True))

        def release(self):
            self.cache.clear()

        def artifacts(self, text):
            raw = self.cache[text] if text in self.cache else predict([text])[0]
            entities = [ner._Entity(k, a, b) for a, b, k in raw if k in self.entities]
            return ner.NlpArtifacts(entities=entities, tokens=None, tokens_indices=[], lemmas=[], nlp_engine=None,
                                    language="xx", scores=[1.]*len(entities))

    return Unified()
