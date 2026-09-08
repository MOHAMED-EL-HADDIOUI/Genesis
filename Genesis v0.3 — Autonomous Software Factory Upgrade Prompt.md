# GENESIS v0.3 — AUTONOMOUS SOFTWARE FACTORY
## Next Engineering Mission

You are continuing development of the existing **Genesis AI Software Factory**.

The previous release **v0.2.0 is already implemented and verified**.

Existing verified capabilities include:

- GitHub + Google OAuth
- advanced rolling / blue-green / canary deployment strategies
- deployment health gates and rollback
- repository risk analysis
- TF-IDF repository search
- live LLM adapters through ModelRouter
- deterministic local fallback
- frontend typed clients
- 47 passing Python tests
- TypeScript build passing
- validation scripts passing

Do NOT rebuild existing functionality from scratch.

Your mission is to evolve Genesis from a functional platform into a **genuinely autonomous, durable, self-correcting AI Software Factory**.

The central objective of this release is:

```text
IDEA
 ↓
PLAN
 ↓
ARCHITECT
 ↓
CREATE REPOSITORY
 ↓
IMPLEMENT
 ↓
EXECUTE
 ↓
OBSERVE
 ↓
TEST
 ↓
REVIEW
 ↓
SECURITY
 ↓
FIX
 ↓
RETEST
 ↓
VALIDATE
 ↓
DEPLOY
 ↓
MONITOR
 ↓
MAINTAIN
```

The most important requirement:

> Genesis must stop being primarily an orchestration dashboard and become an engine that can actually take a software requirement, modify a real repository, execute the resulting system, detect failures, repair them, and prove the resulting state.

---

# 1. FIRST: INSPECT THE EXISTING IMPLEMENTATION

Before writing code:

```text
Inspect repository
Inspect architecture
Inspect database
Inspect workflow engine
Inspect existing agents
Inspect LLM adapters
Inspect ModelRouter
Inspect deployment system
Inspect tests
Inspect frontend
Inspect security controls
Inspect Git integration
```

Do not assume architecture.

Identify:

```text
existing capability
missing capability
partial implementation
duplicate implementation
technical debt
unsafe behavior
mock-only behavior
hardcoded behavior
```

Create:

```text
V030_GAP_ANALYSIS.md
```

with:

```text
Existing
Missing
Broken
Needs hardening
Needs integration
```

Then create:

```text
V030_IMPLEMENTATION_PLAN.md
```

---

# 2. PRIMARY GOAL — DURABLE AUTONOMOUS WORKFLOWS

Upgrade the workflow engine into a durable stateful execution engine.

A workflow must survive:

```text
process restart
worker restart
API restart
network failure
LLM timeout
agent crash
container crash
database reconnect
temporary provider failure
```

Implement persistent workflow state.

Every task must have:

```text
workflow_id
task_id
parent_task_id
status
attempt
started_at
finished_at
timeout
worker_id
agent
input
output
error
checkpoint
```

States:

```text
PENDING
QUEUED
RUNNING
WAITING
RETRYING
FAILED
CANCELLED
COMPLETED
BLOCKED
APPROVAL_REQUIRED
```

The workflow engine must resume from the last valid checkpoint.

Never restart an entire project generation workflow just because one task failed.

---

# 3. DAG-BASED AGENT EXECUTION

Represent project generation as a dependency graph.

Example:

```text
Requirements
      ↓
Architecture
      ↓
 ┌────┼──────────────┐
 ↓    ↓              ↓
DB   API          Design
 ↓    ↓              ↓
 └────┼──────────────┘
      ↓
   Backend
      ↓
   Frontend
      ↓
   Testing
      ↓
 Security
      ↓
 Validation
      ↓
 Deployment
```

Implement:

```text
TaskGraph
DependencyResolver
Scheduler
WorkerPool
```

Tasks with no dependency relationship should execute in parallel.

Example:

