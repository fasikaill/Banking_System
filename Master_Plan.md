# Master Plan: Banking System and Network Observability Prototype

**Project title:** Design and Implementation of a Banking System and Network Observability Prototype Using Open-Source Technologies  
**Project context:** Addis Ababa University — Computer Engineering Stream; internship project at Commercial Bank of Ethiopia (CBE)  
**Project type:** Isolated educational prototype; not a production banking system  
**Primary implementation approach:** Docker Compose for the banking application, database, and observability services; GNS3 as the separate network-emulation environment  
**Document role:** Source of truth for the primary Antigravity agent and all subsequent specialist agents

---

## 1. Project mission

Build a reproducible, isolated banking-style lab that demonstrates how network faults can affect banking application requests and transaction outcomes, and how an operator can investigate those effects from one observability platform.

The prototype must connect four areas:

1. **Network layer:** A simulated head office, data center, WAN core, and three branches in GNS3.
2. **Banking application layer:** A synthetic banking API built with Python and FastAPI.
3. **Data layer:** PostgreSQL storing fictional accounts, transactions, and ledger entries.
4. **Observability layer:** Prometheus for metrics, Grafana for dashboards and alerts, Loki for logs, and Grafana Alloy for log collection. Exporters and probes provide infrastructure and network metrics.

The central demonstration is: a fault is deliberately introduced into a branch network or application component; the monitoring system detects it; the branch's transaction outcomes change; and the operator can correlate the network, API, database, and log evidence.

## 2. Non-negotiable scope and safety rules

All agents must follow these constraints:

- Use fictional branches, synthetic accounts, synthetic identities, and generated transactions only.
- Do not connect to CBE production networks, systems, APIs, databases, devices, or customer information.
- Do not request, copy, scrape, or store real customer data, credentials, IP plans, internal diagrams, or other confidential CBE information.
- Do not represent this prototype as CBE's actual architecture, actual Core Banking System, or a production-ready banking platform.
- Clearly label all topology, traffic, service data, and performance results as simulated or lab-generated.
- Never expose PostgreSQL or monitoring administration ports to public networks. Expose only the API and web interfaces needed for the local lab, and restrict them with host firewall rules.
- Keep secrets out of source control. Use `.env` locally and commit only `.env.example` with placeholder values.
- Never hard-code real credentials, API keys, personal information, or financial data.
- This is an observability and engineering prototype. It is not a secure online banking product and must not be used to handle real money.

## 3. Architecture decisions

### 3.1 Deployment boundary

**Docker Compose will run the banking application services and observability services.** This includes the FastAPI backend, PostgreSQL database, database migration/initialization tasks, Prometheus, Grafana, Loki, Grafana Alloy, and required exporters.

**GNS3 remains a separate network-emulation tool/service.** It is not necessary or appropriate to force the GNS3 desktop application or GNS3 VM into the project's Docker Compose stack. GNS3 hosts the virtual network nodes and connects to the Docker-hosted API and monitoring stack through a dedicated lab interface or Cloud-node connection.

Network connectivity between GNS3 and Docker must be proven early. Do not assume that Docker Desktop, WSL2, a GNS3 VM, and a Windows host can route to one another automatically.

### 3.2 Logical architecture

```text
               GNS3 NETWORK-EMULATION ENVIRONMENT

 Branch 1 client ---- BR-1 router ---\
 Branch 2 client ---- BR-2 router ----+---- WAN core ---- DC router
 Branch 3 client ---- BR-3 router ---/                    |
                                                       Lab/Cloud link
                                                            |
                                                            v
+-----------------------------------------------------------------------+
|                    DOCKER COMPOSE ON DEVELOPMENT HOST                |
|                                                                       |
|  Banking API (FastAPI) <----------> PostgreSQL                        |
|       |                                  |                            |
|       | /metrics                         | postgres-exporter          |
|       |                                  |                            |
|       +-------------------+--------------+                            |
|                           v                                           |
|                       Prometheus <------ SNMP Exporter <--- GNS3 nodes |
|                           ^                                           |
|                           +---------- Blackbox Exporter <--- probes   |
|                                                                       |
|  API/container logs ---> Grafana Alloy ---> Loki                      |
|                                                                       |
|  Grafana queries Prometheus and Loki; dashboards and alerts           |
+-----------------------------------------------------------------------+
```

