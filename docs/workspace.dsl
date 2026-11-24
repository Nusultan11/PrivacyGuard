workspace "PrivacyGuard AI" "C4 model of the local-first privacy gateway and its external boundary." {
    !impliedRelationships false

    model {
        user = person "Authorized user" "Uploads documents, submits a question and receives results under current permissions."
        admin = person "Policy administrator" "Manages policy versions, approved provider routes and retention."
        planner = softwareSystem "Claude Code or Codex" "Authors a public operation plan. Has no direct interface to the trusted Core." {
            tags "External"
        }
        provider = softwareSystem "External LLM provider" "Processes approved projections and returns untrusted structured events." {
            tags "External"
        }

        privacy = softwareSystem "PrivacyGuard AI" "Local extraction, pseudonymization, computation and controlled restoration." {
            ui = container "Desktop window" "Choose a document or paste text, review findings, choose protection, save, restore and view history. Loopback-only server with a per-launch token; also the legacy console." "Edge app window / HTML / Python http.server on 127.0.0.1"
            core = container "Privacy Core" "Authenticates, applies policy, manages sensitive data and authorizes outbound requests." "Python" {
                api = component "API and authorization" "Validates requests and resolves trusted scope, ACL and session." "Python / Vault ACL"
                batch = component "Local batch" "Consumes one scoped document partition at a time and emits reconciled local receipts." "Python / iterable manifest"
                jobs = component "Job orchestrator" "Bounded pending and active jobs, transactional leases, encrypted results and durable dispatch reservations." "Python"
                coverage = component "Ingestion and coverage" "Validates the parser result against the required document inventory." "Python"
                detector = component "Detection engine" "Detects policy categories using KZ/RU/EN recognizers and tracks source spans." "Presidio Analyzer"
                policy = component "Policy engine" "Evaluates profiles, versioned permissions and per-channel disclosure." "Python"
                tokenizer = component "Tokenizer" "Creates typed fragments in local projections from verified document decisions." "Python"
                vault = component "Secure Vault access" "Commits and resolves issued mappings using live scope, ACL and expiry." "SQLite / cryptography"
                gate = component "Security Quality Gate" "Checks coverage, residual data, exact wire bytes, route and active authorization." "Python"
                agent = component "Agent protocol adapter" "Builds outbound request bytes and validates inbound event envelopes." "Bounded UTF-8 JSON"
                compute = component "Secure computation broker" "Runs scoped operations over registered tables and issues sealed local result references." "Decimal / Python"
                restore = component "Response validation and restoration" "Validates answer AST and resolves permitted issued references." "Python"
                output = component "Output policy and export" "Checks current release permissions and emits safe local formats." "Python"
            }
            parser = container "Document worker" "Reads one document over stdio, returns typed values and inventory, or writes a protected copy, after verifying its isolation." "Windows AppContainer without capabilities + Job Object, or Linux Docker / seccomp; Python / PyMuPDF / OOXML" {
                tags "Isolated"
            }
            gateway = container "Provider Gateway" "One isolated worker per approved round. Offline mock or qualified single-destination TLS." "Restricted Python / HTTPS" {
                tags "Egress"
            }
            store = container "Local data store" "Encrypted data and an independent live authority database for ACL and deletion state." "SQLite / local filesystem" {
                tags "Data"
            }
            keys = container "Local keystore" "Holds versioned cryptographic keys for the trusted core." "Windows DPAPI / KeyStore" {
                tags "Data"
            }
        }

        user -> privacy "Uses secure document processing"
        user -> planner "Requests a public operation"
        planner -> user "Returns an untrusted summary or sum plan for manual confirmation" "Static JSON"
        admin -> privacy "Manages policies and provider routes"
        privacy -> provider "Planned exchange for a qualified route. Disabled in 0.10.0." "HTTPS"

        user -> ui "Uploads documents and views authorized results" "Authenticated local OS session"
        ui -> user "Displays an authorized result locally"
        admin -> core "Manages policies" "Trusted local Python calls"
        ui -> core "Submits commands and retrieves authorized status and results" "Trusted local Python calls"
        core -> parser "Sends one input and receives IR and coverage, or edits and receives a copy that is extracted again" "Bounded local IPC"
        core -> store "Persists encrypted projections and job results, live ACL and dispatch audit" "Local access"
        core -> keys "Obtains versioned local keys" "OS API"
        core -> gateway "Sends approved bytes using a one-time permit" "Dedicated bounded stdio"
        gateway -> core "Returns a bounded untrusted event" "Dedicated bounded stdio"
        gateway -> provider "Approved wire bytes for a qualified route. Disabled in 0.10.0." "Allowlisted HTTPS"
        provider -> gateway "Potential final answer or tool proposal after qualification" "HTTPS response"

        ui -> api "Submits authorized commands"
        api -> jobs "Creates or queries a scoped job"
        api -> batch "Supplies a trusted ordered manifest and receives local receipts"
        batch -> coverage "Validates extraction and logical record counts one partition at a time"
        batch -> policy "Applies the local document policy"
        batch -> vault "Commits a scoped local projection"
        batch -> compute "Executes an optional approved partition plan"
        api -> policy "Checks current permissions and requested purpose"
        api -> store "Uses scoped job and ACL repositories"
        jobs -> coverage "Requests validated extraction"
        coverage -> parser "Requests extraction with a fixed profile"
        coverage -> detector "Provides validated IR and source locations"
        detector -> policy "Provides typed findings and validation flags"
        policy -> tokenizer "Provides approved disclosure actions"
        tokenizer -> vault "Commits references and projection together"
        jobs -> agent "Starts a bounded provider round"
        agent -> gate "Submits final bytes, route and policy context"
        gate -> policy "Checks active access and egress profile"
        gate -> gateway "Releases verified bytes using a one-time permit"
        gateway -> agent "Returns an untrusted event from the provider"
        gate -> jobs "Blocks the action when any required check fails"
        api -> compute "Dispatches an authorized local computation"
        agent -> compute "Proposes one preselected operation for execution after the final round"
        compute -> policy "Checks allowlist, scope and release rules"
        compute -> vault "Reads scoped operands and commits a sealed result"
        compute -> api "Returns an opaque local reference or an approved local result"
        agent -> restore "Submits the bounded final answer AST"
        restore -> vault "Verifies issued references for masked display and resolves them when RESTORE is authorized"
        restore -> output "Passes the authorized local result"
        output -> policy "Rechecks release rights and export format"
        output -> api "Supplies final payload for authorized delivery"
        jobs -> store "Commits scoped job transitions and durable dispatch reservations"
        policy -> store "Reads policy versions, ACL and quota state"
        vault -> store "Reads and writes encrypted mappings in scope"
        vault -> keys "Uses encryption and indexing keys"

        deploymentEnvironment "MVP" {
            deploymentNode "Managed local host" "Trusted deployment boundary." "Workstation or server" {
                deploymentNode "Local interfaces" "Authenticated user-facing environment." "Interactive Windows CLI" {
                    containerInstance ui
                }
                deploymentNode "Trusted Core and local data" "Local account boundary. OS-level Core egress restrictions require separate qualification." "Windows / local ACL / DPAPI" {
                    containerInstance core
                    containerInstance store
                    containerInstance keys
                }
                deploymentNode "Parser sandbox" "Untrusted input boundary. No network, keys or vault mount." "Restricted worker" {
                    containerInstance parser
                }
                deploymentNode "Offline provider sandbox" "One mock worker per approved round, without a network interface other than loopback or a Vault mount." "Linux Docker / seccomp" {
                    containerInstance gateway
                }
            }
        }
    }

    views {
        systemContext privacy "Context" {
            include *
            include planner
            autoLayout lr
        }
        container privacy "Containers" {
            include *
            autoLayout lr
        }
        component core "CoreComponents" {
            include *
            autoLayout lr
        }
        dynamic privacy "SecureChat" {
            user -> ui "Upload a document and submit a question"
            ui -> core "Start an authenticated job"
            core -> parser "Extract with a complete coverage report"
            core -> store "Commit scoped references and a minimized projection"
            core -> gateway "Dispatch approved bytes and one-time permit"
            gateway -> core "Deliver the bounded response from the offline mock"
            core -> store "Read authorized values after a new access check"
            ui -> core "Retrieve the current authorized result"
            ui -> user "Display the restored result locally"
            autoLayout lr
        }
        dynamic core "SecureComputation" {
            agent -> gate "Validate the second-round receipt before computation"
            agent -> compute "After the final response, propose the preselected operation"
            compute -> policy "Check current access, operation and budget"
            compute -> vault "Resolve operands and seal the typed local outcome"
            compute -> api "Return an opaque local reference or an approved local result"
            autoLayout lr
        }
        dynamic core "BlockedEgress" {
            api -> jobs "Start an authenticated job"
            jobs -> coverage "Check the extraction result"
            jobs -> agent "Prepare a candidate round when coverage is known"
            agent -> gate "Evaluate prerequisites and exact wire bytes"
            gate -> jobs "Record BLOCKED for a missing prerequisite without issuing a permit"
            autoLayout lr
        }
        deployment * "MVP" "LocalDeployment" {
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
            element "Isolated" {
                background #6a527b
                color #ffffff
            }
            element "Egress" {
                background #8b501b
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
