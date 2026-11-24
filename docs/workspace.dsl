workspace "PrivacyGuard" "Local document privacy protection built on Microsoft Presidio with optional persistent cloud storage." {
    model {
        user = person "User" "Protects and restores confidential documents locally on Windows."
        maintainer = person "Maintainer" "Develops, evaluates, backs up, and verifies PrivacyGuard."

        privacyguard = softwareSystem "PrivacyGuard" "Local Windows desktop application and Python library for document privacy protection." {
            window = container "Application Window" "Local web application UI (HTML/CSS/JS) in a Microsoft Edge app window or the default browser: paged review, before/after comparison, restore, history (Russian UI, no external resources)." "HTML/JS"
            core = container "Trusted Core Process" "Loopback window server, Workspace, Presidio detection/anonymization, policies, Vault, and storage manager." "Python 3.12"
            worker = container "Isolated Document Worker" "Single-use extractor and format-preserving writer with no network or user-file access." "Windows AppContainer / Linux Docker"
            localStore = container "Local Active Store" "Active SQLite databases (authority.db, data.db, history.db), DPAPI key envelopes (keys/*.dpapi), and bounded ephemeral cache." "NTFS + SQLite + DPAPI"
        }

        cloudStorage = softwareSystem "Persistent Cloud Storage (Optional)" "Opt-in synced folder (e.g. Google Drive) storing datasets, models, experiments, verified Git source archives, release wheels, and consistent encrypted Vault/history snapshots. Never stores keys or authority.db." "External"

        user -> window "Reviews, protects, and restores documents" "Desktop UI"
        maintainer -> core "Runs tests, evaluation, backups, and storage management" "CLI / Python API"
        window -> core "Sends UI commands and files over 127.0.0.1 with launch token" "HTTP/JSON"
        core -> worker "Extracts or writes one document per worker" "Anonymous pipes / stdio"
        core -> localStore "Reads/writes active Vault, history, DPAPI keys, and ephemeral cache" "Local filesystem"
        core -> cloudStorage "Atomically stores/restores datasets, backups, and encrypted snapshots (opt-in)" "Atomic file I/O + SHA-256"
    }

    views {
        systemContext privacyguard "SystemContext" {
            include *
            autoLayout
        }
        container privacyguard "Containers" {
            include *
            autoLayout
        }
        theme default
    }

    configuration {
        scope softwaresystem
    }
}