This diagram is logical, not a guarantee of automatic routing. The actual adapter, subnet, routes, and firewall configuration must be recorded in `docs/network-integration.md` after testing.

### 3.3 Required technology choices

| Area | Technology | Responsibility |
|---|---|---|
| Network emulation | GNS3 | Head office, data center, WAN, branches, routing and controlled link faults |
| Lightweight routers | Linux nodes with FRRouting (FRR) and Net-SNMP, where supported | Routing and SNMP telemetry in the lab |
| Banking backend | Python + FastAPI | Synthetic banking API and business logic |
| Database | PostgreSQL | Accounts, transaction records, and ledger entries |
| ORM and migrations | SQLAlchemy 2.x + Alembic | Database access and controlled schema changes |
| API server | Uvicorn | Runs FastAPI |
| Application metrics | Prometheus Python client / FastAPI instrumentation | Exposes HTTP and business metrics |
| Metrics store | Prometheus | Scrapes and stores time-series metrics |
| Router metrics | Prometheus SNMP Exporter | Converts SNMP device data to Prometheus metrics |
| Reachability/latency | Prometheus Blackbox Exporter | ICMP/TCP/HTTP probe metrics; packet loss inferred from probe results over time |
| Database metrics | postgres_exporter | PostgreSQL health and performance metrics |
| Log pipeline | Grafana Alloy + Loki | Collects, forwards, stores, and queries structured logs |
| Visualization and alerting | Grafana OSS | Dashboards, queries, alert rules, and incident views |
| Runtime | Docker Engine + Docker Compose | Runs app, database, and observability services |
| Source control | Git | Version history and collaboration |
| Development | VS Code or equivalent | Code and configuration editing |

Use maintained, compatible versions verified against official documentation when implementation begins. Pin image tags and Python dependencies. Do not use `latest` tags in committed deployment files.

### 3.4 Architecture principles

- **Modular services:** backend, database, metrics, logs, and visualization remain separate services.
- **Docker-first deployment:** services should be started and stopped through documented Compose commands.
- **Configuration outside source:** environment variables and mounted config files control deployment.
- **Network separation:** separate application/data traffic from management/telemetry traffic in the GNS3 design where feasible.
- **Branch attribution:** each transaction/client metric must carry a bounded `branch_id` value so branch network and transaction behavior can be compared.
- **Low-cardinality metrics:** transaction IDs, account IDs, customer IDs, correlation IDs, and other unique values must never be Prometheus labels. Keep those identifiers in database records and structured logs only.
- **Reproducibility:** seed scripts, migrations, Compose files, and GNS3 configuration must be documented and version-controlled.
- **Incremental delivery:** build and verify a minimum working vertical slice before adding all dashboards and failure scenarios.

## 4. Target functional scope

### 4.1 Simulated network

The planned topology contains:

- One head-office router (HO-R1).
- One data-center router (DC-R1).
- One WAN/provider-core router (WAN-R1).
- Three branch routers (BR-1, BR-2, BR-3).
- At least one lightweight client node per branch to generate API traffic.
- A dedicated management/telemetry path or network where the GNS3 setup permits it.

Each branch should be assigned a distinct subnet and a stable `branch_id`. Configure routing and verify that each branch client can reach the API through the intended simulated path. Store the final IP plan and topology diagram in `docs/`.

Do not use a real bank's internal IP addressing plan. Use a private, fictional lab address plan and avoid collisions with the host's existing LAN, VPN, Docker, WSL2, or GNS3 networks.

### 4.2 Banking API features

The API is a logical educational simulation, not a full Core Banking System. It should support:

- Create a synthetic customer/account.
- Retrieve account balance.
- Deposit funds.
- Withdraw funds.
- Transfer funds between two synthetic accounts.
- Retrieve a transaction by its transaction ID.
- Health and readiness checks.
- Prometheus metrics endpoint.

