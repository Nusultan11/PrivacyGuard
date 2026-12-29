# V26 · Selective organization repair after document recognition

**Retain V20 under review.** This is a rejected research composition on the [installed V25 panel](../v25-20261229/README.md). Independent quality **NOT_EVALUATED**, external dispatch **BLOCK**. The [register](../../../../evaluation/models.json) preserves the experiment and its exposure. There are no product, model, package, policy or dataset changes.

## What fails

The fresh 1.40.0 installation reproduced every V20 and Bridge per-document count and restoration outcome, and all three V25 Bridge comparison tables. The [paired receipt](results.json) uses 48 historical R2 text projections, 47 positive for PERSON or ORG and 38 source groups. For each original segment the diagnostic re-runs both shipped ORG models. The shipped route is Kazakh E5 or multilingual V20 according to script and cues, with both active on some mixed lines. The routed model combines evidence by union. An inactive encoder cannot contribute a missing boundary. The trace describes decoded output, with no attribution to individual training examples or model internals.

Of 94 ORG failures, 33 were partial, 52 unmasked and nine locally covered with a literal elsewhere. The exclusive single-line trace found 30 narrow ORG predictions, 46 without a decoded intersection, five with another class only, three with covering output below threshold, one with a downstream discrepancy and nine residual-only cases. On 21 of 94 an inactive model could cover the mention at its shipped cutoff. The other 73 lacked that opportunity under this probe. A covering prediction can overextend or conflict. It need not remove every literal. Of 280 repeated gold occurrences 49 failed. Nine failures had an exact anchor elsewhere. Only three of 22 mixed-script occurrences failed. Script co-occurrence does not establish bilingual quality.

[Bridge](../../../../evaluation/v25_bridge.py) widens detections before [document learning](../../../../src/privacyguard/document_names.py). Replacing a short name can lose the spelling used in another paragraph. The [V25 English probe](../../../../evaluation/v25_context.py) localized the loss to propagation. V26 runs the existing propagation first, retaining original templates, inflections, quoted cores, aliases and defined acronyms, then adds bounded contextual ORG evidence through the existing overlap resolver and span policy. There is no second propagation from speculative expansions. English also stays outside the secondary route, so the English result alone cannot separate ordering from routing.

## Controlled changes

* [Late](../../../../evaluation/v26.py) batches unique lines with an ORG and inactive multilingual route in groups of at most 32, using the packaged model and its unchanged cutoff. A competing class, contained proposal, span longer than 160 or ambiguous overlapping alternatives veto correction. Short limits input to 512 source characters to cap work on long paragraphs.
* Repeat uses a case-sensitive complete multiword anchor with an unambiguous word already tagged ORG locally. Joint combines Short and Repeat. Repeat alone added nothing to V20. Joint and Short produced identical proposed offsets on all 1,017 diagnostic lines in the [in-memory check](parity.json). Late and Short had equal aggregate local results. Only 72 of 300 KK lines required a Short pass (13,405 of 34,927 characters), zero of 154 EN and 563 RU. Batched versus serial Short had zero offset discrepancies. These are proposal checks on the same ONNX files, outside training-framework parity.
* Six multi-fragment corrections added seven characters and all six became exact. Three single-fragment expansions added 43 characters, recovered one exact mention and spoiled two. [Multi](../../../../evaluation/v26_multi.py) was designed **after** seeing that contrast. It requires adjacent ORGs separated by at most eight non-alphanumeric characters, excludes selected sentence delimiters and line breaks, and permits no growth beyond the outer fragments. It keeps the original document pass and drops the extra dictionary. The comparison is exploratory.
* [Control](../../../../evaluation/v26_controls.py) suppresses ORG repeats only, retaining PERSON repeats and Short repair. Joint protected 484 versus 466 ORGs with 95 versus 86 unmatched ORGs. It cleaned four ORG-positive documents with zero newly flagged, paired 95% clean-rate difference +2.00 to +17.07 percentage points. This contrast includes the extra dictionary, which changed zero proposed offsets. The free-copy rule from V25 on the same final anchors proposed 31 additional single-token uppercase forms (EN 5, RU 26), none overlapping a gold ORG. Capitalization and recurrence alone did not disambiguate them. No new morphology or abbreviation rules are supported.

## Automatic file protection

