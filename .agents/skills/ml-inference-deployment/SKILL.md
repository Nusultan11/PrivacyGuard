---
name: ml-inference-deployment
description: Integrate and run a qualified recognition model locally and offline in the PrivacyGuard detection pipeline. Use when loading, packaging, or validating model files, adapting model output to Presidio recognizer results, handling model failure, long documents, batching, threads, memory, or start-up time, or optimizing CPU inference on Windows.
---

# ML Inference and Deployment

## Activate when

- A model is added to, changed in, or optimized inside the runtime. Only models accepted under `QR-07`.

## Rules

1. Load from the program folder only. Verify the combined SHA-256 of every file before load; missing, altered, or extra files stop detection with a stable code.
2. No network: no hub IDs, `local_files_only=True`, `HF_HUB_OFFLINE=1`, telemetry off. Never call loaders that download (`SR-01`).
3. Prefer `safetensors` or ONNX. Never unpickle untrusted files; `torch.load` only with `weights_only=True`.
4. Validate every result: integer offsets within the segment, mapped entity, finite score. Invalid output, exception, or missing artifacts block the segment (`PR-07`, `SR-12`). Never fall back silently to rules only.
5. Long segments: overlapping windows, union merge. Tokenizer truncation that drops text is a defect.
6. Load once per process; batch segments; cap intra-op threads so the model and the 2-thread job executor do not oversubscribe the CPU.
7. CPU first. Use ONNX Runtime dynamic int8 for transformers only after re-measurement shows `QR-07` still holds.
8. Measure cold start, characters per second, and peak RSS with `evaluation/load_app.py` against the previous commit on the same host (`QR-10`).
9. Runtime packages go through `installer/runtime-requirements.in` and `lock.py` with hashes, binary wheels only. Training packages stay out.
10. Keep third-party loggers that may echo input disabled (`SR-11`). `privacyguard.doctor` checks the model with built-in sample text.

## Critical failure modes

- Model download at first run; GPU or server requirement.
- Offsets computed on normalized or truncated text.
- Optimization accepted on speed alone.

## Done when

Tests cover missing, altered, and extra files, inference exceptions, and invalid offsets; rule findings are unchanged (`evaluation/detection_snapshot.py`); the installed program passes `QR-09`.

Sources: Presidio NLP engine docs; ONNX Runtime quantization guide; PyTorch serialization notes (`weights_only`); Hugging Face Hub offline mode docs.
