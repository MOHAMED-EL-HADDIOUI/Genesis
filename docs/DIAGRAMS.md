# Genesis — Architecture Diagrams

Render with any mermaid-compatible viewer (GitHub, VS Code, docs site).

## 1. System architecture

```mermaid
flowchart LR
    WEB["apps/web\nControl Center"] -->|"REST /api/v1 + SSE"| API["apps/api\nFastAPI"]
    API --> DB[("SQLite WAL\n20 tables")]
    API --> PKG["packages/*\nagents · orchestration · llm\ntools · security · sandbox\ntesting · context · git"]
    PKG --> GEN["generated_projects/<id>/\nPRD · ARCH · openapi · schema\napp · tests · Dockerfile"]
    API --> WRK["apps/worker\nfactory loop"]
    GEN --> SB["sandbox\ntemp dir + pytest"]
    SB --> GATES{"quality gates"}
    GATES -->|pass| DEP["deployments\nstaging"]
    GATES -->|fail| FIX["bug-hunter → patch → re-test"]
    FIX --> SB
```

## 2. Factory loop (the defining Genesis loop)

```mermaid
flowchart TD
    IDEA([IDEA]) --> PRD["PLAN / PRD\nrequirements-agent"]
    PRD --> ARCH["ARCHITECTURE\narchitecture-agent"]
    ARCH --> BUILD["BUILD\nbackend + frontend agents"]
    BUILD --> TEST["TEST\ntesting-agent · sandbox pytest"]
    TEST --> REV["REVIEW\ncode-review-agent"]
    REV --> SEC["SECURITY SCAN\nsecurity-agent"]
    SEC --> VAL{"VALIDATE\ngates"}
    VAL -->|FAIL| FIX["FIX\nbug-hunter + fix engine"]
    FIX --> TEST
    VAL -->|PASS| DEPLOY["DEPLOY\nstaging"]
    DEPLOY --> MON["MONITOR\nmetrics · audit · events"]
```

## 3. Project state machine

```mermaid
stateDiagram-v2
    [*] --> draft: project.create
    draft --> in_progress: run
    in_progress --> paused: pause
    paused --> in_progress: retry
    in_progress --> completed: factory gates pass
    in_progress --> validation: factory gates fail
    validation --> in_progress: retry
    in_progress --> review: approve
    in_progress --> planned: rollback
    in_progress --> cancelled: cancel
    paused --> cancelled: cancel
    completed --> [*]
    cancelled --> [*]
```

## 4. Database ER (core)

```mermaid
erDiagram
    orgs ||--o{ users : has
    orgs ||--o{ org_members : has
    orgs ||--o{ projects : owns
    projects ||--o{ workflows_tasks : has
    workflows_tasks ||--o{ agent_runs : spawns
    projects ||--o{ artifacts : produces
    projects ||--o{ files : contains
    projects ||--o{ issues : tracks
    projects ||--o{ test_runs : records
    projects ||--o{ security_scans : records
    projects ||--o{ deployments : releases
    projects ||--o{ decisions : logs
    projects ||--o{ model_usage : bills
    orgs ||--o{ audit_logs : audits
```

## 5. Request lifecycle

```mermaid
sequenceDiagram
    participant U as User / Dashboard
    participant A as FastAPI
    participant O as Orchestrator (factory)
    participant S as Sandbox (pytest)
    participant D as Deployment
    U->>A: POST /projects/:id/run
    A->>O: transition → in_progress
    O->>O: 11 agents × (task + agent_run + events)
    O->>S: run generated tests
    S-->>O: pass/fail
    O->>O: security scan + review + gates
    O->>D: staging deploy (or blocked)
    O-->>U: project {state, factory summary} + SSE events
```

## 6. Durable workflow: checkpoint → restart → resume (v0.3)

```mermaid
flowchart LR
    DEF["DAG define\nTaskGraph.add_task"] --> VAL{"levels()\nvalid?"}
    VAL -->|cycle/unknown dep<br/>400| FIX["fix deps"]
    FIX --> DEF
    VAL -->|ok| CKPT[("CHECKPOINT\nwf_workflows PENDING")]
    CKPT --> RUN["START\nready levels run"]
    RUN --> OK{"level green?"}
    OK -->|yes| CKPT2[("CHECKPOINT\ntasks COMPLETED")]
    CKPT2 --> MORE{"levels left?"}
    MORE -->|yes| RUN
    MORE -->|no| DONE(["COMPLETED"])
    OK -->|task failed| RETRY["RETRY task_id / all\nattempts++"]
    RETRY --> RUN
    RUN --> CRASH(["crash / restart"])
    CRASH --> RESUME["restart → resume\nfrom last checkpoint"]
    RESUME --> RUN
    CKPT --> CANCEL(["CANCEL\nnon-terminal → CANCELLED"])
```