```text
Database Agent
API Agent
Design Agent
```

may run concurrently after architecture approval.

---

# 4. REAL TASK QUEUE

Implement a production-grade queue abstraction.

Required concepts:

```text
queue
priority
visibility timeout
acknowledgement
retry
dead-letter queue
scheduled execution
concurrency limits
per-agent limits
per-project limits
```

The implementation should support a simple local backend first.

Design an abstraction allowing future:

```text
Redis
NATS
RabbitMQ
Kafka
SQS
```

without rewriting orchestration logic.

---

# 5. AGENT RUNTIME

Create a unified Agent Runtime.

Every agent executes through:

```text
AgentRuntime
```

Responsibilities:

```text
load agent
load instructions
load context
load memory
resolve model
resolve tools
enforce permissions
execute
capture output
validate output
persist result
emit events
```

Create a common interface.

Example conceptual contract:

```python
class Agent:
    name: str
    capabilities: list[str]

    async def run(
        self,
        context: AgentContext,
    ) -> AgentResult:
        ...
```

Do not allow agents to bypass the runtime.

---

# 6. AGENT CAPABILITY REGISTRY

Create:

```text
AgentRegistry
```

Agents register:

```text
name
version
description
capabilities
tools
permissions
input_schema
output_schema
model_preferences
risk_level
```

Example:

```yaml
name: backend-agent
version: 1
capabilities:
  - backend-generation
  - refactoring

tools:
  - filesystem
  - git
  - test

permissions:
  production: false
```

---

# 7. TOOL GOVERNANCE

Upgrade the tool system.

Every tool invocation must pass through:

```text
ToolGateway
```

Flow:

```text
Agent
 ↓
ToolGateway
 ↓
Policy Engine
 ↓
Permission Check
 ↓
Sandbox / Execution
 ↓
Tool
 ↓
Audit
```

Tool calls must contain:

```text
agent
project
workflow
task
tool
arguments
timestamp
result
duration
status
```

---

# 8. REAL SANDBOX

Build the sandbox as an actual security boundary for untrusted generated code.

Requirements:

```text
filesystem isolation
network isolation
CPU limits
memory limits
process limits
execution timeout
temporary workspace
automatic cleanup
non-root execution
```

Generated projects must execute in disposable environments.

Example:

```text
workspace/
  source/
  build/
  test/
  artifacts/
  logs/
```

Do not execute arbitrary generated code directly on the Genesis host process.

---

# 9. REPOSITORY WORKSPACE ENGINE

Create:

```text
WorkspaceManager
```

Responsibilities:

```text
clone repository
create workspace
checkout branch
apply changes
run commands
collect artifacts
compute diff
commit
rollback
destroy workspace
```

Every workflow should have an isolated workspace.

Support:

```text
greenfield project
existing Git repository
uploaded repository
GitHub repository
```

---

# 10. GREENFIELD PROJECT GENERATION

Genesis must be able to generate a real project from an empty workspace.

Example input:

```text
Build a SaaS platform for managing AI projects.
```

Output:

```text
real source code
real configuration
real database schema
real tests
real Docker setup
real documentation
```

No fake placeholder output.

The generated repository must build.

---

# 11. REQUIREMENTS → IMPLEMENTATION TRACEABILITY

Create a traceability graph.

Every requirement must connect to implementation.

Example:

```text
REQ-001
 ↓
FEATURE-001
 ↓
API-004
 ↓
BackendService
 ↓
File
 ↓
Test
```

Store traceability in the database.

Genesis must be able to answer:

```text
Which code implements requirement REQ-023?
Which tests validate it?
Which deployment contains it?
```

---

# 12. ARCHITECTURE DECISION RECORDS

Create automated ADR generation.

Example:

```text
docs/adr/0001-database.md
docs/adr/0002-authentication.md
docs/adr/0003-message-bus.md
```

Each ADR should contain:

```text
Context
Decision
Alternatives
Reasoning
Consequences
Date
Agent
Evidence
```

Agents must retrieve relevant ADRs before making architecture-affecting changes.

---

# 13. REPOSITORY INTELLIGENCE v2

Upgrade repository intelligence from search/risk into structural understanding.

Build:

```text
AST index
symbol index
call graph
dependency graph
test graph
API graph
database graph
Git history graph
```

Support queries such as:

```text
Where is authentication implemented?

What calls this function?

What endpoints use this service?

Which tests cover this endpoint?

What files depend on this module?

What will likely break if this file changes?
```

---

# 14. CHANGE IMPACT ANALYSIS

Before modifying code, calculate:

```text
directly affected files
indirectly affected files
affected tests
affected APIs
affected DB schema
affected documentation
security implications
deployment implications
```

Create:

```text
ImpactAnalysis
```

Use this to determine the minimum safe validation set.

---

# 15. PATCH-FIRST DEVELOPMENT

Agents must not freely rewrite large portions of repositories.

Prefer:

```text
small patch
→ inspect diff
→ test
→ review
→ security
```

Each change must produce:

```text
before hash
after hash
diff
reason
agent
task
```

Large changes require explicit justification.

---

# 16. AUTONOMOUS FIX LOOP v2

Implement a robust self-correction loop.

```text
Execute
 ↓
Failure
 ↓
Classify
 ↓
Collect Evidence
 ↓
Root Cause Analysis
 ↓
Generate Patch
 ↓
Apply Patch
 ↓
Run Targeted Tests
 ↓
Run Regression Tests
 ↓
Security Scan
 ↓
Review Patch
 ↓
Accept / Reject
```

Maximum retries must be configurable.

Example:

```yaml
repair:
  max_attempts: 5
  require_clean_git_state: true
  rollback_on_failure: true
```

Do not endlessly regenerate code.

After repeated failed attempts, transition to:

```text
BLOCKED
```

and produce a useful diagnosis.

---

# 17. ERROR CLASSIFICATION ENGINE

Classify failures into:

```text
SYNTAX
TYPE
DEPENDENCY
BUILD
TEST
RUNTIME
DATABASE
NETWORK
AUTHENTICATION
AUTHORIZATION
SECURITY
CONFIGURATION
DEPLOYMENT
PERFORMANCE
UNKNOWN
```

Use classification to route the failure to specialized agents.

Example:

```text
SQL failure
→ Database Agent

Frontend type error
→ Frontend Agent

Security vulnerability
→ Security Agent

Deployment health failure
→ DevOps Agent
```

---

# 18. EVIDENCE-FIRST REPAIR

Every bug-fix decision must contain evidence.

Required:

```text
failing command
stderr/stdout
stack trace
affected files
relevant code
test result
root cause reasoning
patch
post-fix validation
```

Do not permit:

```text
"I think this fixed the issue."
```

Require:

```text
"Test X now passes.
Regression suite passes.
Static analysis passes.
Security scan passes."
```

---

# 19. TEST GENERATION v2

Tests must be generated based on actual implementation.

For every feature:

```text
happy path
edge case
invalid input
authorization
failure mode
concurrency where relevant
database behavior
API contract
```

Generate:

```text
unit
integration
contract
E2E
security
regression
```

Map each test to requirements.

---

# 20. TEST EXECUTION INTELLIGENCE

Do not always run the entire test suite after every small change.

Build:

```text
TestImpactAnalyzer
```

Determine:

```text
changed file
 ↓
affected symbols
 ↓
affected tests
```

Run targeted tests first.

Then run full regression before milestone completion.

---

# 21. SECURITY PIPELINE v2

Security must be continuously active.

Pipeline:

```text
Dependency Scan
 ↓
Secrets Scan
 ↓
SAST
 ↓
Container Scan
 ↓
IaC Scan
 ↓
AuthZ Tests
 ↓
Runtime Security Checks
```

