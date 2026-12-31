workspace "PrivacyGuard" "Local document privacy protection built on Microsoft Presidio." {
    model {
        user = person "User" "Protects and restores confidential documents locally on Windows."
        administrator = person "Administrator" "Authors the organization policy, profiles, dictionaries and patterns; deploys PrivacyGuard and the policy; reads the operations log."
        maintainer = person "Maintainer" "Develops, evaluates, recovers, and verifies PrivacyGuard."

        privacyguard = softwareSystem "PrivacyGuard" "Local Windows desktop application and Python library for document privacy protection." {
            !docs admin
            !adrs decisions
            window = container "Application Window" "Local web application UI (one HTML page, ES modules without a build step, D-10) in a Microsoft Edge app window or the default browser: paged review with explanations and filters, before/after comparison, batch list, restore, history, settings, administration and operations log; light and dark themes; Kazakh, Russian and English (D-40, no external resources)." "HTML/JS"
            core = container "Trusted Core Process" "Bounded loopback connections, jobs and review state (D-21), Workspace, Presidio detection/anonymization, policies, and Vault." "Python 3.12" {
                registry = component "Detection Registry" "Presidio RecognizerRegistry and Detector: fixed execution plan per language mode, deterministic script route for the statistical recognizer, fail-closed passes, union overlap merge (PR-05)." "presidio-analyzer"
                rules = component "Deterministic Recognizers" "Checksum and structure validators (IIN, BIN, IBAN, SNILS, documents, phones, e-mail), Presidio checksum recognizers, labeled-field context rules and prose grammars, 2 s timeout per pass (D-14)." "Python regex"
                nerModel = component "Statistical Recognizers" "T1 (D-42, D-43, SR-17): four pinned local ONNX sessions including an additional Kazakh PERSON route share verified tokenizers and a bounded executor. Reuse encodings only within a document part. Presidio receives unconfirmed evidence on qualified routes. Failed inference blocks analysis." "ONNX Runtime / tokenizers / Presidio"
                policy = component "Policy and Review" "Protection decisions (PR-01 to PR-07): model evidence unconfirmed until review (PR-03), names split or repeated across elements of a document (D-25, D-55), locked categories (PR-09), human review with range edits that replace findings and can be undone (PR-08, D-49)." "Python"
                anonymizer = component "Anonymizer" "Presidio AnonymizerEngine renders labels numbered per entity with a variant per spelling (D-48); Vault tokenization and restoration; markers of irreversible copies refuse restoration (D-50)." "presidio-anonymizer"
                corporate = component "Organization Policy and Corporate Recognizers" "Managed or personal policy (D-36, SR-18): profiles with mandatory and optional categories, restoration rights and retention; dictionary digests and patterns registered as Presidio recognizers (corp.*)." "Python"
                batch = component "Batch and Intake" "Sequential batch protection in memory with expiry, removal of listed files and repeated content, reviews bound to their item on the server, flat ZIP and CSV export by neutral list number (D-63); Explorer and Send To hand-over through instance.json with lifetime locking (D-38). Explicit resumable folder export through Workspace (D-53)." "Python"
                audit = component "Operations Log" "Hash-chained audit.db without content; restoration released only after its entry (D-37, SR-20)." "SQLite"
            }
            worker = container "Isolated Document Worker" "Single-use extractor and format-preserving writer for PDF, DOCX, XLSX, PPTX, CSV, TXT with closed inventories (Excel formula grammar D-15, PDF graphics profile D-16, PresentationML walk D-17); no network or user-file access." "Windows AppContainer / Linux Docker"
            localStore = container "Local Active Store" "Active SQLite databases (authority.db, data.db, history.db, audit.db), DPAPI key envelopes (keys/*.dpapi), window settings and instance hand-over (settings.json, instance.json), personal policy, sealed administrator draft and folder export journal with a sealed input snapshot and sealed publication receipts. Never copied to persistent storage." "NTFS + SQLite + DPAPI"
            managedPolicy = container "Managed Policy" "Deployable organization policy in an administrator-only location (%ProgramData% or the PolicyFile machine policy value); dictionaries as keyed digests (SR-18)." "JSON"
            explorer = container "Explorer Integration" "Context-menu verbs for supported files and folders and the Send To entry; each starts privacyguard.app --intake (D-38)." "Windows Shell"
            tools = container "Maintainer Tools" "Tests, offline annotation intake (D-18), Kaggle and Colab research entry points (D-20), AI-assisted annotation of research corpora (D-23), model packaging with provenance and eligibility checks (D-19), load tools and persistent storage CLI." "Python 3.12"
        }

        kaggle = softwareSystem "Kaggle ML Research Environment" "Private kernels for data audit, preparation, training, tuning, and evaluation. Temporary outputs only. Research payloads follow SR-16." "External"
        colab = softwareSystem "Google Colab ML Research Environment" "Private hosted runtimes use the shared evaluation tools, the pinned source bundle, and provider-independent dataset and model pins. One job per session resumes after interruption (D-20, SR-16)." "External"
        datasets = softwareSystem "Public Dataset Sources" "Pinned public releases of original human-written text, verified by SHA-256. The dataset register records rights, label provenance and eligible roles (QR-01 to QR-04, D-18)." "External"

        github = softwareSystem "GitHub" "Source, tests, locks, compact evidence, CI and immutable release history (D-65)." "External"
        cloudStorage = softwareSystem "Private Google Drive" "Authoritative eligible research data, experiments, checkpoints and recovery manifests (SR-15, D-65)." "External"

        user -> window "Reviews, protects, and restores documents" "Desktop UI"
        user -> explorer "Protects, checks or restores files and folders from Explorer" "Context menu / Send To"
        explorer -> core "Hands file and folder paths to the running window" "HTTP/JSON with launch token"
        administrator -> window "Edits the policy draft, applies it locally, exports it, reads the log" "Desktop UI"
        administrator -> managedPolicy "Deploys the policy (Intune, Configuration Manager, privacyguard.admin)" "Elevated"
        core -> managedPolicy "Reads and trust-checks the policy" "Local filesystem"
        maintainer -> tools "Runs tests, transfer and recovery checks" "CLI"
        window -> core "Sends UI commands and files over 127.0.0.1 with launch token" "HTTP/JSON"
        core -> worker "Extracts or writes one document per worker" "Anonymous pipes / stdio"
        core -> localStore "Reads/writes the Vault, history, and DPAPI keys" "Local filesystem"
        tools -> core "Exercises Workspace, detection, and Vault" "Python API"
        tools -> kaggle "Uploads the source archive, starts jobs, downloads aggregate receipts and candidate artifacts" "Kaggle CLI"
        kaggle -> datasets "Fetches pinned public datasets" "HTTPS + SHA-256"
        tools -> colab "Transfers approved source bundles and job results" "Colab CLI + SHA-256"
        colab -> datasets "Fetches pinned public datasets" "HTTPS + SHA-256"
        tools -> nerModel "Packages and pins a model qualified under QR-07" "SHA-256"
        registry -> rules "Runs every rule on every segment" "Presidio EntityRecognizer"
        registry -> nerModel "Runs each verified model (names, organizations) on segments the script route admits, in document-part batches" "Presidio NlpArtifacts"
        policy -> registry "Scans each segment; any failure blocks it" "Python"
        anonymizer -> policy "Renders reviewed decisions" "Python"
        registry -> corporate "Runs organization dictionaries and patterns as recognizers" "Presidio EntityRecognizer"
        policy -> corporate "Applies mandatory and optional categories of the profile" "Python"
        batch -> policy "Protects each file with the profile defaults" "Workspace"
        policy -> audit "Records operations without content" "SQLite"
        tools -> github "Versions reviewed code and compact records, recovers tagged trees" "Git"
        tools -> cloudStorage "Stages eligible releases, verifies digests and restores by manifest" "Atomic file I/O + SHA-256"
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