Suggested initial API routes (final naming may be adjusted once and then documented):

| Method | Route | Purpose |
|---|---|---|
| `POST` | `/api/v1/accounts` | Create a synthetic account |
| `GET` | `/api/v1/accounts/{account_id}` | Retrieve account metadata safe for the demo |
| `GET` | `/api/v1/accounts/{account_id}/balance` | Retrieve balance |
| `POST` | `/api/v1/transactions/deposit` | Deposit funds |
| `POST` | `/api/v1/transactions/withdrawal` | Withdraw funds |
| `POST` | `/api/v1/transactions/transfer` | Transfer funds |
| `GET` | `/api/v1/transactions/{transaction_id}` | Retrieve transaction status/details |
| `GET` | `/health/live` | Process liveness |
| `GET` | `/health/ready` | Readiness including database connectivity |
| `GET` | `/metrics` | Prometheus metrics |

Use versioned routes and Pydantic request/response schemas. Generate OpenAPI documentation through FastAPI.

### 4.3 Transaction behavior and financial correctness

Although this is a simulation, money-handling code must be consistent and testable:

- Use Python `Decimal` and PostgreSQL `NUMERIC`/`DECIMAL` for amounts. Never use binary floating-point values for money.
- Define one demo currency (ETB may be used for presentation) and document that amounts are synthetic and have no monetary value.
- Reject zero or negative transaction amounts.
- Use database transactions for every monetary operation.
- A transfer must debit the source account and credit the destination account atomically: both changes commit or neither does.
- Prevent overdrafts unless an explicitly documented demo rule permits them. Default behavior is to reject a withdrawal/transfer that exceeds available balance.
- Use row-level locking or an equivalent concurrency-safe method when updating balances. Lock accounts in a deterministic order for transfers to reduce deadlock risk.
- Implement idempotency for write operations. Repeating the same request with the same idempotency key must not apply the transaction twice.
- Use UUIDs for internal IDs. Generate clearly fictional account numbers; do not use real customer identifiers.
- Store timestamps in UTC and return ISO 8601 timestamps.
- Keep an auditable transaction record and ledger entries. For a transfer, create balanced debit and credit entries in the same database transaction.
- Do not delete completed transactions or ledger entries through the API.
- Use explicit transaction states such as `INITIATED`, `VALIDATED`, `PROCESSING`, `COMPLETED`, `FAILED`, `PENDING`, and `REVERSED` only where the implemented workflow genuinely supports them. Do not claim to implement reversal if it is not implemented and tested.

Recommended initial data entities:

1. `customers`: synthetic customer profile with minimal fictional fields.
2. `accounts`: account ID, fictional account number, customer ID, currency, balance, status, creation timestamp.
3. `transactions`: transaction ID, type, status, amount, currency, source/destination account references, branch ID, channel, idempotency key, correlation ID, timestamps, failure code/message safe for logs.
4. `ledger_entries`: transaction ID, account ID, entry direction (`DEBIT` or `CREDIT`), amount, currency, timestamp.

The implementation agent may refine the schema, but must document the final design and provide migrations and tests. If account balance is stored as a cached value, update it in the same database transaction as the ledger entries and add tests that verify the balance equals the ledger-derived balance.

### 4.4 Synthetic data and traffic generation

- Provide a repeatable seed script that creates at least 500 synthetic accounts, as stated in the proposal.
- Provide a configurable traffic generator that sends deposits, withdrawals, transfers, and balance requests at a configurable request rate.
- Include branch identity (`branch_id`) and channel (`BRANCH`, `ATM`, `POS`, or another explicitly supported demo channel) in requests.
- Provide deterministic mode with a fixed random seed for repeatable tests.
- Provide a low-load default suitable for a student laptop, plus configurable higher rates for load experiments.
- Keep traffic generation separate from the API process. Branch traffic intended to demonstrate GNS3 WAN failures must traverse the GNS3 route, not bypass it through a direct Docker-network connection.

## 5. Observability specification

### 5.1 Metrics

At minimum, expose or collect:

**Application metrics**
- HTTP request count by method, route template, status class, and service.
- HTTP request duration histogram.
- In-flight request gauge if supported.
- Banking transaction count by branch, channel, transaction type, and outcome.
- Banking transaction processing duration histogram by branch, channel, and transaction type.
- Transaction generator attempts, successes, failures, and client-observed duration by branch.

**Database metrics**
- PostgreSQL up/availability.
- Active and idle connections.
- Commits and rollbacks.
- Database size and other safe exporter metrics.

**Network metrics**
- SNMP device reachability and uptime where available.
- Interface input/output octet rates and interface status where the chosen node exposes them.
- ICMP probe success and round-trip time per branch.
- Packet loss calculated from failed probes over a defined time window.

**Operational metrics**
- Prometheus target health.
- Exporter health.
- Container/service availability where feasible.

Use counters for cumulative events, gauges for current values, and histograms for duration distributions. Avoid high-cardinality labels. Never use a transaction ID, account ID, correlation ID, or arbitrary error text as a Prometheus label.

### 5.2 Logs

Use structured JSON application logs. Include only useful synthetic/lab fields such as:

- `timestamp`, `level`, `service`, `environment`.
- `branch_id`, `channel`, `transaction_type`, `status`.
- `transaction_id` and `correlation_id` for request-level investigation.
- A stable error code and safe diagnostic message.

Do not log passwords, secrets, authorization headers, database connection strings, or full account details. Use middleware to propagate or create a correlation ID and include it in every relevant log event and response header.

Grafana Alloy must collect container/application logs and forward them to Loki. Use Alloy rather than starting a new Promtail-based implementation.

### 5.3 Dashboards

The minimum deliverable is four useful dashboards, aligned with the project's objectives:

1. **Network dashboard:** branch reachability, router/interface availability, latency, packet loss, and WAN traffic.
2. **Application and database dashboard:** API request rate, response-time percentiles, error rate, database availability, and connections.
3. **Transaction dashboard:** transaction rate, successful/failed transactions, success rate, transaction duration, channel and branch breakdown.
4. **Incident correlation dashboard:** selected branch's network metrics and client-side transaction outcomes on a common time axis, with relevant Loki logs.

Use clear panel names, units, descriptions, and sensible time ranges. The dashboard should make it possible to distinguish a branch-specific network issue from an API-wide or database-wide issue.

### 5.4 Alerts

Configure and test alerts for at least:

- Branch unreachable.
- High branch latency.
- Sustained packet loss.
- Banking API unavailable or high error rate.
- PostgreSQL unavailable.
- Abnormally high transaction failure rate.

Thresholds should be established using a normal baseline and then documented. The proposal's target is that alerts fire within two minutes of fault onset; this is a target to test, not a guaranteed property. Start with Grafana alerting. Add Alertmanager only if a demonstrated notification-routing requirement needs it.

## 6. Repository structure

Create and maintain a clean structure similar to:

```text
banking-observability-prototype/
├── Master_Plan.md
├── README.md
├── .gitignore
├── .env.example
├── docker-compose.yml
├── docker-compose.override.yml.example
├── Makefile                         # optional convenience commands
├── docs/
│   ├── architecture.md
│   ├── network-integration.md
│   ├── ip-addressing-plan.md
│   ├── api-contract.md
│   ├── database-design.md
│   ├── observability-design.md
│   ├── decisions/                   # architecture decision records
│   ├── runbooks/
│   └── test-results/
├── banking-app/
│   ├── Dockerfile
│   ├── pyproject.toml               # or requirements files; choose one approach
│   ├── alembic.ini
│   ├── alembic/
│   ├── app/
│   │   ├── main.py
│   │   ├── api/
│   │   ├── core/
│   │   ├── db/
│   │   ├── models/
│   │   ├── schemas/
│   │   ├── services/
│   │   ├── observability/
│   │   └── logging/
│   └── tests/
├── traffic-generator/
│   ├── Dockerfile
│   ├── generator/
│   └── tests/
├── monitoring/
│   ├── prometheus/
│   │   ├── prometheus.yml
│   │   └── alert-rules.yml
│   ├── grafana/
│   │   ├── provisioning/
│   │   └── dashboards/
│   ├── loki/
│   │   └── loki-config.yml
│   ├── alloy/
│   │   └── config.alloy
│   ├── snmp-exporter/
│   │   └── snmp.yml
│   └── blackbox-exporter/
│       └── blackbox.yml
├── network/
│   ├── gns3/                        # project exports, notes, topology assets
│   ├── router-configs/
│   ├── client-configs/
│   └── scripts/
├── scripts/
│   ├── wait-for-services.*
│   ├── seed_data.*
│   └── smoke_test.*
└── .github/                         # optional CI workflows
```