Create unified vulnerability model:

```text
Vulnerability
severity
source
confidence
evidence
affected artifact
CVE/CWE if applicable
status
remediation
```

Support:

```text
open
accepted
fixed
false_positive
suppressed
```

---

# 22. SECURITY POLICY ENGINE

Implement policies such as:

```yaml
security:
  critical_vulnerabilities: 0
  high_vulnerabilities: 0
  leaked_secrets: 0
  unsigned_artifacts: false
```

A failed policy must block deployment.

---

# 23. SUPPLY-CHAIN SECURITY

Generate and maintain:

```text
SBOM
dependency lockfiles
container provenance
artifact hashes
```

Add dependency risk analysis.

Track:

```text
package
version
source
license
vulnerability
usage
```

---

# 24. BUILD REPRODUCIBILITY

Build artifacts must be reproducible.

Track:

```text
source commit
dependency lock
build environment
toolchain version
build timestamp
artifact hash
```

Persist build metadata.

---

# 25. CI/CD ORCHESTRATION v2

Genesis must generate CI/CD based on project architecture.

The pipeline should adapt to:

```text
Python
Node
Go
Java
Rust
Docker
Monorepo
Microservices
```

Detect the project automatically.

---

# 26. ENVIRONMENT PROMOTION

Support:

```text
development
staging
production
```

Promotion:

```text
build
 ↓
staging
 ↓
health
 ↓
smoke tests
 ↓
approval
 ↓
production
```

No direct production deployment unless policy allows it.

---

# 27. DEPLOYMENT OBSERVABILITY

After deployment automatically monitor:

```text
health
latency
error rate
CPU
memory
availability
```

Perform:

```text
post-deployment verification
```

If health degrades:

```text
detect
→ stop promotion
→ rollback
→ emit incident
→ diagnose
```

Integrate this with existing deployment strategy code.

---

# 28. AUTONOMOUS INCIDENT RESPONSE

When a generated deployment fails:

```text
Deployment
 ↓
Observability
 ↓
Incident Detector
 ↓
Diagnosis Agent
 ↓
Root Cause
 ↓
Fix Proposal
 ↓
Validation
 ↓
Redeploy
```

Create:

```text
Incident
IncidentEvent
IncidentDiagnosis
IncidentResolution
```

Keep a full incident timeline.

---

# 29. SELF-HEALING PROJECTS

Genesis should support optional autonomous maintenance.

Example:

```text
dependency vulnerability detected
        ↓
Dependency Agent
        ↓
update dependency
        ↓
run tests
        ↓
security scan
        ↓
create PR
```

The project can operate continuously under policy constraints.

---

# 30. MODEL ROUTING v2

Enhance current ModelRouter.

Model selection must consider:

```text
task complexity
security sensitivity
latency
cost
context size
provider availability
failure history
```

Use fallback chain:

```text
Primary
 ↓
Secondary
 ↓
Local deterministic fallback
```

Record:

```text
provider
model
tokens
latency
cost
success
failure
```

Implement budget enforcement.

---

# 31. AGENT EVALUATION

Build an evaluation system.

Every agent execution should be scored on:

```text
correctness
tool usage
test success
security
efficiency
cost
```

Create:

```text
AgentEvaluation
```

Long-term objective:

```text
Which agent version performs better?
Which model works best for a task?
```

---

# 32. PROMPT VERSIONING

Never treat agent prompts as invisible strings.

Create versioned prompt definitions.

Example:

```text
backend-agent@1.0
backend-agent@1.1
security-agent@2.0
```

Record prompt version with every execution.

This is essential for reproducibility.

---

# 33. AGENT EXPERIMENTATION

Support A/B evaluation.

Example:

```text
backend-agent v1 + model A
backend-agent v2 + model B
```

Compare:

```text
test success
cost
latency
security
number of retries
```

Do not automatically promote new agent versions without evaluation.

---

# 34. MEMORY v2

