# Kazakh ORGANIZATION sequential transfer study

**Decision. Keep V6f in detection.v34.** All three target checkpoints remain research artifacts. Independent qualification is `NOT_EVALUATED`. The V11 reserve was used only by corpus leakage checks. No candidate was scored on it.

## Protocol

The starting revision is `86d4041`. [V12](../kk-org-v12-20261221/) found 84 of 91 KazNERD and 80 of 94 E1-AI complete organization misses in scope without an overlapping V6f proposal at the shipped threshold. The stage audit in this study distinguishes no winning ORGANIZATION token, a winning token lost before a decoded overlap, a decoded overlap below .70, and an accepted proposal missing from final findings. A token classification outcome alone cannot identify whether the model lacks a useful representation or whether supervision made another label win.

[V8](../kk-org-v8-20261218/) tested joint training and continuation with Russian and English examples. Base-model training improved some multilingual arms but lost KazNERD protection. Continued V6f joint training increased fresh R2 residuals from 36 to 45 in C3 relative to C1. [V9](../kk-org-v9-20261219/) tested span fusion, [V10](../kk-org-v10-20261219/) tested Kazakh error replay and positive-only Kazakh consensus transfer, and [V11](../kk-org-v11-20261221/) tested proposal verifiers. The V10 run called `transfer` added Kazakh consensus positives and is a distinct hypothesis from Russian and English source supervision.

The [driver](../../../../evaluation/kk_org_transfer.py) starts both controlled arms from the same V6f PyTorch artifact. The multilingual arm uses 1,500 Russian and 1,500 English rows in the first epoch. The Kazakh control uses 2,000 KazNERD and 1,000 Kazakh consensus rows. Both then use the identical 6,000 KazNERD and 3,000 consensus rows in a second epoch. Source and target selections in each arm are disjoint. A third arm adapts the registered historical trilingual V4 checkpoint on the same target phase. Its inherited exposure and optimization differ, so that arm tests practical checkpoint reuse. Only the first two arms control the starting weights and stage lengths.

Each dataset contributes equal numbers of rows with and without labelled ORGANIZATION spans, deterministically ranked by the SHA-256 of the exact text. A row without an organization can still contain a person, location or masked unknown region. Hard-negative upweighting uses the trainer's human-verification gate. Positive/negative row quotas and per-dataset quotas limit domination by a single source. Token and window counts can still differ. Hold the view, loss, learning rate, schedule, batch size, seed and .70 application threshold fixed.

## Source and annotation compatibility

All rows come from the [V12 refreshed corpus](../kk-org-v12-20261221/corpus-refresh.json). The driver verifies the corpus digest and current protected fingerprint, including the V11 reserve, before reading learning rows. It retains the prepared dataset, language, domain, coverage, offsets and uncertainty masks. Corpus preparation removes exact and near duplicates against development and protected text, blocks document leakage, and drops same-text conflicting labels. The reserve is outside all train, development and scoring inputs. Existing releases and their licence obligations remain in the [dataset register](../../../../evaluation/datasets.json).

| Resource | Use and limits |
| --- | --- |
| KazNERD | Complete human-labelled television news, CC BY 4.0. Keep the schema masks for categories such as FACILITY and PROJECT whose boundaries can contain a name. |
| Kazakh fresh consensus v2 | Calibrated E1-AI for legal and encyclopedia text. Keep unknown regions masked. Official documents and CC BY-SA text and teacher obligations are recorded. This is inherited and correlated supervision. |
| FactRuEval and Russian AI complete v3 | MIT human newswire and CC BY-SA 4.0 derived Russian multidomain supervision. Real context and contrast against non-organization labels transfer more directly than lexical surfaces. Russian AI labels share train data with their teachers. |
| UNER EWT and TAB ECHR | CC BY-SA 4.0 web text and MIT legal text. Their source schema and adjudication differ from KazNERD. Use existing label mappings and source caps. |
| CUAD and Enron business AI | CC BY 4.0 contracts and FERC correspondence distributed under the registered rights and teacher obligations. They add formal names and business context without implying complete human supervision or coverage of Kazakh contracts. |
| FewNERD and older Kazakh legal AI | Eligible sources held out of the V13 sampling recipe. FewNERD is already part of historical V4 learning. The older Kazakh legal labels previously increased false positives in V8 and would change the interpretation of the matched comparison. |
| WikiANN Kazakh | Partial supervision. No missing organization annotation is used as a negative. These auxiliary rows are excluded. |
| Other registered corpora | RusLawOD company projections and OpenNyAI role mappings are partial. The raw KZ legal collection is not deployable supervision. MAPA English and the selected US court register release cover pertinent domains under different annotation and leakage constraints. The other linked MAPA languages are translated and outside the register. Social-media and Wikipedia corpora would increase domain and schema imbalance in this controlled source phase. Alternative Russian v3 sampling views and Kazakh consensus releases share underlying text and must not be combined as independent supervision. |

