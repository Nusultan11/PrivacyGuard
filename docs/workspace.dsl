workspace "PrivacyGuard" "C4 model of PrivacyGuard 1.0.0 as implemented. Descriptive; see docs/ARCHITECTURE.md." {
    !impliedRelationships false

    model {
        user = person "User" "Protects documents, reviews findings, saves protected copies, restores values and manages history."
        operator = person "Operator" "Runs the lower-level operator console in a trusted Windows session."

        planner = softwareSystem "Claude Code or Codex" "Writes a public operation plan for the operator. Has no interface to PrivacyGuard." {
            tags "External"
        }
        provider = softwareSystem "External LLM provider" "Not connected. The HTTPS route registry is empty and the cloud profile is BLOCK." {
            tags "External,Closed"
        }
        sources = softwareSystem "python.org and PyPI" "Serve the pinned Python embeddable package, pip and locked wheels." {
            tags "External"
        }

        privacy = softwareSystem "PrivacyGuard" "Local detection, protection, verification and restoration of personal and confidential data in documents." {
            window = container "Application window" "Selects a document or text, shows findings, collects review decisions, saves and restores files, shows history and self-check." "Microsoft Edge app window / HTML / JavaScript"

            core = container "Trusted process" "Runs the window server or the operator console, the Workspace and all decisions on sensitive data with the user's Windows rights." "Python 3.12" {
                server = component "Window server" "Loopback-only HTTP server. Checks launch token, Host, Origin and Sec-Fetch-Site; runs operations as background jobs; keeps downloads in memory." "http.server on 127.0.0.1"
                workspace = component "Workspace" "Sessions, items, manual marks, column suggestions, protection, output verification, restoration and history." "privacyguard.protection"
                ingestion = component "Ingestion and coverage" "Sends documents to a verified worker, decodes DocumentIR, applies policy to every element, applies review." "privacyguard.ingestion"
                detector = component "Detection engine" "Presidio RecognizerRegistry with NoOpNlpEngine, PrivacyGuard KK/RU/EN rules and Presidio predefined checksum recognizers." "Presidio Analyzer"
                policy = component "Policy engine" "Versioned protection decisions detection.v5 and computation policy stage6.v1." "privacyguard.policies"
                renderer = component "Label renderer" "Renders labeled text for each protected element." "Presidio Anonymizer"
                vault = component "Vault" "Scoped pseudonymization, authorization epochs, encrypted projections and controlled restoration." "SQLite / cryptography"
                history = component "History" "Restore records with sealed names and label maps, found by the SHA-256 of the released file." "SQLite / DPAPI"
                batch = component "Local batch" "Processes a manifest of up to 100,000 records one part at a time and emits receipts." "privacyguard.batch"
                console = component "Operator console" "Hidden-input console for one document; accepts a public agent plan after one-time code confirmation." "privacyguard.cli"
                gateway = component "LLM gateway" "Job orchestration, durable journal and response validation for provider rounds." "privacyguard.llm_gateway"
                gate = component "Security Gate" "Issues one-time permits for exact outbound bytes and commits durable reservations." "privacyguard.llm_gate"
                compute = component "Secure computation" "Decimal operations over registered table cells with sealed local results." "privacyguard.computation"
            }

            worker = container "Document worker" "Single-use process. Verifies its isolation, then extracts one document or writes one protected copy." "Windows AppContainer with zero capabilities and a Job Object, or Linux Docker with seccomp; Python / PyMuPDF / OOXML" {
                tags "Isolated"
            }
            providerWorker = container "Provider worker" "Single-use process for one approved round. Only the offline mock is enabled." "Linux Docker, network none" {
                tags "Isolated"
            }
            store = container "Local data store" "authority.db and data.db (encrypted Vault) and history.db." "SQLite / %LOCALAPPDATA%/PrivacyGuard/data" {
                tags "Data"
            }
            keys = container "Key store" "Vault keys sealed with the user's DPAPI." "Windows DPAPI" {
                tags "Data"
            }
            installer = container "Installer" "Installs the runtime for the current user, verifies every download by SHA-256, grants the AppContainer read and execute rights, runs the self-check." "PowerShell"
        }

        # System context
        user -> privacy "Protects and restores documents"
        operator -> privacy "Runs lower-level console operations"
        operator -> planner "Requests a public operation plan"
        planner -> operator "Returns a two-field plan for manual confirmation" "Static JSON"
        privacy -> sources "Downloads pinned installation files" "HTTPS, installer only"
        privacy -> provider "No connection; route closed" "HTTPS, BLOCK"

        # Containers
        user -> window "Uses"
        operator -> core "Runs privacyguard-chat" "Interactive Windows console"
        user -> installer "Runs once to install or update"
        installer -> sources "Downloads pinned files" "HTTPS with SHA-256 checks"
        installer -> core "Installs the runtime and runs the self-check" "Local files"
        window -> core "Sends commands, files and review decisions; receives results" "HTTP on 127.0.0.1 with launch token"
        core -> worker "Sends one document or one write instruction; receives untrusted DocumentIR or bytes" "Anonymous pipes or Docker stdio"
        core -> providerWorker "Sends approved bytes under a one-time permit; receives an untrusted event" "Docker stdio"
        providerWorker -> provider "No connection; HTTPS route registry empty" "HTTPS, BLOCK"
        core -> store "Reads and writes encrypted Vault records and sealed history" "SQLite"
        core -> keys "Unseals versioned keys" "DPAPI"

        # Components
        window -> server "Calls /api/*" "HTTP on 127.0.0.1"
        operator -> console "Enters the document, hidden question or plan and confirmation code"
        server -> workspace "Runs analyze, protect, restore, history and self-check"
        workspace -> ingestion "Extracts, analyzes, reviews and writes documents"
        workspace -> renderer "Renders labeled text"
        workspace -> vault "Tokenizes reviewed values and restores labels in one transaction"
        workspace -> history "Adds, finds, lists and deletes restore records"
        ingestion -> worker "Requests extraction or a protected copy" "Bounded IPC"
        ingestion -> detector "Scans each element"
        ingestion -> policy "Applies detection.v5 to every element and to review decisions"
        detector -> policy "Provides findings, evidence and the executed-rule inventory"
        vault -> store "Persists encrypted mappings, projections and live authority"
        vault -> keys "Uses encryption and indexing keys"
        history -> store "Persists sealed restore records"
        history -> keys "Seals names and label maps" "DPAPI"
        batch -> ingestion "Extracts and analyzes one part at a time"
        batch -> vault "Commits one projection per part"
        batch -> compute "Runs an optional approved computation per part"
        console -> gateway "Submits one job"
        gateway -> ingestion "Extracts and analyzes the document"
        gateway -> vault "Tokenizes and restores under current rights"
        gateway -> gate "Requests a permit for exact request bytes"
        gate -> policy "Checks the current policy version and projection"
        gate -> vault "Checks live rights and commits the dispatch reservation"
        gateway -> providerWorker "Exchanges approved bytes" "Docker stdio"
        gateway -> compute "Runs the preselected operation after the last round"
        compute -> policy "Checks the computation policy"
        compute -> vault "Reads scoped operands and seals the result"

        deploymentEnvironment "Desktop" {
            deploymentNode "Windows 10 or 11 workstation" "One user account; no administrator rights required." "Windows x64" {
                deploymentNode "Microsoft Edge" "App mode with a private profile in %LOCALAPPDATA%/PrivacyGuard/window." "Edge" {
                    containerInstance window
                }
                deploymentNode "User session" "Trusted boundary of the user's Windows account." "Windows" {
                    containerInstance core
                    containerInstance installer
                }
                deploymentNode "Data folder" "%LOCALAPPDATA%/PrivacyGuard/data, accessible to the user only." "NTFS" {
                    containerInstance store
                    containerInstance keys
                }
                deploymentNode "AppContainer PrivacyGuard.DocumentWorker" "Zero capabilities; read and execute on the program folder only; Job Object limits." "Windows AppContainer" {
                    containerInstance worker
                }
            }
        }

        deploymentEnvironment "Console" {
            deploymentNode "Windows workstation with Docker Desktop" "Trusted operator account with a private Vault directory." "Windows x64" {
                deploymentNode "Operator session" "Interactive console." "Windows" {
                    containerInstance core
                }
                deploymentNode "Private Vault directory" "Accessible to the operator account only." "NTFS / DPAPI" {
                    containerInstance store
                    containerInstance keys
                }
                deploymentNode "Linux Docker Engine" "Images referenced by immutable ID; no mounts; logging disabled." "Docker Desktop" {
                    deploymentNode "Parser container" "Network none, read-only root, UID 65534, seccomp." "Docker" {
                        containerInstance worker
                    }
                    deploymentNode "Provider container" "Network none; offline mock." "Docker" {
                        containerInstance providerWorker
                    }
                }
            }
        }
    }

    views {
        systemContext privacy "Context" {
            include *
            autoLayout lr
        }
        container privacy "Containers" {
            include *
            autoLayout lr
        }
        component core "TrustedProcess" {
            include *
            autoLayout lr
        }
        dynamic core "ProtectDocument" "Analysis, review, protection and output verification in the desktop application." {
            window -> server "Upload a document"
            server -> workspace "Start an analysis job"
            workspace -> ingestion "Extract and analyze"
            ingestion -> worker "Extract in a new isolated worker"
            ingestion -> detector "Scan every element"
            detector -> policy "Return findings and rule inventory"
            window -> server "Send review decisions and the protection method"
            server -> workspace "Start a protection job"
            workspace -> vault "Tokenize reviewed values (reversible mode)"
            workspace -> renderer "Render labeled text"
            workspace -> ingestion "Write the copy, then extract it again in a new worker and compare"
            workspace -> history "Store the restore record after verification"
            autoLayout lr
        }
        dynamic core "RestoreDocument" "Restoration of a protected file." {
            window -> server "Upload a protected file"
            server -> workspace "Start a restoration job"
            workspace -> history "Find the record by file SHA-256"
            workspace -> ingestion "Extract the file in a new worker"
            workspace -> vault "Resolve all labels in one transaction"
            workspace -> ingestion "Write and verify the restored copy"
            autoLayout lr
        }
        dynamic core "BlockedEgress" "Operator console with the HTTPS route requested." {
            operator -> console "Request a run with --https"
            console -> gateway "Build the provider route; the registry is empty, so ROUTE_UNQUALIFIED is returned before the document or the Vault is opened"
            autoLayout lr
        }
        deployment privacy "Desktop" "DesktopDeployment" {
            include *
            autoLayout lr
        }
        deployment privacy "Console" "ConsoleDeployment" {
            include *
            autoLayout lr
        }

        styles {
            element "Person" {
                shape Person
                background #17325a
                color #ffffff
            }
            element "Software System" {
                background #234979
                color #ffffff
            }
            element "Container" {
                background #2c608e
                color #ffffff
            }
            element "Component" {
                background #d9e9f7
                color #172e44
            }
            element "External" {
                background #555e70
                color #ffffff
            }
            element "Closed" {
                border dashed
            }
            element "Isolated" {
                background #6a527b
                color #ffffff
            }
            element "Data" {
                shape Cylinder
                background #24655f
                color #ffffff
            }
        }
    }
}