The agent may adjust the structure if there is a clear reason, but must avoid duplicate config locations and document any deviation.

## 7. Docker and service design requirements

### 7.1 Compose services

The initial Compose stack should include:

| Compose service | Purpose | Network exposure |
|---|---|---|
| `api` | FastAPI banking application | Publish API port to the host for local/GNS3 lab access; restrict through host firewall |
| `postgres` | Banking database | Internal Docker network only; no public host port by default |
| `prometheus` | Metrics storage and scraping | Local host access for administration; not public |
| `grafana` | Dashboards and alerting | Local host access; change default admin password |
| `loki` | Log storage | Internal Docker network only, unless local diagnosis requires host access |
| `alloy` | Log collection and forwarding | Internal access to Loki; read-only log mounts where possible |
| `snmp-exporter` | SNMP polling adapter | Reach GNS3 management IPs through verified host/GNS3 routes |
| `blackbox-exporter` | ICMP/TCP/HTTP probes | Probe only configured lab targets |
| `postgres-exporter` | Database metrics | Internal access to PostgreSQL |
| `traffic-generator` | Optional in-Compose local traffic generator | Use only for local smoke/load tests; branch-specific WAN tests must traverse GNS3 |

Do not add unnecessary services. Alertmanager, tracing backends, reverse proxies, and authentication services are optional and should be added only after the base stack is working and a requirement is documented.

### 7.2 Compose quality requirements

- Use a named persistent volume for PostgreSQL and appropriate persistence for Prometheus, Grafana, and Loki where needed.
- Add health checks and service dependencies where appropriate; do not rely only on `depends_on` for readiness.
- Use a non-root user in custom application containers where practical.
- Use a small production-style Python image and a `.dockerignore` file.
- Use read-only mounts for configuration and logs when practical.
- Do not mount the Docker socket into services unless there is a specifically reviewed need.
- Separate internal application/database networking from monitoring access where practical.
- Bind administrative web ports to loopback by default. Document any change needed for GNS3 access.
- Use `.env` for local secrets and `.env.example` for variable names and safe placeholders.
- Never commit generated database files, secrets, local data volumes, or machine-specific GNS3 runtime files.
- Pin image versions and Python dependencies. Record the chosen versions in `docs/architecture.md` or a version manifest.

## 8. Agent organization and ownership

The primary Antigravity agent is the **Lead Orchestrator / Integrator**. It owns the Master Plan, repository conventions, cross-service integration, acceptance criteria, and final verification. It may delegate bounded tasks to specialist agents.

| Agent role | Main ownership | Expected outputs |
|---|---|---|
| Lead Orchestrator / Integrator | Overall coordination, interfaces, integration, decisions, release readiness | Master plan updates, task assignments, integration tests, final README |
| Backend Agent | FastAPI routes, business rules, validation, metrics, structured logs | API code, OpenAPI, backend tests, Dockerfile |
| Database Agent | Schema, constraints, migrations, seed data, transaction integrity | SQLAlchemy models, Alembic migrations, database tests, schema document |
| Docker/DevOps Agent | Compose, Dockerfiles, volumes, health checks, environment setup | Compose stack, `.env.example`, startup/backup/reset instructions |
| Observability Agent | Prometheus, exporters, Loki, Alloy, Grafana, alerts | Scrape configs, log pipeline, dashboards, alert rules, test evidence |
| Network Agent | GNS3 topology, addressing, routing, SNMP, branch path to API | GNS3 project/topology, configs, IP plan, connectivity evidence |
| QA/Security Agent | API, transaction, integration, failure, and configuration tests | Test suite, threat/risk checklist, test report, remediation list |
| Documentation Agent | Setup guide, architecture, runbooks, final handover | Clear docs and demonstration guide |