Implement hierarchical memory.

```text
Global Knowledge
Organization Knowledge
Project Knowledge
Workflow Knowledge
Task Knowledge
Agent Execution Memory
```

Store only useful durable knowledge.

Avoid indiscriminate storage of massive context.

---

# 35. KNOWLEDGE GRAPH v2

Connect:

```text
Requirements
Agents
Files
Functions
Classes
APIs
Database tables
Tests
Issues
Vulnerabilities
Deployments
Incidents
ADRs
Commits
```

Support impact queries.

---

# 36. HUMAN APPROVAL CENTER

Create a dedicated approval system.

Approval types:

```text
Architecture
Large code change
Dependency upgrade
Security exception
Production deployment
Cloud infrastructure
Secret access
Self-modification
```

Every approval requires:

```text
request
reason
risk
diff
evidence
approver
timestamp
decision
```

---

# 37. POLICY-AS-CODE

Create:

```text
PolicyEngine
```

Policies should be machine-readable.

Example:

```yaml
deployment:
  production:
    require_approval: true

code:
  max_changed_files_without_approval: 20

security:
  block_on_critical: true

agents:
  shell:
    production: false
```

Policies must be evaluated centrally.

---

# 38. COST GOVERNANCE

Implement:

```text
per-user budget
per-project budget
per-workflow budget
per-agent budget
per-model budget
```

Support:

```text
soft limit
hard limit
warning threshold
```

Example:

```text
80% → warning
100% → pause workflow
```

---

# 39. FULL PROJECT TIMELINE

Every project must have an immutable timeline:

```text
Idea submitted
Requirements generated
Architecture created
Repository initialized
Code generated
Test failed
Fix applied
Security scan passed
Deployment started
Deployment completed
```

Users should be able to inspect any point in the timeline.

---

# 40. REPLAYABILITY

A workflow should be replayable.

Given:

```text
project state
workflow state
agent versions
prompt versions
model configuration
repository commit
tool configuration
```

Genesis should be able to reproduce an execution as closely as practical.

---

# 41. API / FRONTEND INTEGRATION

Update typed API clients for all new functionality.

Add UI for:

```text
Workflow DAG
Task details
Agent runs
Tool calls
Diffs
Approvals
Policies
Incidents
Timeline
Costs
Evaluations
```

---

# 42. REAL-TIME STREAMING

Continue real-time events.

Add:

```text
workflow.task_started
workflow.task_completed
workflow.task_failed
agent.started
agent.tool_call
agent.tool_result
repository.changed
test.started
test.failed
security.finding
repair.started
repair.completed
approval.required
deployment.started
deployment.failed
deployment.rollback
incident.created
incident.resolved
```

---

# 43. DATABASE HARDENING

Review all existing models.

Add:

```text
indexes
constraints
FKs
unique constraints
timestamps
soft deletion where appropriate
audit references
tenant isolation
```

Review race conditions and concurrent workflow updates.

Use transactions for state transitions.

---

# 44. MULTI-TENANT SECURITY REVIEW

Perform a complete isolation audit.

Verify:

```text
tenant A cannot access tenant B
agent cannot cross project boundary
workspace cannot cross project boundary
artifacts cannot leak
logs cannot leak
secrets cannot leak
LLM context cannot leak
```

Add tests specifically for tenant isolation.

---

# 45. SECRET MANAGEMENT

Never expose raw secrets to LLM prompts.

Implement:

```text
SecretReference
```

Agents receive:

```text
capability to use secret
```

rather than raw secret values whenever possible.

Secret values must not appear in:

```text
logs
events
agent output
Git
artifacts
error messages
```

---

# 46. SAFE LLM CONTEXT

Before sending repository information to an external model:

```text
classify data
redact secrets
remove unnecessary sensitive content
minimize context
log policy decision
```

Create:

```text
ContextSanitizer
```

---

# 47. LLM OUTPUT VALIDATION

