workspace "PrivacyGuard" "Local document privacy protection built on Microsoft Presidio." {
    model {
        user = person "User" "Protects and restores confidential documents locally on Windows."
        maintainer = person "Maintainer" "Develops, evaluates, backs up, and verifies PrivacyGuard."

        privacyguard = softwareSystem "PrivacyGuard" "Local Windows desktop application and Python library for document privacy protection." {
            window = container "Application Window" "Local web application UI (HTML/CSS/JS) in a Microsoft Edge app window or the default browser: paged review, before/after comparison, restore, history (Russian UI, no external resources)." "HTML/JS"
            core = container "Trusted Core Process" "Loopback window server, Workspace, Presidio detection/anonymization, policies, and Vault." "Python 3.12" {
                registry = component "Detection Registry" "Presidio RecognizerRegistry and Detector: fixed execution plan per language mode, deterministic script route for the statistical recognizer, fail-closed passes, union overlap merge (PR-05)." "presidio-analyzer"
                rules = component "Deterministic Recognizers" "Checksum and structure validators (IIN, BIN, IBAN, SNILS, documents, phones, e-mail), Presidio checksum recognizers, labeled-field context rules and prose grammars, 2 s timeout per pass (D-14)." "Python regex"
                nerModel = component "Statistical Recognizers" "Task T1 (D-14, SR-17): qualified, SHA-256 pinned name and organization models in the program folder (shared first, specialized by evidence), run through Presidio NlpArtifacts on the segments their script route admits; add unconfirmed evidence only; any failure blocks (QR-07, QR-14)." "spaCy / ONNX Runtime"
                policy = component "Policy and Review" "Protection decisions (PR-01 to PR-07): model evidence unconfirmed until review (PR-03), locked categories (PR-09), human review (PR-08)." "Python"
                anonymizer = component "Anonymizer" "Presidio AnonymizerEngine renders labels; Vault tokenization and restoration." "presidio-anonymizer"
            }
            worker = container "Isolated Document Worker" "Single-use extractor and format-preserving writer for PDF, DOCX, XLSX, PPTX, CSV, TXT with closed inventories (Excel formula grammar D-15, PDF graphics profile D-16, PresentationML walk D-17); no network or user-file access." "Windows AppContainer / Linux Docker"
            localStore = container "Local Active Store" "Active SQLite databases (authority.db, data.db, history.db) and DPAPI key envelopes (keys/*.dpapi). Never copied to persistent storage." "NTFS + SQLite + DPAPI"
            tools = container "Maintainer Tools" "Test suite, offline annotation intake (D-18), Kaggle job runner (evaluation/kaggle_run.py), model packaging with provenance and deployment-eligibility checks (evaluation/provenance.py, D-19), load and snapshot tools, persistent storage CLI (privacyguard.storage). Not part of the installed application's data path." "Python 3.12"
        }

        kaggle = softwareSystem "Kaggle ML Research Environment" "Private kernels that run every ML computation: data audit and exploration, preparation and splits, training and continued training, Optuna tuning, development and test evaluation (evaluation/*.py). Holds job outputs with checkpoints and studies. Receives only project source and pinned public datasets (SR-16)." "External"
        datasets = softwareSystem "Public Dataset Sources" "Pinned public releases of original human-written text, verified by SHA-256. The dataset register records rights, label provenance and eligible roles (QR-01 to QR-04, D-18)." "External"

        cloudStorage = softwareSystem "Persistent Storage (Optional)" "Opt-in synced folder (e.g. Google Drive) for public evaluation datasets, aggregate reports, candidate model artifacts, verified Git source archives, and release wheels. Never stores Vault or history data, keys, documents, or results." "External"

        user -> window "Reviews, protects, and restores documents" "Desktop UI"
        maintainer -> tools "Runs tests, evaluation, backups" "CLI"
        window -> core "Sends UI commands and files over 127.0.0.1 with launch token" "HTTP/JSON"
        core -> worker "Extracts or writes one document per worker" "Anonymous pipes / stdio"
        core -> localStore "Reads/writes the Vault, history, and DPAPI keys" "Local filesystem"
        tools -> core "Exercises Workspace, detection, and Vault" "Python API"
        tools -> kaggle "Uploads the source archive, starts jobs, downloads aggregate receipts and candidate artifacts" "Kaggle CLI"
        kaggle -> datasets "Fetches pinned public datasets" "HTTPS + SHA-256"
        tools -> nerModel "Packages and pins a model qualified under QR-07" "SHA-256"
        registry -> rules "Runs every rule on every segment" "Presidio EntityRecognizer"
        registry -> nerModel "Runs each verified model (names, organizations) on segments the script route admits, in document-part batches" "Presidio NlpArtifacts"
        policy -> registry "Scans each segment; any failure blocks it" "Python"
        anonymizer -> policy "Renders reviewed decisions" "Python"
        tools -> cloudStorage "Atomically stores datasets, reports, ML cycle receipts, candidate model artifacts, and source archives (opt-in)" "Atomic file I/O + SHA-256"
    }

    views {
        systemLandscape "Landscape" {
            include *
            autoLayout
        }
        container privacyguard "Containers" {
            include *
            autoLayout
        }
        component core "Detection" {
            include *
            autoLayout
        }
    }

    configuration {
        scope softwaresystem
    }
}
