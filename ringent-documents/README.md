# Ringent documents

Everything written about Ringent in one place. Start with the role that fits you.

| I am... | Read in this order |
|---|---|
| New developer | `00-start-here/project-readme.md` -> `00-start-here/developer-guide.md` -> `01-architecture/README.md` -> `02-codebase-map/` |
| Backend developer | `01-architecture/02-lld.md`, `01-architecture/03-data-model.md`, `02-codebase-map/backend-api-routes.md`, `02-codebase-map/backend-modules.md`, `05-module-guides/` |
| Frontend developer | `02-codebase-map/frontend-pages.md`, `02-codebase-map/frontend-modules.md`, `05-module-guides/frontend-ui-readme.md` |
| Ops / DevOps | `01-architecture/05-deployment.md`, `04-operations-and-release/`, `02-codebase-map/ci-workflows.md`, `02-codebase-map/environment-variables.md` |
| Security reviewer | `01-architecture/06-security.md`, `04-operations-and-release/security-policy.md` |
| Product / finance | `03-product-and-pricing/`, `01-architecture/11-financial-decision-report.md` |
| Customer-facing docs writer | `06-product-docs-site/` |

## Folders

| Folder | What is inside |
|---|---|
| `00-start-here/` | README, developer guide, contributing rules, changelog, current state (handoff) |
| `01-architecture/` | Design: HLD, LLD, data model, sequences, deployment, security, reliability, CRM, RAG, financial decision report |
| `02-codebase-map/` | **Generated from the code**: repository map, backend routes, modules, tests, database tables and migrations, environment variables, web pages, CI workflows, frontend modules |
| `03-product-and-pricing/` | Pricing and costs, feature lists, rebrand plan |
| `04-operations-and-release/` | Production checklist, release readiness, staging validation, optimization notes, security policy, deployment guides, load test, evaluations |
| `05-module-guides/` | READMEs that live next to the code: frontend, SDKs, examples, telephony, campaigns, voicemail, gender detection |
| `06-product-docs-site/` | The customer-facing documentation site (Mintlify), complete with images |
| `07-developer-tooling/` | Instructions for AI coding assistants, agent skills, Claude commands, GitHub templates |
| `MANIFEST.md` | Every file in this folder and the original it was copied from, plus what was left out and why |

## Rules for this folder

- **Do not edit files here.** Pages in `00`, `01`, `03` to `07` are copies; edit the original (see `MANIFEST.md`), then rebuild. `02-codebase-map/` is generated from the code.
- Rebuild: `python scripts/docs_hub/build.py`. Check it is current (also fails if a new document was added and not mapped): `python scripts/docs_hub/build.py --check`.
- Naming: numbered folders give reading order; files are lowercase kebab-case, named by what they answer (`backend-api-routes.md`). Architecture files keep their numbers (`02-lld.md`) because they link to each other.
- Third-party code is not documented here: `pipecat/` is a git submodule (a fork of the Pipecat library).