The [runner](../../../../evaluation/v26_files.py) uses a research hook inside the installed host. Workspace, isolated AppContainer extraction, writer, verification, re-extraction and restoration run unchanged. Full requires writer coverage and no case-folded literal anywhere in the exported content or filename. A substring can trigger a flag out of context. Affected files below include both categories. ORG-only flags use a different numerator. A false positive is an unmatched typed prediction. Overextended spans intersect gold but contain characters outside ORG gold. Outside characters include unmatched predictions. They measure excess ORG span length, not the difference in all-category writer edits.

| Arm | Flagged / 47 | ORG flagged | Full ORG / 571 | Exact F1 | Overlap F1 | ORG FP | Overextended | Outside chars |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| V20 | 30 | 28 | 477 | .7750 | .8682 | 95 | 23 | 1921 |
| Bridge | 25 | 23 | 486 | .7624 | .8657 | 95 | 41 | 2060 |
| Joint | 27 | 25 | 484 | .7881 | .8672 | 95 | 25 | 1943 |
| Multi | 28 | 26 | 483 | .7898 | .8672 | 95 | 23 | 1921 |

**Keep Multi as the conservative research candidate.** Joint cleaned one additional file at the cost of two previously exact boundaries. Multi only joins fragments. It gained six exact hits, with no additional outside characters. ORG partials fell from 33 to 27, unmasked stayed at 52 and literal hits stayed at 63. The overlap F1 dip reflects fewer matching fragments counted as individual predictions while the unmatched count stays at 95. V20, Joint and Multi had 510 overlapping gold mentions each. None of these repairs addresses the much larger pool without a useful local anchor.

| ORG stratum | V20 full | Bridge full | Joint full | Multi full | V20 → Multi exact F1 | V20 → Multi flagged |
|---|---:|---:|---:|---:|---:|---:|
| KK | 101/124 | 108 | 108 | 107 | .7729 → .8443 | 7 → 5 |
| RU | 261/313 | 263 | 261 | 261 | .7519 → .7519 | 10 → 10 |
| EN | 115/134 | 115 | 115 | 115 | .8346 → .8346 | 11 → 11 |

All Multi gains were in the original KK business acts. Four of six were in one document. The additional 24 projections showed no improvement. EN and RU retained baseline counts, including the English repeated-name case. Bridge traded US tax gains against federal claims losses and gained two protected RU mentions. Neither V26 variant retains those other gains. PERSON stayed at 274/288 for V20, Bridge, Joint and Multi. Overall coverage was 751, 760, 758 and 757 of 859 respectively. All five file arms restored ordered text in 47/47 applicable files each. One file per arm had no restorable label. Restoration tests cover reversible labels only. Other categories, true multilingual documents, original formats, operator review and Edge were outside this study.

The paired bootstrap resamples 38 source groups 2,000 times with PCG64 seed 0. Relative to V20 the Multi difference in clean-document rate was +4.26 percentage points (95% interval 0 to +10.87), ORG full protection +1.05 points (0 to +2.83), exact F1 +1.48 points (0 to +3.92) and overlap F1 −0.10 points (−0.25 to 0). Joint improved clean rate by 6.38 points (0 to +14.29). Relative to Bridge, Multi had three newly flagged files but improved exact F1 by 2.74 points (+1.00 to +4.53). These descriptive intervals do not account for exploratory selection or multiple comparisons.

## Inference cost

[Standard E4](load.json) used one 26,871-character load_app prose TXT with 40 paragraphs in each fresh host. Each arm ran three times in rotated order on this workstation with AppContainer. All columns are medians. Load measures packaged model initialization. Peak is the Windows host working set in decimal MB. The secondary timer surrounds predict calls on inactive routes, including tokenization and decoding. Model bytes added were zero.

| Arm | Load s | Analyze s | Characters/s | Peak MB | Secondary calls / lines | Secondary chars | Secondary s |
|---|---:|---:|---:|---:|---:|---:|---:|
| V20 | 2.37 | 9.38 | 2864 | 1322 | 0 / 0 | 0 | 0 |
| Bridge | 2.41 | 19.19 | 1400 | 1337 | 24 / 24 | 15978 | 10.35 |
| Late | 2.33 | 19.74 | 1361 | 1323 | 1 / 23 | 15875 | 10.18 |
| Joint | 2.34 | 11.76 | 2285 | 1323 | 1 / 8 | 2602 | 1.57 |
| Multi | 2.36 | 10.72 | 2507 | 1322 | 0 / 0 | 0 | 0 |

