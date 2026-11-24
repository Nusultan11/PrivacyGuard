workspace "PrivacyGuard" "Local document privacy protection built on Microsoft Presidio." {
    model {
        user = person "User" "Protects and restores confidential documents locally on Windows."
        maintainer = person "Maintainer" "Develops, evaluates, backs up, and verifies PrivacyGuard."

        privacyguard = softwareSystem "PrivacyGuard" "Local Windows desktop application and Python library for document privacy protection." {
            window = container "Application Window" "Local web application UI (HTML/CSS/JS) in a Microsoft Edge app window or the default browser: paged review, before/after comparison, restore, history (Russian UI, no external resources)." "HTML/JS"
            core = container "Trusted Core Process" "Loopback window server, Workspace, Presidio detection/anonymization, policies, and Vault." "Python 3.12"
            worker = container "Isolated Document Worker" "Single-use extractor and format-preserving writer with no network or user-file access." "Windows AppContainer / Linux Docker"
            localStore = container "Local Active Store" "Active SQLite databases (authority.db, data.db, history.db) and DPAPI key envelopes (keys/*.dpapi). Never copied to persistent storage." "NTFS + SQLite + DPAPI"
            tools = container "Maintainer Tools" "Test suite, real-data evaluation, load and snapshot tools, persistent storage CLI (privacyguard.storage). Not part of the installed application's data path." "Python 3.12"
        }

        cloudStorage = softwareSystem "Persistent Storage (Optional)" "Opt-in synced folder (e.g. Google Drive) for public evaluation datasets, aggregate reports, verified Git source archives, and release wheels. Never stores Vault or history data, keys, documents, or results." "External"

        user -> window "Reviews, protects, and restores documents" "Desktop UI"
        maintainer -> tools "Runs tests, evaluation, backups" "CLI"
        window -> core "Sends UI commands and files over 127.0.0.1 with launch token" "HTTP/JSON"
        core -> worker "Extracts or writes one document per worker" "Anonymous pipes / stdio"
        core -> localStore "Reads/writes the Vault, history, and DPAPI keys" "Local filesystem"
        tools -> core "Exercises Workspace, detection, and Vault" "Python API"
        tools -> cloudStorage "Atomically stores datasets, reports, and source archives (opt-in)" "Atomic file I/O + SHA-256"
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
