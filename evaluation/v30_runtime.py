"""Offline ONNX research adapter for V30 unified multilingual contextual span models.

Supports temperature-scaled calibrated DP decoding, vocab-pruned tokenizers, and FP16/INT8 artifacts.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np

import provenance as pv
import v30 as v


def _batches(texts: list[str], batch_size: int = 32):
    parts = [
        (i, m.start() + a, t)
        for i, text in enumerate(texts)
        for m in re.finditer(r"[^\r\n]+", text)
        for a, t in v.chunks(m.group())
    ]
    parts.sort(key=lambda p: len(p[2]))
    for j in range(0, len(parts), batch_size):
        yield parts[j : j + batch_size]


def session(
    folder: Path,
    *,
    expected_sha256: str | None = None,
    thresholds: tuple[float, float, float] | None = None,
    temperature: float | None = None,
    threads: int = 2,
):
    import onnxruntime as ort
    from tokenizers import Tokenizer

    record = pv.require_parent_integrity(folder, allow_research=False)
    if expected_sha256 is not None:
        v.require(record["artifact"]["sha256"] == expected_sha256, "PIN_MISMATCH")
    cfg = v.read(folder / "span_config.json")
    tau = tuple(thresholds) if thresholds is not None else tuple(cfg["thresholds"])
    temp = float(temperature) if temperature is not None else float(cfg.get("temperature", 1.0))
    pad_id = int(cfg.get("pad_id", 0))

    opt = ort.SessionOptions()
    opt.intra_op_num_threads = threads
    opt.inter_op_num_threads = 1
    opt.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    runtime = ort.InferenceSession(str(folder / "model.onnx"), opt, providers=["CPUExecutionProvider"])
    tok = Tokenizer.from_file(str(folder / "tokenizer.json"))

    def predict(texts: list[str]) -> list[list[tuple[int, int, str]]]:
        out = [[] for _ in texts]
        for group in _batches(texts):
            lines, ids, first, last = v.encode(tok, [t for _, _, t in group])
            feed = {}
            for key, seqs, pv_pad in (("ids", ids, pad_id), ("first", first, 0), ("last", last, 0)):
                a = np.full((len(seqs), max(len(s) for s in seqs)), pv_pad, dtype=np.int64)
                for i, seq in enumerate(seqs):
                    a[i, : len(seq)] = seq
                feed[key] = a
            feed["mask"] = (
                np.arange(feed["ids"].shape[1])[None, :] < np.array([len(s) for s in ids])[:, None]
            ).astype(np.int64)
            (scores,) = runtime.run(None, feed)
            v.require(np.isfinite(scores).all(), "NONFINITE")
            for (text_idx, offset, _), line, sc in zip(group, lines, scores, strict=True):
                out[text_idx].extend(
                    (a + offset, b + offset, k)
                    for a, b, k in v.decode_calibrated(line, sc, thresholds=tau, temperature=temp)
                )
        return [sorted(line) for line in out]

    return predict


def adapter(
    folder: Path,
    *,
    expected_sha256: str | None = None,
    thresholds: tuple[float, float, float] | None = None,
    temperature: float | None = None,
    threads: int = 2,
):
    from privacyguard import detection_ner as ner

    record = pv.require_parent_integrity(folder, allow_research=False)
    sha = record["artifact"]["sha256"]
    if expected_sha256 is not None:
        v.require(sha == expected_sha256, "PIN_MISMATCH")
    predict = session(folder, expected_sha256=sha, thresholds=thresholds, temperature=temperature, threads=threads)

    class UnifiedV30(ner.NerModel):
        entities = frozenset(v.LABELS[:2])
        require_upper = False
        sha256 = sha
        scope = "all"

        def __init__(self):
            self.cache = {}

        def applies_to(self, text: str) -> bool:
            return True

        def prefetch(self, texts):
            keys = list(dict.fromkeys(texts))
            self.cache = dict(zip(keys, predict(keys), strict=True))

        def release(self):
            self.cache.clear()

        def artifacts(self, text: str):
            raw = self.cache[text] if text in self.cache else predict([text])[0]
            entities = [ner._Entity(k, a, b) for a, b, k in raw if k in self.entities]
            return ner.NlpArtifacts(
                entities=entities,
                tokens=None,
                tokens_indices=[],
                lemmas=[],
                nlp_engine=None,
                language="xx",
                scores=[1.0] * len(entities),
            )

    return UnifiedV30()