All 24 Bridge secondary inputs were distinct. Batching with late KK routing alone left almost the same secondary character volume and time. The practical saving came from skipping unnecessary inputs. This comparison also changes ordering and route, so it cannot isolate a pure batching speedup. The primary path already prefetches batches and deduplicates token IDs. Added work runs after primary inference. The standard fixture triggered no Multi joins.

[Active E4](active.json) therefore used the previously inspected KK projection with four successful repairs (ordinal 5, 12 lines, 2,435 characters). Three more rotated fresh-host comparisons gave median analysis 1.086 / 2.084 / 1.560 seconds for V20 / Bridge / Multi, throughput 2,243 / 1,168 / 1,561 characters/s, load 2.10 / 2.46 / 2.23 seconds and peak 1,174 / 1,173 / 1,173 MB. Bridge processed nine lines in nine calls (2,264 characters, .881 s), Multi four lines in one (1,099 characters, .431 s). This deliberately selected projection tests nonempty routing. It cannot estimate typical workload frequency.

Multi stayed inside the measured QR-07 resource limits (1.14× standard, 1.44× active), while Bridge exceeded 2× on standard prose. This is a fixture screen only. The full fixture suite, installed production integration, parity against training outputs, full regression and independent original-file decision are outstanding. The hook is single-process research instrumentation outside the registry. A failure aborts measurement. Production would need a registered fail-closed path, policy versioning and installed verification. No release or model replacement.

## Generalization and limits

[Development](dev.json) and [Multi replay](multi-dev.json) use the pinned V24 prepared archive and complete eligible lines ordered by text SHA-256. The V25 prefix contains 256 KazNERD, 256 TAB, 96 MAPA (human E1), 159 KK business and eight RU lines (E1-AI). The next 768 KazNERD and 754 TAB lines extend the comparison, with 39 and 806 ORGs respectively. These are historically exposed development sources. No document names cross lines here. Full means local span union only. Shared annotation teachers, the small RU sample, absent original layouts and historical exposure limit inference. Short lost one exact KazNERD hit on the prefix. Neither additional slice showed a gain. The 732 and 305 additional ORG-negative lines had seven and 14 unmatched predictions respectively under V20 and Short.

Multi matched V20 on every reported development cell, including the single KazNERD regression from Short. Even this result supplies no new evidence of benefit outside the original source groups. No data were admitted or repartitioned and no reserve, confirmation or new leakage scan was used. Existing encoders suffice for this narrow gap. More unified training lacks a demonstrated advantage here. First collect independent original files with separately marked adjacency, genuine neighboring organizations, missing anchors and repeat families, then compare missing-span rates on disjoint groups before considering training.

## Reproduction

Use a detached worktree at fbf2151 with the V26 evaluation scripts, the same machine-local storage pointer and a fresh scratch 1.40.0 runtime R installed with NoShortcuts and NoLaunch. Use the project venv. P is a new private local directory outside Git, V25 the preserved private V25 counts, O a new aggregate directory. Keep all per-document shards private. Run the load measurement serially after other jobs finish.

```text
python evaluation/v26_files.py R P base bridge
python evaluation/v26_files.py R P joint
python evaluation/v26_controls.py R P
python evaluation/v26_dev.py R P/dev.json
python evaluation/v26_parity.py R P/parity.json
python evaluation/v26_multi.py R P files
python evaluation/v26_multi.py R P dev
python evaluation/v26_load.py R P/load.json
python evaluation/org_active_load.py R P/active.json
python evaluation/v26_report.py P V25 O
Copy-Item P/active.json O/active.json
```

[Replay](../../../../evaluation/v26_report.py) checks historical shard digests, paired identities, builds, code hashes, shadow recognition counts and V25 tables. Reuse the same private counts for exact aggregate replay. Fresh runtime hashes and timings can differ. The Git dirty flag reflects research scripts. Package, policy, inventory and four production digests match V25. Only aggregate evidence leaves private storage.

Production provenance passed. The targeted pytest run covered V25, V26, file privacy, ML pipeline, provenance, AI annotation, NER, document quality, detection, documents and held-out cohort tests. It passed 706 with seven Docker skips and the pending receipt check deselected. After starting Docker Desktop with the local image, all seven worker tests passed. The subsequent Multi guard and final receipt checks each passed separately (715 distinct tests total). No full release suite. Re-running the aggregate report matched the published cells.
