# Window redesign checks for 1.32.0

Scope: the window of [D-60](../ARCHITECTURE.md#13-decisions) on synthetic fixtures (E2). Recognition models, thresholds and server contracts did not change, and no recognition-quality claim follows from these checks. The browser was headless Microsoft Edge driven by Playwright against a fresh `installer/install.ps1` copy in a scratch folder.

| Check | Result |
| --- | --- |
| Screens | 34 captures per run: intake, progress, review, confirmations, result, partial coverage, nothing found, errors, list of files, restoration, History, Settings, administration, Help. Russian light 1280×820, English dark 1024×768 and Kazakh dark 375×740: no horizontal scroll. |
| Workflows | 91 assertions passed: keyboard review, kept values, a copy with nothing hidden, a long document and its cancellation, check then protect a list of files, dictionaries, patterns, policy apply, export, import and removal, operations log, restoration block and deletion, lost connection. |
| Console | No console, page or CSP errors in any run, apart from the refusals the checks provoke. |
| Accessibility | A local audit of names, labels, contrast, target size and duplicate IDs. One note: the 17 px checkbox of a file row relies on the WCAG 2.5.8 spacing exception. axe-core and a screen reader were not used: `NOT_VERIFIED`. |
| Load | Analysis of the long fixture took 7.0 s while a second application instance was running. Hiding or keeping one group took 7 ms. |

Defects corrected with the redesign: the saved Windows group identifier was lost when the administration page was reopened; Kazakh named a blocked restoration as returned; the size-limit message named 150,000 elements although D-54 raised the limit to 500,000.