One agent may perform multiple roles if Antigravity does not support parallel specialist agents. Do not create agents simply for the sake of parallelism.

### 8.1 Collaboration rules

- The Lead Orchestrator assigns each task with an owner, inputs, expected files, acceptance tests, and dependencies.
- Each specialist must inspect existing code before changing it.
- Specialists must not overwrite another agent's files or change shared interfaces without notifying the Lead Orchestrator.
- The Lead Orchestrator alone approves changes to shared API contracts, Compose service names, environment-variable names, database schema direction, and metric names.
- Each completed task must include a short handover note: files changed, decisions made, commands run, tests passed/failed, known limitations, and next dependency.
- Record important architecture choices in `docs/decisions/` using short ADRs.
- Prefer small, reviewable changes over a large one-shot code generation.

## 9. Phased implementation plan

Do not attempt the full system in one unverified code-generation pass. Complete each phase, test it, and record evidence before moving on.

### Phase 0 — Repository and environment discovery

**Goal:** Understand the current workstation and create a safe, reproducible project workspace.

Tasks:
- Inspect the existing repository/workspace before creating files.
- Identify OS, Docker Engine/Compose availability, GNS3 installation mode (local server or GNS3 VM), and available RAM/CPU/disk if accessible.
- Do not alter GNS3 installation settings without user approval.
- Create the repository structure, `.gitignore`, `.env.example`, and initial README.
- Verify Docker can run a harmless test container and Compose is available.
- Draft the GNS3-to-Docker connectivity test plan.

**Exit criteria:** Repository initialized; tools and assumptions documented; no secrets committed; Docker Compose works.

### Phase 1 — Banking API and database MVP (start here)

**Goal:** One working banking API and PostgreSQL database, both running in Docker.

Tasks:
- Create FastAPI application skeleton and health/readiness endpoints.
- Create PostgreSQL service and persistent volume.
- Add SQLAlchemy and Alembic migrations.
- Implement synthetic account creation and balance inquiry.
- Implement deposit, withdrawal, and atomic transfer with Decimal amounts, transaction boundaries, ledger entries, and idempotency.
- Add deterministic seed script creating at least 500 fictional accounts.
- Add tests for normal operations, invalid amounts, insufficient funds, rollback, duplicate idempotency keys, and concurrent transfers.
- Add structured logs and correlation IDs.
- Add `/metrics` endpoint with initial API and transaction metrics.

**Exit criteria:** `docker compose up --build` starts API and database; migrations and seed run; core API operations pass automated tests; balances and ledger remain consistent; health endpoints work.

### Phase 2 — Local traffic generation and API verification

**Goal:** Generate repeatable synthetic traffic and prove API metrics are accurate.

Tasks:
- Build a separate configurable traffic-generator service/container.
- Generate multiple transaction types and outcomes at adjustable rates.
- Include branch and channel labels in requests.
- Record client-observed request results and response durations.
- Check generator counts against database transaction records.

**Exit criteria:** Controlled traffic can be started/stopped; successful and failed operations can be reconciled with stored records; metrics distinguish branch and outcome without high-cardinality labels.

### Phase 3 — Observability stack in Docker

**Goal:** Deploy and verify metrics and logs centrally.

Tasks:
- Add Prometheus, Grafana, Loki, Alloy, and PostgreSQL Exporter to Compose.
- Add SNMP Exporter and Blackbox Exporter with minimal, documented configurations.
- Configure Prometheus jobs for API, PostgreSQL exporter, Blackbox Exporter, and SNMP Exporter.
- Provision Grafana data sources automatically.
- Configure Alloy to collect application logs and send them to Loki.
- Confirm `/metrics`, Prometheus targets, Grafana data sources, and Loki queries work.

