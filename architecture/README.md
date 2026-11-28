# Ringent architecture

The design of Ringent, written for engineers who will build on it, operate it, review it or inherit it.
Every statement here comes from the code in this repository (file names are given so you can check it).
Where something is a recommendation, a measurement from one laptop or not yet proven against a real
provider, it says so. Nothing here describes a capability that does not exist.

| # | Document | Answers |
|---|---|---|
| 01 | [High-level design](01-hld.md) | What is the system, who uses it, what are its parts and external dependencies, which qualities matter, which decisions shaped it |
| 02 | [Low-level design](02-lld.md) | How the backend is built: layers, modules, interfaces, runtime pipeline, state machines, retry and idempotency rules |
| 03 | [Data model](03-data-model.md) | All 36 tables, relations and delete rules, state values, data lifecycle and retention |
| 04 | [Sequences](04-sequences.md) | Step-by-step flows: inbound and outbound calls, browser voice, transfers, webhooks, completion and billing, campaigns, deletion |
| 05 | [Deployment](05-deployment.md) | Processes, ports, topologies (local, Docker Compose, Hostinger, Kubernetes), configuration, scaling knobs, connection budget |
| 06 | [Security](06-security.md) | Trust boundaries, authentication, roles, tenant isolation, carrier webhook and token security, threat model |
| 08 | [Business workspace and CRM evaluation](08-business-workspace-crm-evaluation.md) | How team, knowledge, native and external CRM and templates should fit in. A plan: proposed parts are not built |
| 07 | [Reliability and performance](07-reliability-performance.md) | Failure modes, timeouts, retries, observability, measured numbers and their limits, capacity method |
| 10 | [RAG security hardening, retrieval and performance](10-rag-hardening.md) | What was found in the knowledge base pipeline, what was fixed, what was measured, what is still open |
| 12 | [Cost breakdown and model options](12-cost-breakdown-and-model-options.md) | Beginner-friendly: what one call-minute costs part by part, and the price and trade-offs of other speech-to-text, voice, language-model and embedding options |
| 11 | [Financial decision report](11-financial-decision-report.md) | Provider costs, cost per minute, margin of every pack and plan, short-call losses, loss-prevention gaps, owner decisions. Model: `scripts/finance/unit_economics.py` |

Also in the repository: `DEVELOPER_GUIDE.md` (rules for changing the code), `HANDOFF.md` (state of the work),
`RELEASE_READINESS.md` and `STAGING_VALIDATION.md` (what is and is not verified), `PRODUCTION_CHECKLIST.md`
(open items), `docs/` (product documentation, Mintlify).

## Reading the diagrams

Diagrams are [Mermaid](https://mermaid.js.org/) and render on GitHub, in VS Code (Markdown Preview Mermaid
Support) and in most documentation tools. Notation: C4 style for the HLD (context, containers, components),
UML-style class and state diagrams for the LLD, standard entity-relationship notation for the data model.

## Evidence labels used throughout

| Label | Meaning |
|---|---|
| **Implemented** | The code exists in this repository. |
| **Tested** | Automated tests cover it (backend 5,913 passed and UI 285 passed at the last full run). |
| **Measured (local)** | Measured on one laptop with mocked providers; see 07 for the limits. |
| **Not verified live** | Never run against a real carrier or a real speech or language-model provider. |
| **Proposal** | A recommendation, not current behaviour. |

## Keeping this current

Change a table, route group, process, port, provider contract or security rule: change the matching
document in the same pull request. `scripts/dump_docs_openapi.py` and the UI contract test already
protect the API surface; these documents protect the design.