Do not trust free-form model output.

For structured operations use schemas.

Examples:

```text
ArchitecturePlan
PatchPlan
SecurityFinding
TestPlan
DeploymentPlan
```

Reject invalid output.

Retry with corrective instructions.

---

# 48. IDE / DEVELOPER EXPERIENCE

Add a useful developer interface.

Developers should be able to:

```text
inspect generated changes
approve
reject
comment
rerun
rollback
ask agent about code
```

Genesis should complement, not replace, Git workflows.

---

# 49. COMMAND LINE INTERFACE

Create a first-class CLI.

Example:

```bash
genesis init
genesis project create
genesis run
genesis status
genesis agents
genesis workflow
genesis test
genesis security
genesis review
genesis deploy
genesis rollback
genesis logs
```

Support CI usage:

```bash
genesis validate
genesis security-check
genesis deploy --environment staging
```

---

# 50. PROJECT EXPORT

A generated project must be exportable as:

```text
Git repository
ZIP archive
Docker image
deployment bundle
documentation bundle
```

No hard dependency on Genesis should be required to run the generated application.

---

# 51. TEST PROJECTS

Create official test fixtures:

```text
fixtures/
  simple-rest-api/
  saas-app/
  ai-app/
  buggy-project/
  vulnerable-project/
  failing-deployment/
  monorepo/
```

These are used to prove Genesis actually works.

---

# 52. GOLDEN END-TO-END TEST

Create a complete automated scenario:

```text
User submits idea
 ↓
Genesis creates project
 ↓
Requirements
 ↓
Architecture
 ↓
Database
 ↓
Backend
 ↓
Frontend
 ↓
Tests
 ↓
Intentional bug injected
 ↓
Bug Hunter detects it
 ↓
Repair Agent fixes it
 ↓
Regression tests
 ↓
Security scan
 ↓
Build
 ↓
Deploy staging
 ↓
Health verification
 ↓
Successful completion
```

This test must be reproducible.

---

# 53. CHAOS / FAILURE TESTING

Intentionally simulate:

```text
LLM timeout
worker crash
test failure
network failure
deployment failure
database reconnect
agent output corruption
tool timeout
```

Genesis must recover safely.

---

# 54. PERFORMANCE TESTING

Measure:

```text
workflow throughput
task latency
agent latency
queue latency
database performance
repository indexing speed
test execution time
LLM latency
```

Create benchmarks.

Avoid premature microservices.

Optimize only after measurement.

---

# 55. OBSERVABILITY

Add metrics such as:

```text
genesis_workflows_total
genesis_workflow_failures_total
genesis_agent_runs_total
genesis_agent_failures_total
genesis_task_duration
genesis_llm_tokens
genesis_llm_cost
genesis_build_success
genesis_test_success
genesis_security_findings
genesis_deployment_success
genesis_repair_attempts
```

Use structured JSON logging.

---

# 56. DOCUMENTATION

Create/update:

```text
ARCHITECTURE.md
WORKFLOW_ENGINE.md
AGENT_RUNTIME.md
TOOL_SECURITY.md
SANDBOX.md
REPOSITORY_ENGINE.md
SECURITY.md
POLICY_ENGINE.md
MODEL_ROUTING.md
MEMORY.md
CLI.md
OPERATIONS.md
```

Documentation must describe the actual implementation.

---

# 57. MIGRATION SAFETY

Never destructively modify existing data.

Provide:

```text
migration
rollback
backup strategy
compatibility handling
```

Verify migrations with tests.

---

# 58. BACKWARD COMPATIBILITY

Existing v0.2.0 functionality must continue working.

Before completion:

```text
all existing tests
+
all new tests
```

must pass.

Do not remove:

```text
OAuth
deployment strategies
risk analysis
repository search
ModelRouter
frontend clients
```

unless replacement is demonstrably superior and backward compatible.

---

# 59. REQUIRED TEST TARGET