**Exit criteria:** Core metrics are queryable in Prometheus; application logs are searchable in Loki; Grafana can query both data sources; all services have health checks or documented validation commands.

### Phase 4 — GNS3 topology and end-to-end network integration

**Goal:** Connect branch traffic and network telemetry through the simulated topology.

Tasks:
- Build the head office, data center, WAN core, and three branch topology.
- Configure fictional subnets, router interfaces, routing, and a management/telemetry path where feasible.
- Configure Linux/FRR router nodes with Net-SNMP agents when supported.
- Connect the GNS3 network to the Docker-hosted API through a dedicated lab interface/Cloud node.
- Ensure branch clients reach the API through the GNS3 WAN path.
- Ensure the Docker-hosted exporters can reach router management addresses; if not, document and test a supported route/adapter alternative.
- Prove that disabling one branch WAN path prevents that branch from reaching the API while other branches remain connected.

**Exit criteria:** Each branch can reach the API through the expected route; SNMP and ICMP/Blackbox measurements are collected where supported; the network path and host-specific configuration are documented.

### Phase 5 — Dashboards and alerts

**Goal:** Make the end-to-end state understandable to an operator.

Tasks:
- Create the four required dashboards.
- Use consistent branch identifiers across application, client, and network measurements.
- Add the six required alert rules.
- Add useful descriptions, units, thresholds, and runbook links to panels/alerts.
- Verify no high-cardinality labels or sensitive data appear in metrics/logs.

**Exit criteria:** Dashboards show the required metrics; alerts fire and resolve during controlled tests; a single branch can be investigated across network, transaction, and log views.

### Phase 6 — Failure injection and evaluation

**Goal:** Demonstrate the value and limitations of the prototype with repeatable experiments.

Required scenarios:
1. Branch WAN disconnection.
2. High network latency.
3. Packet loss.
4. Banking API failure.
5. PostgreSQL unavailability.
6. Increased transaction volume until performance degrades.

For each scenario:
- Establish and record a healthy baseline.
- State the fault injection method and exact start time.
- Record network metrics, client transaction metrics, API metrics, database metrics, and relevant logs.
- Record alert firing time and recovery time.
- Restore the system and verify alert resolution.
- Repeat each scenario three times where practical.

Measure:
- Mean Time to Detect (MTTD): alert time minus fault start time.
- Recovery time: service recovery time minus fault start time. If MTTR is used, define precisely whether it ends at service restoration or alert resolution and apply that definition consistently.
- Transaction success/failure rate and response-time changes.
- Resource consumption of the stack.

**Exit criteria:** Test report contains method, observations, measurements, repeat counts, limitations, and evidence; no result is fabricated.

### Phase 7 — Final hardening, documentation, and demo

**Goal:** Deliver a reproducible project that another student can start and understand.

Tasks:
- Review security boundaries, secrets, open ports, and synthetic-data guarantees.
- Add setup, start, stop, reset, seed, test, backup, and troubleshooting instructions.
- Export GNS3 topology and Grafana dashboards where feasible.
- Include a clean `.env.example` and a documented version list.
- Run all tests from a clean checkout or document any limitation.
- Prepare a demonstration script showing normal operation, one branch failure, one application/database failure, and recovery.

**Exit criteria:** A reviewer can reproduce the demo using the README and files in the repository; known limitations are stated honestly.

## 10. Minimum API and database acceptance tests

At minimum, automate these cases:

1. Create account with valid synthetic data.
2. Reject invalid or duplicate account creation according to documented rules.
3. Return correct initial balance.
4. Deposit increases balance and creates one transaction plus corresponding ledger entry.
5. Withdrawal decreases balance when funds are sufficient.
6. Withdrawal is rejected when funds are insufficient, without changing balance.
7. Transfer debits and credits exactly once and creates balanced ledger entries.
8. Failed transfer leaves both account balances unchanged.
9. Repeated write request with same idempotency key does not duplicate the financial effect.
10. Concurrent transfers do not create negative balances or inconsistent ledger totals.
11. Health and readiness endpoints return expected status.
12. Metrics endpoint exposes expected counters/histograms.
13. Correlation ID is present in response and structured logs.

