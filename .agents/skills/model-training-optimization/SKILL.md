---
name: model-training-optimization
description: Select a pretrained base and train, fine-tune, tune, or compress a PrivacyGuard recognition model on admitted data. Use when choosing a base model or training strategy, configuring objectives or hyperparameters, handling rare entities, diagnosing unstable training, picking checkpoints or thresholds, or applying quantization, pruning, or distillation.
---

# Model Training and Optimization

## Activate when

- A task trains, fine-tunes, tunes, or compresses a model. First confirm the decision in `ml-engineering`.

## Procedure

1. Admit the base: licence permits redistribution in the installer; training data documented. Reject components trained on auto-labeled, synthetic, or unknown labels (D-02, `QR-02`). An encoder pretrained on unlabeled natural text requires a recorded `D-*` decision.
2. Choose the cheapest strategy: existing small pipeline (spaCy tok2vec) → fine-tune a small multilingual encoder → parameter-efficient tuning only when memory is the constraint → from scratch only without an admissible base.
3. Train only on `training`; select checkpoints, early stopping, hyperparameters, and thresholds only on `development` (`QR-03`). Fix and record seeds.
4. Rare entities: report per class; use a contrast class against false names. Do not oversample by templates or name substitution (`QR-02`).
5. Diagnose before tuning. Training loss falls, development flat: overfit or memorized names. Both poor: label noise, then capacity. Unstable: learning rate, batch size, gradient clipping.
6. Run extra seeds only when the decision margin is below observed seed variance.
7. Stop when two consecutive changes gain less than seed variance, or when cost exceeds the `ml-engineering` estimate.
8. Compress only for a measured size or latency problem. Re-measure development and test; `QR-07` must still hold. Distilling from a teacher's outputs is machine annotation: prohibited.
9. Keep only the selected checkpoint. Delete work directories; they hold dataset text.

## Critical failure modes

- Choosing a seed, epoch, or threshold by test score.
- Training text overlapping repository fixtures or test splits.
- Reporting development scores as quality evidence.

## Done when

Training command, config hash, seed, data IDs, selected checkpoint, and development results are recorded (`mlops-reproducibility`).

Sources: Dodge et al., arXiv:2002.06305 (fine-tuning seed variance); Mosbach et al., ICLR 2021; spaCy training documentation; Hugging Face token classification guide.