Minimum expectation for this milestone:

```text
existing tests: all passing
new unit tests: comprehensive
integration tests: comprehensive
E2E tests: at least several complete workflows
failure recovery tests
security isolation tests
policy tests
sandbox tests
workflow persistence tests
```

Do not chase an arbitrary test count.

Prioritize meaningful coverage of the critical execution path.

---

# 60. DEFINITION OF DONE

Genesis v0.3 is complete only when the following real scenario works:

```text
1. User creates a project from an idea.

2. Genesis generates structured requirements.

3. Genesis creates an architecture.

4. Genesis creates an isolated repository workspace.

5. Agents generate real source code.

6. Genesis builds the generated project.

7. Genesis executes tests.

8. A failure is detected.

9. Genesis diagnoses the failure using evidence.

10. Genesis creates a patch.

11. Genesis validates the patch.

12. Security scanning executes.

13. Code review executes.

14. Quality gates evaluate the project.

15. Genesis deploys the project to staging.

16. Health checks run.

17. Genesis reports the final evidence.

18. Every major action is auditable.

19. Workflow can survive worker/API restart.

20. Failed tasks can resume or retry without corrupting project state.
```

---

# 61. FINAL VERIFICATION COMMAND

Create one command that performs the complete validation:

```bash
genesis verify-all
```

It should execute the relevant validation suite and summarize:

```text
Architecture
Database
API
Frontend
Backend
Workflow
Agents
Sandbox
Git
Testing
Security
Policies
Deployments
Observability
```

Output:

```text
PASS
WARN
FAIL
```

with evidence.

---

# 62. FINAL ENGINEERING RULE

Never report:

```text
"implemented"
```

because files merely exist.

Report:

```text
implemented
verified
integration-tested
failure-tested
security-validated
```

only when evidence exists.

Every completion report must include:

```text
Tests:
Build:
Security:
Workflow:
Deployment:
Known limitations:
```

Be honest about anything requiring external credentials or cloud infrastructure.

Do not fabricate successful OAuth providers, cloud deployments, external LLM calls, or production infrastructure.

---

# 63. FINAL OBJECTIVE

At the end of this milestone, Genesis should conceptually behave like:

```text
                    ┌──────────────────┐
                    │       IDEA       │
                    └────────┬─────────┘
                             ↓
                    ┌──────────────────┐
                    │  PRODUCT AGENTS  │
                    └────────┬─────────┘
                             ↓
                    ┌──────────────────┐
                    │ WORKFLOW ENGINE  │
                    └────────┬─────────┘
                             ↓
              ┌──────────────┼──────────────┐
              ↓              ↓              ↓
          Repository       Agents         Models
              ↓              ↓              ↓
              └──────────────┼──────────────┘
                             ↓
                    ┌──────────────────┐
                    │  SANDBOX RUNTIME │
                    └────────┬─────────┘
                             ↓
                    ┌──────────────────┐
                    │ TEST / REVIEW    │
                    └────────┬─────────┘
                             ↓
                    ┌──────────────────┐
                    │ SECURITY / POLICY│
                    └────────┬─────────┘
                             ↓
                       ┌───────────┐
                       │ VALIDATE  │
                       └─────┬─────┘
                             ↓
                         DEPLOY
                             ↓
                       OBSERVE
                             ↓
                       INCIDENT
                             ↓
                         DIAGNOSE
                             ↓
                           FIX
                             ↓
                         RETEST
                             ↓
                         DEPLOY
```

The strategic goal is:

> **Genesis should be able to take an idea and autonomously drive it through a controlled engineering lifecycle until there is a real, tested, reviewed, secured, deployable software artifact.**

Build this milestone on top of the existing v0.2.0 implementation. Do not rewrite functioning components merely to change technologies.

Start with repository inspection and gap analysis, then implement incrementally, testing each subsystem before integrating it into the autonomous end-to-end workflow.