The driver checks parent checkpoints by content digest. The local `parents/e5-v4` directory identifies the November 28 **trilingual** V4 by digest `7db8a1ee…`. The December 15 RU/EN-only organization encoder has a different identity. The V6f PyTorch checkpoint carries an immutable audit that predates V11. Current corpus freshness does not refresh inherited checkpoint evidence, so continuations are screened with research provenance. [Model register](../../../../evaluation/models.json)

## Reproduction

Use the pinned refreshed corpus and checkpoint artifacts and the local CUDA ML environment. The output directory is private and outside the repository. Repeat for `multilingual`, `control` and `historical`.

~~~powershell
$env:PYTHONPATH = 'src;evaluation'
$env:HF_HUB_OFFLINE = '1'
$env:TOKENIZERS_PARALLELISM = 'false'
$env:OMP_NUM_THREADS = '4'
& $mlPython evaluation/kk_org_transfer.py --corpus $corpus --output $privateRun --v6f $v6f --historical $v4 --arm $arm
& $mlPython evaluation/train_transformer.py export --data $corpus --out "$privateRun/$arm-0/export" --checkpoint "$privateRun/$arm-0/target" --view unglue-v1 --base-model intfloat/multilingual-e5-small --quantization int8-embeddings-per-row-latin-cyrillic
& $mlPython evaluation/kk_org_transfer_score.py --corpus $corpus --ai-release $aiDevelopment --r2-development $r2Development --candidate $onnxA --candidate $onnxB --candidate $onnxC --jobs 4 --output "$privateRun/development.json"
~~~

Compare residual coverage and one-to-one organization precision on E1 KazNERD and calibrated E1-AI development lines, official news and administrative/business-subject acts. Examine subject-act results as a proxy for business text. Use the already examined 24-document R2 development reference only for diagnostic document-level residuals and linking. Keep the V11 confirmation reserve closed unless a candidate qualifies for frozen confirmation. Apply QR-07 to any replacement.

The batched scorer caches ONNX outputs across independent development lines. It checks exact agreement with normal application findings on an evenly spaced sample for each arm. The full V6f baseline reproduced all line-cohort metrics and R2 coverage, linking and variant diagnostics from the uncached run. Full-document R2 scoring uses the normal inference path for every arm.

## V6f miss mechanism

The refreshed corpus reproduces 91 KazNERD and 94 E1-AI complete misses. The E1-AI denominator is 327 eligible mentions, one fewer than the historical V12 replay. Of 84 in-scope KazNERD complete misses without an accepted overlapping proposal, 49 had only O winners over the relevant offsets, seven had competing entity tags, and 28 had an overlapping decoded proposal below .70. Of 80 corresponding E1-AI misses, 61 had only O winners, one had a competing entity tag, and 18 had an overlapping proposal below .70.

Neither cohort had a complete miss with a winning ORGANIZATION token over the gold offsets and no decoded overlapping span. Two E1-AI misses reached the accepted proposal stage. The remainder outside Kazakh scope was seven on E1 and twelve on E1-AI. The dominant measured failure is token classification, with a separate contribution from confidence suppression. These counts do not identify whether training features, class separation or domain-specific supervision caused an O win.

## Application results

The [development receipt](development.json) reports exact and overlap metrics, false positives per thousand words, protected coverage, residual mentions, and the miss mechanism by cohort. E1-AI is teacher-correlated. News and business-subject acts are subsets of E1-AI. R2 is the previously examined 24-document development reference. Each cell gives residual organizations and one-to-one overlap precision.

| Arm | KazNERD E1 / 737 | E1-AI / 327 | Official news / 150 | Business-subject acts / 72 | Full-document R2 / 241 |
| --- | ---: | ---: | ---: | ---: | ---: |
| V6f | 104 / 84.03% | 124 / 69.26% | 44 / 85.27% | 39 / 56.92% | 57 / 85.71% |
| Multilingual | 71 / 78.36% | 117 / 65.78% | 42 / 77.24% | 38 / 50.65% | 42 / 84.58% |
| Kazakh control | 71 / 77.70% | 117 / 63.64% | 43 / 74.34% | 38 / 46.43% | 44 / 84.86% |
| Historical trilingual | 73 / 77.78% | 110 / 56.64% | 43 / 74.15% | 37 / 35.78% | 41 / 78.91% |

