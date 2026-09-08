<div align="center">

<img src="assets/logo.svg" width="180" alt="Genesis logo">

# ⚡ GENESIS
### *The Autonomous AI Software Factory*

**Idea → Tested → Secured → Deployed. No humans in the loop. No excuses.**

[![Tests](https://img.shields.io/badge/tests-273%20passed-brightgreen?style=for-the-badge)](#-proof-not-promises)
[![Build](https://img.shields.io/badge/build-passing-2dd4bf?style=for-the-badge)](#-proof-not-promises)
[![Docker](https://img.shields.io/badge/docker-verified-2496ED?style=for-the-badge&logo=docker)](#-proof-not-promises)
[![Python](https://img.shields.io/badge/python-3.12-3776AB?style=for-the-badge&logo=python)](#tech-stack)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.1x-009688?style=for-the-badge&logo=fastapi)](#tech-stack)
[![React](https://img.shields.io/badge/React-Vite-61DAFB?style=for-the-badge&logo=react)](#tech-stack)
[![License](https://img.shields.io/badge/license-MIT-amber?style=for-the-badge)](#-author)

</div>

---

## 🌌 What is Genesis?

> A restaurant owner says: *"Build me a SaaS to manage my restaurants."*
> **Genesis delivers:** requirements, architecture, database, backend, frontend,
> tests, security scans, Docker image, staging deployment — *tested, reviewed,
> secured, and auditable.*

Genesis is not a chatbot. It is a **virtual engineering organization**: 22
specialized AI agents orchestrated through durable workflows, hardened
sandboxes, policy gates, and real cloud runtimes.

```mermaid
flowchart LR
    IDEA([💡 IDEA]) --> PLAN[📋 PLAN] --> ARCH[🏗️ ARCHITECT] --> BUILD[⚙️ BUILD]
    BUILD --> TEST[🧪 TEST] --> REVIEW[🔍 REVIEW] --> SEC[🛡️ SECURITY]
    SEC --> FIX[🔧 FIX] --> VAL[✅ VALIDATE] --> DEPLOY[🚀 DEPLOY]
    DEPLOY --> OBS[📡 OBSERVE] --> HEAL[💚 HEAL]
```

---

## ✨ Superpowers

| | |
|---|---|
| 🧠 **22 AI Agents** | Product, architecture, backend, frontend, security, DevOps… versioned, evaluated, governed |
| 🔁 **Self-Healing Loop** | Detect → classify → patch → retest → redeploy. Max 5 attempts, then honest `BLOCKED` with diagnosis |
| 🐳 **Real Isolation** | Docker sandbox (non-root, read-only FS, quotas, net-off) + K8s jobs — *verified in containers, not slides* |
| ☁️ **Cloud-Native** | AWS / Azure / GCP abstractions, Terraform gen, cost guards, canary 10→25→50→100 |
| 🔐 **Zero-Trust** | Policy engine, approvals with quorum, secret broker, prompt-injection shields, full audit trail |
| 📊 **Proof Dashboard** | Dark control center: DAGs, timelines, incidents, costs, SBOMs, release evidence |

---

## 🚀 Quickstart

```powershell
# 1 — setup
powershell -File scripts/setup.ps1

# 2 — run (API :8000 · Web :5173)
powershell -File scripts/dev.ps1

# 3 — prove it
python apps/cli/genesis.py verify-all --api-url http://localhost:8000
```

Or with the CLI:

```bash
python apps/cli/genesis.py project-create "Restaurant SaaS" --idea "auth, billing, dashboards"
python apps/cli/genesis.py run <project-id>
python apps/cli/genesis.py doctor          # PASS / WARN / FAIL / SKIPPED + fixes
```

---

## 🧪 Proof, not promises

| Check | Result |
|---|---|
| `pytest` | **273 passed · 2 skipped · 0 failed** |
| `tsc` + `vite build` | clean · green |
| Docker sandbox | nobody / read-only FS / net-none / quotas / zero leaks — live |
| K8s Job | `Complete` on a real cluster |
| Golden E2E (23 steps) | idea → … → rollback → incident → postmortem → release — green |
| `genesis verify-all` | **16 PASS · 2 WARN · 0 FAIL** |

> Honest statuses only: `IMPLEMENTED / VERIFIED LOCALLY / IN CONTAINER /
> INTEGRATION / CLOUD / SKIPPED / BLOCKED / FAILED`. Skipped (no cloud creds,
> no LLM key) is reported as skipped — never as passed.

---

## 🛠️ Tech Stack

`Python 3.12 · FastAPI · SQLite (WAL) · React + Vite + TypeScript · Docker ·
pytest · stdlib-first (no heavy deps)`

📚 Docs: [`docs/`](docs/) · Architecture [`ARCHITECTURE.md`](ARCHITECTURE.md) ·
Security [`SECURITY.md`](SECURITY.md) · [`CHANGELOG.md`](CHANGELOG.md)

---

## 👨‍💻 Author

<div align="center">

**Mohamed El Haddioui** — *AI Engineer crafting autonomous systems* 🤖

[![LinkedIn](https://img.shields.io/badge/LinkedIn-Connect-0A66C2?style=for-the-badge&logo=linkedin)](https://www.linkedin.com/in/mohamed-el-haddioui-ba8ba8170/)
[![Email](https://img.shields.io/badge/Email-Contact-EA4335?style=for-the-badge&logo=gmail)](mailto:mohamedelhaddioui99@gmail.com)
[![Portfolio](https://img.shields.io/badge/Portfolio-Visit-2dd4bf?style=for-the-badge&logo=google-chrome)](https://mohamedelhaddioui.netlify.app/)

*Built with obsession. Verified with evidence.* ⚡

</div>