## 11. Initial project success criteria

The project is considered successfully implemented when:

- The Docker Compose stack starts the backend, database, and observability components reliably.
- At least 500 synthetic accounts can be seeded.
- The API supports account creation, balance inquiry, deposits, withdrawals, and transfers.
- Transaction updates are atomic, idempotent, and reconciled with ledger entries.
- The GNS3 topology represents the head office, data center, WAN core, and three branches.
- Branch traffic reaches the API through the simulated network path.
- Network, API, database, and transaction metrics are collected where technically supported.
- Application logs are searchable in Loki with correlation IDs and branch context.
- At least four Grafana dashboards and six alert conditions are implemented and tested.
- The six failure scenarios are demonstrated and results are recorded honestly.
- The project remains isolated and uses synthetic data only.

## 12. Initial work order for the primary agent

The first implementation milestone is **not** to build every component. Start with the banking application vertical slice:

1. Inspect the workspace and report what already exists.
2. Create the repository structure and project conventions.
3. Implement the Dockerized FastAPI + PostgreSQL MVP.
4. Add schema migrations, seed data, transaction correctness, structured logs, and basic metrics.
5. Write and run automated tests.
6. Provide exact commands to build, start, inspect, seed, test, and stop the services.
7. Summarize what is complete, what failed, what assumptions need confirmation, and what Phase 2 should do.

Do not begin GNS3 routing integration until the API and database MVP is working locally in Docker.

## 13. Required handover format for every agent task

Every agent must finish with this summary:

- **Task:** What was assigned.
- **Files changed:** Exact paths.
- **Implementation:** What was built or modified.
- **Commands run:** Exact commands.
- **Tests:** Passed, failed, skipped, and why.
- **Decisions:** Any technical decisions and their reasons.
- **Limitations/risks:** What remains unresolved.
- **Next step:** The smallest logically next task.

## 14. Decision and change control

If an agent discovers a technical limitation or proposes a different tool or architecture:

1. Explain the current plan and the limitation with evidence.
2. Present the smallest viable alternative.
3. Explain impact on cost, complexity, resource use, and project objectives.
4. Record the decision in `docs/decisions/`.
5. Update this Master Plan only after the Lead Orchestrator approves the change.

Do not silently replace GNS3, FastAPI, PostgreSQL, Prometheus, Grafana, Loki, or Alloy. Do not add distributed tracing, Kubernetes, Kafka, microservices, or other advanced infrastructure unless a clearly demonstrated requirement justifies it.

---

## Appendix A — Commands expected in the project README

The agent should implement and document commands equivalent to the following (actual service names may differ):

```bash
# Build and start the Dockerized services
docker compose up --build -d

# View service status
docker compose ps

# Follow logs
docker compose logs -f api postgres

# Apply database migrations
docker compose exec api alembic upgrade head

# Seed synthetic data
docker compose exec api python -m app.db.seed

# Run backend tests
docker compose run --rm api pytest

# Stop services without deleting persistent data
docker compose down

# Stop services and delete local volumes (destructive; document clearly)
docker compose down -v
```

Do not assume these exact module paths before implementation; make the README commands match the actual code.

## Appendix B — Key project terminology

- **Observability:** Using telemetry such as metrics and logs to understand system behavior.
- **Metric:** A numeric measurement tracked over time.
- **Log:** A timestamped record of an event.
- **Exporter:** A service that exposes measurements in a format Prometheus can scrape.
- **Branch ID:** A bounded synthetic identifier such as `BR-01`, `BR-02`, or `BR-03`.
- **Correlation ID:** A request-level identifier used to connect logs and investigation evidence; not a Prometheus label.
- **Idempotency key:** A client-provided key that ensures retrying a write request does not apply the financial effect more than once.
- **MTTD:** Time from fault introduction to detection.
- **MTTR:** A recovery-time metric whose start/end definition must be stated consistently.

**End of Master Plan.** Treat this document as the project's working source of truth. Update it only through documented, approved decisions.