- **Transfer contribution.** The matched multilingual phase improved precision over the Kazakh phase by 0.66 points on KazNERD and 2.14 points on E1-AI, at equal residual counts. Separate source window counts and different supervision remain part of this one-seed comparison. The large coverage gain over V6f was shared by both continuations. On KazNERD the multilingual arm reduced complete misses from 91 to 56 and increased partial misses from 13 to 15. It fully protected 31 prior complete misses. On E1-AI it reduced complete misses from 94 to 85 and introduced three new complete misses.
- **Long names and administrative context.** The multilingual arm fully covered 58 of 74 mentions of at least four words on KazNERD, versus 50 for V6f and 57 for the control. On E1-AI it covered 42 of 71, versus 41 and 40. The ministerial subset retained six residuals out of 15 in both continuations, with false positives falling from 1.77 to 0.78 per thousand words. Both continuations retained two residuals out of eight on maslikhat lines and reduced false positives from 10.51 to 8.85. KazNERD unmatched predictions overlapping human-labelled locations increased from 18 to 21 in all three arms.
- **Full-document identity and variants.** The multilingual arm protected 199 of 241 R2 mentions and linked 25 of 38 evaluated organization groups consistently. V6f protected 184 and linked 21 of 35. Distinct organizations involved in over-merges went from eight to seven. A heuristic subset uses equal-length, suffix-compatible word sequences within an annotated identity. Its coverage improved from 53/60 to 58/60 in both continuations, with no complete misses. This is a proxy for morphological variation.
- **Regressions.** KazNERD false positives per thousand words went from 0.95 to 1.46 with multilingual training, and official-news false positives from 1.00 to 1.93. Full-document R2 density rose from 3.47 to 5.67. The historical arm reached 8.04 on R2 and 4.21 on E1-AI. Russian FactRuEval and English UNER EWT development spans and metrics were identical across the arms. Kazakh lines with Latin text gained one fully protected mention under multilingual training and precision fell from 74.57% to 73.18%. KazNERD PERSON residuals rose from 30 to 31 in both continuations and to 32 in the historical arm. The multilingual run changed non-ORGANIZATION findings on three Kazakh development lines.

The lower precision and higher false-positive density disqualified all candidates from frozen confirmation. The two V6f continuations also retain stale inherited PyTorch leakage evidence. The historical arm passed the artifact lineage check. The shipped artifact and installed product remain unchanged. Coverage on Kazakh contracts and business correspondence remains `NOT_EVALUATED`.

## Runtime screening

The [training receipt](training.json) records six digest-verified checkpoints, including a source-only retry after its aggregate JSON sidecar was initially placed inside the hashed artifact directory. The corrected driver writes sidecars beside artifacts. All fitting ran locally on the RTX 3050 Laptop GPU. The controlled stages encoded 3,035 multilingual and 2,988 Kazakh source windows, followed by 8,980 target windows in each arm. The multilingual target fit peaked at 1,552,959,488 allocated CUDA bytes. No cloud payload was needed.

The [AppContainer replay](load.json) compares three interleaved runs of the 256-row Kazakh CSV on the same 1.31.1 scratch runtime. Both arms use the evaluation-only Kazakh ORGANIZATION replacement option. Median analysis was 2.39 s for V6f and 3.77 s for multilingual, with peak process working set 1,054 and 1,055 MiB. Both restored 3/3 files byte-for-byte. The diagnostic path first loads the packaged lineup and then substitutes an extra ONNX instance in the host process. Timings include concurrent local research and verification. This is a single-fixture engineering check of offline compatibility, separate from installed-candidate QR-07 qualification.

The [export receipt](export.json) records identical decoded output versus PyTorch on 36,781 of 37,069 lines for multilingual, 36,771 for the Kazakh control, and 36,930 for the historical checkpoint arm. These are 99.22%, 99.20% and 99.63%, respectively, from the full bound development corpus. Each quantized runtime directory is approximately 101.4 MiB.

~~~powershell
$env:PRIVACYGUARD_RUNTIME = $scratchRuntime
.venv/Scripts/python.exe evaluation/load_app.py --kazakh --rows 256 --candidate $model --replace-kazakh-organization --labels '{"ORGANIZATION":"ORGANIZATION"}' --threshold 0.70
~~~

For the V6f load control, use `src/privacyguard/models/ner-kk` as `$model` with the same options.

## Verification

The unchanged product passed 1,152 tests with `--require-no-skips` using the installed 1.31.1 scratch runtime and the pinned Docker parser image `sha256:d3ad6ed539d17dcb014c0077c2aceff4ababb1285ce6a745f205fd15da98db0e`. The focused ML, annotation, provenance and NER run passed 299 tests. Production provenance passed. The detection rule inventory matched V12 at `df892986c6f47465c80100bcc05e532554647090f6c9298a5fd8e04517b068cc`. The rules-only snapshot contains 35,780 rows and has SHA-256 `f22a42d0dc7df228832cd7c91bc248528b79c2045973bf20cd1a2243c46446fd`.
