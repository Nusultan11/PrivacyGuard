# PrivacyGuard engineering roadmap

Repeat for each change and each supported scope. Use [STATE](STATE.md) for progress and blockers, [QUALITY](QUALITY.md) for decisions and [receipts](quality/README.md) for evidence. Dependencies refer to stable workstream IDs. Reuse verified inputs only while their contracts and digests hold. Start independent workstreams together after their prerequisites. Rejoin at integration. Reopen downstream checks after input changes.

| ID and purpose | Requires | Deliver | Verify and exit |
| --- | --- | --- | --- |
| F · Engineering foundations | Defined problem and scope | Assign owners, acceptance tests, Git baseline, dependency locks and CI coverage | Recreate the environment from a clean checkout. Resolve every input and identify each required check. |
| A · Architecture | F | Map components, interfaces, limits, lifecycle and compatibility. Record justified decisions and C4 changes | Validate and inspect DSL. Trace each boundary to implementation and failure behavior. Zero unresolved contract conflicts. |
| S · Privacy and security | A | Model assets, attackers, flows and abuse cases. Map SR and PR obligations to controls | Review threats and execute rejection tests on real controls. Close all uncovered mandatory paths before integration. |
| D · Data engineering | A, S | Review rights and source identity. Stage versioned candidate releases and grouped partitions with isolated custody | Reconcile every source, transformation and split against checksums. Recover from Drive under SR-15/16. No unknown use rights. |
| E · EDA and admission | D | Produce QR-01 audit, leakage scan, bias and gap decisions, immutable role assignments | Reproduce counts and boundaries, reconcile every exclusion and meet QR-01–04 before use. |
| O · MLOps | F, S | Prepare shared cloud pipeline, run plan, provider mapping, checkpoint and receipt manifests | Rehearse interruption, retry and restore. Match source and artifact digests and account for every attempt under QR-13. |
| M · Recognition | E, O | Freeze baselines and scoped gates. Train, compare, ablate, calibrate and select on development. Export or reject | Verify QR-05/07/11/14 and independent original-file decision. Record failed scope. Retain incumbent on any unmet criterion. |
| 3 · Formal identifiers | E, O and data agreement | Secure de-identified human-annotated KZ/RU documents for verification only. Keep validators deterministic | Report QR-06 exact precision and recall with Wilson 95% intervals for every required category. Record PASS or FAIL only with admissible measurements. Keep external dispatch BLOCK under SR-09. |
| B · Backend and formats | A, S | Implement bounded Workspace operations, isolated processing, transactions, API validation and recovery | Exercise every supported format and rejection, overload, race, migration and crash point. Meet SR-02–08 and QR-08. |
| U · Window and UX | A, S | Implement localized, accessible flows against fixed contracts with cancellation and recovery | Test every state, locale, focus path, narrow layout and error. Pass window criteria in QR-12. |
| I · System integration | B, U and M for recognition changes | Assemble offline build and compatible policy, model and format contracts | Trace intake through review, protection, release and authorized restoration. Verify clean offline start, refusal and rollback with no research services. |
| Q · Quality assurance | I | Produce regression, security, installed and performance matrix for claimed environments | Pass QR-08–11 and both CI workflows with no skips. Reproduce defects before closing them. |
| 10 · Scale and recovery | I, dedicated Windows host | Exercise recursive export on 100,000 distinct supported files including Office, PDF, TXT and CSV | Record QR-10/11 results. Reconcile every file after reboot, disk exhaustion, missing inputs and policy change. |
| 5 · Release engineering | Q, authorized signing identity and channel | Rebuild, sign, timestamp and distribute a controlled candidate per [deployment](admin/deployment.md#signed-releases-and-verified-updates) | Independently verify publisher chain, timestamp and update trust. On clean standard-user Windows record Mark of the Web and SmartScreen or App Control behavior. Exercise Explorer clicks and drag, update, rollback and removal. |
| 9 · Enterprise delivery | 5, managed test devices | Package machine install and policy for Intune and Configuration Manager with detection rule | Test both agents, real UAC from the window, Outlook attachment drag, policy ACLs and enforcement, update, rollback and removal. |
| 11 · Production qualification | Q, 5, 9, 10 and independent reviewers | Audit evidence, authorize controlled pilot, test support and record go/no-go | Require all [QR-12 gates](QUALITY.md#qr-12-release-criteria). Release only the approved tagged bytes. |
| R · Maintenance | Released baseline or incident | Triage local diagnostics, dependency alerts, rights changes, regressions and operator feedback. Revoke or roll back unsafe builds | Verify containment and recovery. Assign each unresolved risk an owner and blocked scope. Feed fixes and changed claims back to F. |

## Hypotheses, not scheduled

| ID | Hypothesis | Class if opened | Opening evidence |
| --- | --- | --- | --- |
| H1 | Postal addresses beyond the grammars | Hybrid (T1 category) | Admitted real Kazakh or Russian text with address annotation showing misses the grammars cannot close |
| H2 | Contractual and commercial terms by clause classification | ML-assisted (suggestions for review) | A category defined in `PR-*` and an admitted Kazakh or Russian annotated contract corpus |
| H3 | Column suggestion without a header, from the share of cells already found | Deterministic over detector findings | User evidence of header-less tables |
| H4 | OCR for images and scans | ML-based extraction | An admitted real scanned Kazakh/Russian corpus with personal-data annotation, a verification method meeting `SR-04`/`SR-05` (verified TXT only), and a maintainer decision |
| H5 | Semantic categories (health, salary statements, quasi-identifiers) | Hybrid | A category defined in `PR-*` and admitted annotated data |
| H6 | Language-identification model | ML-assisted routing | A qualified recognizer whose passing scope cannot be expressed by script |
