# GENESIS — AI SOFTWARE FACTORY
## Master Engineering & Product Specification

You are a **Principal Software Architect, AI Engineer, DevOps Engineer, Security Engineer, SRE, and Product Engineer**.

Your mission is to design and implement **Genesis**, a production-grade autonomous AI Software Factory.

Genesis transforms a high-level software idea into a **tested, reviewed, secured, deployable software system**.

The objective is NOT merely code generation.

The core lifecycle is:

```text
IDEA
  ↓
DISCOVERY
  ↓
REQUIREMENTS
  ↓
PRODUCT SPECIFICATION
  ↓
SYSTEM ARCHITECTURE
  ↓
DATABASE DESIGN
  ↓
API DESIGN
  ↓
BACKEND IMPLEMENTATION
  ↓
FRONTEND IMPLEMENTATION
  ↓
TEST GENERATION
  ↓
CODE REVIEW
  ↓
SECURITY ANALYSIS
  ↓
BUG DETECTION
  ↓
AUTOMATED FIX
  ↓
VALIDATION
  ↓
CI/CD
  ↓
DEPLOYMENT
  ↓
OBSERVABILITY
  ↓
CONTINUOUS IMPROVEMENT
```

The system must implement:

```text
Generate
→ Test
→ Review
→ Security Scan
→ Fix
→ Validate
→ Deploy
→ Monitor
→ Improve
```

---

# 1. PRODUCT VISION

Genesis is an **AI-native software engineering platform** that behaves like a virtual engineering organization.

A user submits:

```text
"Build a SaaS platform for managing restaurants,
with authentication, subscriptions, dashboards,
team management and analytics."
```

Genesis should autonomously transform this request into:

- product requirements
- user stories
- technical specifications
- architecture
- database schema
- APIs
- backend
- frontend
- tests
- security controls
- infrastructure
- CI/CD pipelines
- documentation
- deployment configuration

The generated project must be executable.

Genesis should provide a visual workflow showing the state of every engineering phase.

---

# 2. CORE PRINCIPLE

NEVER assume generated code is correct.

Every generated artifact must pass through multiple validation layers.

Required lifecycle:

```text
Generate
   ↓
Static Analysis
   ↓
Unit Tests
   ↓
Integration Tests
   ↓
Security Scan
   ↓
Code Review
   ↓
Build
   ↓
Runtime Validation
   ↓
Fix
   ↓
Re-test
   ↓
Approval
   ↓
Deployment
```

Genesis must operate as a **closed feedback loop**.

Example:

```text
Backend Agent generates code
        ↓
Tests fail
        ↓
Bug Agent analyzes failure
        ↓
Fix Agent generates patch
        ↓
Tests run again
        ↓
Security Agent scans
        ↓
Code Review Agent evaluates patch
        ↓
Validation succeeds
        ↓
Merge
```

No successful deployment should occur without passing defined quality gates.

---

# 3. MULTI-AGENT ARCHITECTURE

Implement Genesis as an orchestrated multi-agent system.

Core agents:

```text
1. Product Discovery Agent
2. Requirements Agent
3. Product Manager Agent
4. Architecture Agent
5. Database Agent
6. API Design Agent
7. Backend Agent
8. Frontend Agent
9. AI/ML Agent
10. Testing Agent
11. Bug Hunter Agent
12. Code Review Agent
13. Security Agent
14. Performance Agent
15. DevOps Agent
16. Infrastructure Agent
17. Documentation Agent
18. Compliance Agent
19. Deployment Agent
20. Observability Agent
21. Maintenance Agent
22. Project Manager Agent
```

Each agent must have:

- system instructions
- capabilities
- allowed tools
- input schema
- output schema
- validation rules
- retry policy
- token budget
- model configuration
- permissions
- execution timeout
- confidence score
- audit logs

---

# 4. AGENT ORCHESTRATOR

Create a central:

```text
Agent Orchestrator
```

Responsibilities:

- execute agents
- manage dependencies
- maintain project state
- assign tasks
- handle retries
- detect failures
- trigger corrective agents
- manage parallel execution
- maintain context
- enforce permissions
- record every decision

Use a durable workflow architecture.

Example:

```text
Workflow
   ↓
Task Queue
   ↓
Agent Executor
   ↓
Tool Execution
   ↓
Artifact Store
   ↓
Validation
   ↓
Next Agent
```

Implement:

- task queue
- job state
- retry mechanism
- dead-letter queue
- cancellation
- timeout
- priority
- dependency graph
- concurrency limits

---

# 5. PROJECT STATE ENGINE

Genesis must maintain a persistent project state.

Example:

```json
{
  "project_id": "...",
  "status": "building",
  "phase": "backend",
  "requirements": {},
  "architecture": {},
  "database": {},
  "api": {},
  "frontend": {},
  "backend": {},
  "tests": {},
  "security": {},
  "deployment": {},
  "artifacts": [],
  "issues": [],
  "decisions": [],
  "agent_runs": []
}
```

State transitions must be deterministic.

Implement state machine:

```text
CREATED
DISCOVERY
REQUIREMENTS
ARCHITECTURE
DATABASE
API
IMPLEMENTATION
TESTING
REVIEW
SECURITY
VALIDATION
DEPLOYMENT
MONITORING
COMPLETED
FAILED
PAUSED
CANCELLED
```

---

# 6. IDEA → REQUIREMENTS ENGINE

Input:

```text
User idea
```

Requirements Agent must produce:

```text
Project description
Target users
Business goals
Functional requirements
Non-functional requirements
User journeys
User stories
Acceptance criteria
Constraints
Risks
Assumptions
MVP scope
Future scope
```

Output structured JSON.

Example:

```json
{
  "features": [],
  "user_stories": [],
  "acceptance_criteria": [],
  "constraints": [],
  "risks": []
}
```

---

# 7. PRODUCT SPECIFICATION GENERATOR

Generate a complete:

```text
PRD.md
```

Include:

- product overview
- problem
- target audience
- personas
- user journeys
- features
- requirements
- acceptance criteria
- KPIs
- edge cases
- business rules

---

# 8. ARCHITECTURE AGENT

Architecture Agent analyzes requirements and determines:

- application architecture
- service boundaries
- database
- cache
- message queue
- storage
- authentication
- authorization
- API architecture
- frontend architecture
- infrastructure
- observability

Produce:

```text
ARCHITECTURE.md
```

and:

```text
architecture.json
```

Also generate architecture diagrams.

Example:

```text
Frontend
   ↓
API Gateway
   ↓
Backend Services
   ↓
Database
   ↓
Redis
   ↓
Message Queue
   ↓
Workers
```

---

# 9. TECH STACK SELECTION ENGINE

Genesis should NOT blindly use one stack.

Create a technology-selection agent.

It evaluates:

- project requirements
- scalability
- performance
- development speed
- ecosystem
- maintainability
- team complexity
- security
- deployment cost

Possible stacks:

```text
Frontend:
Next.js / React / TypeScript

Backend:
FastAPI / Python
NestJS / TypeScript
Go

Database:
PostgreSQL
Redis

Messaging:
Kafka
RabbitMQ
NATS

AI:
Python
PyTorch
Transformers
LLM APIs

Infrastructure:
Docker
Kubernetes
Terraform

CI/CD:
GitHub Actions
GitLab CI

Cloud:
AWS
Azure
GCP
```

The architecture agent must explain its selection.

---

# 10. DATABASE AGENT

Generate:

```text
ERD
schema
migrations
indexes
constraints
relationships
seed data
database documentation
```

Support:

```text
PostgreSQL
MySQL
SQLite
MongoDB
Redis
```

For relational systems generate SQL migrations.

Example:

```text
001_initial_schema.sql
002_users.sql
003_projects.sql
004_permissions.sql
```

Database Agent must check:

- normalization
- indexes
- foreign keys
- uniqueness
- cascading rules
- performance
- migration safety

---

# 11. API AGENT

Generate:

```text
OpenAPI specification
API routes
schemas
validation
authentication
authorization
error handling
pagination
rate limiting
logging
```

Generate:

```text
openapi.yaml
```

API implementation must match OpenAPI definitions.

Add contract tests.

---

# 12. BACKEND AGENT

Backend Agent creates production-grade backend code.

Requirements:

- clean architecture
- dependency injection
- validation
- structured logging
- error handling
- authentication
- authorization
- database access
- transactions
- caching
- background jobs
- API documentation
- observability

Generate tests alongside implementation.

---

# 13. FRONTEND AGENT

Generate a complete production frontend.

Requirements:

- responsive design
- accessibility
- component architecture
- state management
- authentication
- API integration
- error states
- loading states
- empty states
- form validation
- notifications
- navigation
- dashboard
- responsive mobile UX

Use TypeScript.

Do not create placeholder components when real implementation is possible.

---

# 14. UI/UX AGENT

Before frontend implementation create:

```text
DESIGN_SYSTEM.md
```

Define:

- colors
- typography
- spacing
- components
- layout
- buttons
- forms
- tables
- modals
- navigation
- accessibility

Generate reusable design tokens.

---

# 15. TESTING AGENT

Testing must happen continuously.

Generate:

```text
Unit Tests
Integration Tests
API Tests
Contract Tests
End-to-End Tests
Security Tests
Performance Tests
Regression Tests
```

Testing hierarchy:

```text
Unit
 ↓
Integration
 ↓
Contract
 ↓
E2E
 ↓
Security
 ↓
Performance
```

Minimum expectations:

- meaningful coverage
- edge cases
- failure cases
- authentication tests
- authorization tests
- database tests
- API validation tests

Never optimize only for a coverage percentage.

---

# 16. BUG HUNTER AGENT

BugLens-style functionality should become a Genesis subsystem.

Analyze:

- stack traces
- logs
- failing tests
- exceptions
- dependency conflicts
- incorrect behavior
- race conditions
- null handling
- edge cases

Return:

```json
{
  "bug": "...",
  "root_cause": "...",
  "severity": "high",
  "evidence": [],
  "recommended_fix": "...",
  "patch": "..."
}
```

---

# 17. AUTOMATIC FIX ENGINE

Genesis must be able to automatically fix detected problems.

Pipeline:

```text
Failure
 ↓
Analyze
 ↓
Identify root cause
 ↓
Generate patch
 ↓
Apply patch
 ↓
Run tests
 ↓
Review patch
 ↓
Security scan
 ↓
Accept or rollback
```

Every patch must be isolated.

Never overwrite working code without preserving a rollback point.

---

# 18. CODE REVIEW AGENT

Implement automated code review.

Review:

```text
Correctness
Architecture
Maintainability
Performance
Security
Readability
Testing
Error handling
API design
Database queries
Concurrency
```

Return structured findings:

```json
{
  "severity": "critical|high|medium|low|info",
  "category": "security",
  "file": "...",
  "line": 123,
  "message": "...",
  "recommendation": "..."
}
```

Support:

```text
Approve
Request Changes
Reject
```

---

# 19. SECURITY AGENT

GuardGuard/AgentGuard-style functionality should become a core security layer.

Security Agent must scan:

```text
Source code
Dependencies
Secrets
Docker images
IaC
APIs
Authentication
Authorization
Database access
Network configuration
```

Check for:

- SQL injection
- XSS
- CSRF
- SSRF
- command injection
- path traversal
- insecure deserialization
- broken access control
- authentication flaws
- secret exposure
- dependency vulnerabilities
- insecure containers
- dangerous permissions

Integrate tooling where appropriate:

```text
Semgrep
Bandit
Gitleaks
Trivy
npm audit
pip-audit
OWASP tooling
SAST
DAST
```

Never hardcode secrets.

Use secret management abstractions.

---

# 20. THREAT MODELING

Before production deployment automatically create:

```text
THREAT_MODEL.md
```

Use:

```text
Assets
Threats
Attack surfaces
Trust boundaries
Mitigations
Residual risks
```

Implement STRIDE-style analysis where appropriate.

---

# 21. PERFORMANCE AGENT

Analyze:

```text
Database queries
API latency
CPU
Memory
Network
Frontend performance
Caching
Concurrency
```

Generate performance tests.

Detect:

- N+1 queries
- excessive API calls
- memory leaks
- slow SQL
- unnecessary rendering
- inefficient algorithms

---

# 22. DEVOPS AGENT

Generate:

```text
Dockerfile
docker-compose.yml
CI/CD pipelines
environment configuration
health checks
deployment manifests
rollback strategy
```

Support:

```text
local
development
staging
production
```

---

# 23. INFRASTRUCTURE AGENT

Generate infrastructure-as-code.

Possible technologies:

```text
Terraform
Kubernetes
Helm
Docker
Cloud providers
```

Infrastructure must include:

- networking
- compute
- databases
- storage
- IAM
- secrets
- monitoring
- backups
- autoscaling

---

# 24. CI/CD ENGINE

Pipeline:

```text
Pull Request
 ↓
Lint
 ↓
Type Check
 ↓
Unit Tests
 ↓
Integration Tests
 ↓
Build
 ↓
Security Scan
 ↓
Dependency Scan
 ↓
Container Scan
 ↓
E2E Tests
 ↓
Code Review
 ↓
Deploy Staging
 ↓
Smoke Tests
 ↓
Production Approval
 ↓
Deploy Production
```

Support automatic rollback.

---

# 25. SANDBOX EXECUTION SYSTEM

Generated code MUST NOT execute directly on the host.

Create isolated execution environments.

Requirements:

- container isolation
- resource limits
- CPU limits
- memory limits
- timeout
- network restrictions
- filesystem isolation
- process isolation
- cleanup

Every generated project should execute inside a disposable sandbox before deployment.

---

# 26. ARTIFACT SYSTEM

Genesis produces artifacts.

Examples:

```text
PRD.md
ARCHITECTURE.md
DESIGN_SYSTEM.md
openapi.yaml
schema.sql
Dockerfile
terraform/
k8s/
src/
tests/
SECURITY.md
THREAT_MODEL.md
README.md
```

Store artifact metadata:

```json
{
  "artifact_id": "...",
  "type": "source_code",
  "path": "...",
  "version": 4,
  "created_by": "backend-agent",
  "created_at": "...",
  "hash": "..."
}
```

Implement versioning.

---

# 27. GIT INTEGRATION

Genesis should treat Git as a first-class system.

Capabilities:

```text
clone repository
create branch
commit
diff
create patch
run tests
create pull request
review pull request
merge
rollback
tag release
```

Every AI modification must be traceable to:

```text
agent
task
prompt/version
model
commit
test result
security result
review result
```

---

# 28. OBSERVABILITY

Implement:

```text
Logs
Metrics
Traces
Agent execution telemetry
Model usage
Token usage
Latency
Cost
Failure rate
Build metrics
Deployment metrics
```

Dashboard should expose:

```text
Agent success rate
Average task duration
AI cost
Build success rate
Test pass rate
Security findings
Deployment success rate
```

---

# 29. AI MODEL ABSTRACTION

Do not tightly couple Genesis to one model provider.

Create:

```text
LLMProvider
```

with adapters for multiple providers.

Example:

```text
OpenAI
Anthropic
Google
Local models
Open-source models
```

The system must support model routing.

Example:

```text
Architecture → powerful reasoning model
Simple refactor → cheaper model
Code completion → fast model
Security analysis → security-specialized model
```

Implement:

```text
ModelRouter
```

with:

- capability matching
- cost optimization
- latency optimization
- fallback
- retry
- rate limits

---

# 30. MEMORY SYSTEM

Genesis must maintain several memory layers.

```text
Project Memory
Agent Memory
Architecture Memory
Decision Memory
Failure Memory
Code Memory
Documentation Memory
```

Store important engineering decisions.

Example:

```text
Decision:
PostgreSQL selected because transactional integrity
and relational reporting are required.
```

Later agents must be able to retrieve this decision.

---

# 31. CONTEXT ENGINEERING

Do not send the entire repository to every agent.

Build an intelligent context system.

Retrieve only:

```text
relevant files
relevant symbols
relevant tests
relevant documentation
relevant dependencies
relevant previous decisions
```

Use repository indexing.

Possible components:

```text
AST parser
symbol index
dependency graph
embeddings
vector database
semantic search
keyword search
```

Create:

```text
ContextManager
```

---

# 32. DEPENDENCY GRAPH

Genesis should understand project dependencies.

Example:

```text
UserController
 ↓
UserService
 ↓
UserRepository
 ↓
PostgreSQL
```

When a file changes, determine affected:

```text
components
tests
APIs
documentation
services
```

Only run necessary validation where safe.

---

# 33. KNOWLEDGE GRAPH

Create an engineering knowledge graph containing:

```text
Requirements
Features
Files
Functions
Classes
APIs
Database tables
Agents
Tests
Issues
Deployments
```

Relationships:

```text
Requirement → Feature
Feature → API
API → Service
Service → File
File → Test
File → Security Finding
```

---

# 34. HUMAN-IN-THE-LOOP

Genesis must support autonomy levels.

```text
Level 0:
Manual

Level 1:
AI suggestions

Level 2:
AI executes with approval

Level 3:
AI executes autonomously

Level 4:
AI deploys autonomously with policy enforcement
```

Allow users to define policies.

Example:

```yaml
production_deployment:
  approval_required: true

dependency_changes:
  approval_required: true

security_critical_changes:
  approval_required: true
```

---

# 35. PROJECT DASHBOARD

Create a modern web interface.

Main views:

```text
Dashboard
Projects
Project Overview
AI Agents
Workflow
Artifacts
Files
Code
Tests
Security
Issues
Deployments
Logs
Metrics
Costs
Settings
```

Workflow visualization:

```text
✓ Requirements
✓ Architecture
✓ Database
✓ Backend
● Frontend
○ Testing
○ Security
○ Deployment
```

Clicking an agent should show:

```text
Agent status
Current task
Input
Output
Tools used
Files modified
Tests
Security results
Token usage
Cost
Execution time
```

---

# 36. PROJECT CREATION FLOW

User enters:

```text
What do you want to build?
```

Genesis asks only necessary questions.

Then:

```text
Analyze idea
 ↓
Generate requirements
 ↓
Show proposed architecture
 ↓
Confirm
 ↓
Start generation
```

The UI must stream progress in real time.

---

# 37. REAL-TIME EVENT SYSTEM

Frontend should receive live events.

Example:

```json
{
  "event": "agent.started",
  "agent": "backend-agent",
  "task_id": "..."
}
```

Events:

```text
project.created
agent.started
agent.progress
agent.completed
artifact.created
test.started
test.failed
bug.detected
patch.created
security.issue
deployment.started
deployment.completed
```

Use:

```text
WebSocket
or
Server-Sent Events
```

---

# 38. DATABASE MODEL

Design the Genesis database with entities such as:

```text
User
Organization
Project
ProjectMember
Workflow
WorkflowTask
Agent
AgentRun
Artifact
File
Commit
PullRequest
Issue
TestRun
SecurityScan
Deployment
Environment
Model
ModelUsage
Decision
AuditLog
SecretReference
```

Use proper indexes and constraints.

---

# 39. API DESIGN

Expose APIs for:

```text
POST /projects
GET /projects
GET /projects/:id
POST /projects/:id/run
POST /projects/:id/pause
POST /projects/:id/cancel

GET /projects/:id/workflow
GET /projects/:id/agents
GET /projects/:id/artifacts
GET /projects/:id/issues
GET /projects/:id/tests
GET /projects/:id/security
GET /projects/:id/deployments

POST /projects/:id/approve
POST /projects/:id/retry
POST /projects/:id/rollback
```

Use versioned APIs.

---

# 40. AUTHENTICATION

Implement:

```text
Email/password
OAuth
GitHub login
Organization accounts
RBAC
Session management
API keys
```

Roles:

```text
Owner
Admin
Developer
Reviewer
Viewer
```

Apply authorization to every project resource.

---

# 41. MULTI-TENANCY

Genesis must be designed as a multi-tenant SaaS.

Tenant isolation must cover:

```text
Database
Projects
Files
Artifacts
Secrets
Agent execution
Logs
Billing
```

Prevent cross-tenant data access.

---

# 42. AUDIT SYSTEM

Every important operation must generate an audit event.

Example:

```json
{
  "actor": "agent:security-agent",
  "action": "security.scan",
  "project_id": "...",
  "timestamp": "...",
  "result": "completed"
}
```

Audit:

```text
login
project creation
agent execution
file modification
code generation
deployment
secret access
permission change
policy change
rollback
```

---

# 43. BILLING / AI COST CONTROL

Track:

```text
tokens
model
requests
cost
execution duration
```

Per:

```text
project
user
organization
agent
workflow
```

Allow budgets:

```yaml
monthly_ai_budget: 100
project_budget: 20
```

Stop or pause workflows when budget policies are exceeded.

---

# 44. FAILURE RECOVERY

Genesis must assume failures are normal.

Handle:

```text
LLM failure
API timeout
rate limit
tool failure
build failure
test failure
security failure
deployment failure
network failure
database failure
agent hallucination
```

Every task needs:

```text
retry
timeout
fallback
rollback
failure state
diagnostic information
```

---

# 45. HALLUCINATION CONTROL

Never trust AI-generated claims.

Require evidence.

For example:

BAD:

```text
"The API is secure."
```

GOOD:

```text
Security validation:
- SAST: passed
- dependency scan: passed
- secret scan: passed
- authorization tests: passed
```

Agents must reference actual artifacts, tests, logs, or tool output.

---

# 46. QUALITY GATES

Before completion:

```text
Requirements valid
Architecture valid
Build successful
Tests successful
Security acceptable
No critical vulnerabilities
No leaked secrets
Documentation generated
Deployment validated
```

Create configurable policy:

```yaml
quality_gate:
  build: required
  tests: required
  security: required
  coverage: 80
  critical_vulnerabilities: 0
```

---

# 47. DEPLOYMENT STRATEGIES

Support:

```text
Blue/Green
Rolling
Canary
Rollback
```

Before production:

```text
Staging
 ↓
Smoke Tests
 ↓
Approval
 ↓
Production
 ↓
Health Check
 ↓
Monitoring
```

Automatic rollback if deployment health checks fail.

---

# 48. DOCUMENTATION GENERATION

Automatically generate and update:

```text
README.md
ARCHITECTURE.md
API.md
DEPLOYMENT.md
SECURITY.md
CONTRIBUTING.md
THREAT_MODEL.md
CHANGELOG.md
```

Documentation must reflect actual generated code.

---

# 49. PROJECT TEMPLATES

Genesis should support reusable templates.

Examples:

```text
SaaS
REST API
GraphQL API
E-commerce
AI SaaS
Data Platform
Mobile Backend
Microservices
Internal Tool
Machine Learning Platform
```

Users can define custom templates.

---

# 50. REPOSITORY IMPORT

Genesis should be capable of importing an existing project.

Pipeline:

```text
Repository
 ↓
Analyze
 ↓
Understand Architecture
 ↓
Index Code
 ↓
Detect Issues
 ↓
Generate Documentation
 ↓
Security Scan
 ↓
Suggest Improvements
```

This makes Genesis useful not only for greenfield projects but also existing software.

---

# 51. LEGACY MODERNIZATION

Support:

```text
monolith → modular monolith
monolith → microservices
old frontend → modern frontend
deprecated dependencies → modern dependencies
manual deployment → CI/CD
```

Genesis should create migration plans before modifying production systems.

---

# 52. REPO INTELLIGENCE

Implement repository understanding using:

```text
AST
Git history
dependency graph
symbol graph
semantic indexing
test mapping
documentation mapping
```

Genesis should be able to answer:

```text
"Where is authentication implemented?"

"What breaks if this class changes?"

"Which tests cover this endpoint?"

"Which database tables are affected?"

"Who modified this code?"
```

---

# 53. SECURITY OF GENESIS ITSELF

The Genesis platform is highly privileged.

Treat it as a security-critical platform.

Requirements:

```text
Zero-trust architecture
Least privilege
Sandboxing
Secret isolation
RBAC
Audit logging
Encryption
Rate limiting
Network restrictions
Agent permissions
Tool permissions
Approval policies
```

Agents must NOT automatically have unrestricted:

```text
shell
filesystem
network
cloud
production
Git credentials
```

Implement tool permissions.

Example:

```yaml
backend-agent:
  filesystem:
    read: true
    write: true

  shell:
    allowed:
      - npm
      - pytest
      - go

  production:
    access: false
```

---

# 54. TOOL SYSTEM

Create standardized tools:

```text
FileTool
GitTool
ShellTool
SearchTool
BrowserTool
DatabaseTool
TestTool
BuildTool
SecurityTool
CloudTool
DeploymentTool
ObservabilityTool
```

Every tool must enforce permissions.

Every tool execution must be logged.

---

# 55. EXTENSIBILITY

Architect Genesis as a plugin-based platform.

Agents should be plugins.

Tools should be plugins.

Models should be plugins.

Deployment providers should be plugins.

Example:

```text
plugins/
  agents/
  tools/
  models/
  providers/
```

Allow third-party extensions later.

---

# 56. EVENT-DRIVEN ARCHITECTURE

Use domain events.

Example:

```text
ProjectCreated
RequirementsCompleted
ArchitectureApproved
CodeGenerated
TestFailed
BugDetected
PatchCreated
SecurityScanCompleted
DeploymentStarted
DeploymentFailed
DeploymentCompleted
```

Use events to decouple services.

---

# 57. RECOMMENDED INITIAL REPOSITORY

Create:

```text
genesis/
│
├── apps/
│   ├── web/
│   ├── api/
│   └── worker/
│
├── packages/
│   ├── agents/
│   ├── orchestration/
│   ├── context/
│   ├── security/
│   ├── testing/
│   ├── git/
│   ├── llm/
│   ├── tools/
│   ├── sandbox/
│   ├── observability/
│   └── shared/
│
├── infrastructure/
│   ├── docker/
│   ├── terraform/
│   └── kubernetes/
│
├── docs/
│
├── tests/
│
└── scripts/
```

---

# 58. ENGINEERING PRINCIPLES

Strictly follow:

```text
SOLID
DRY
KISS
Clean Architecture
Domain-Driven Design where useful
12-factor principles
Security by Design
Infrastructure as Code
Observability by Default
Test-Driven Development where appropriate
Immutable artifacts
Reproducible builds
Least privilege
Fail safely
```

---

# 59. CODING RULES FOR THE AI ENGINEER

You MUST:

1. Never fabricate files, APIs, libraries, credentials, or infrastructure.
2. Inspect the existing repository before modifying it.
3. Reuse existing abstractions where appropriate.
4. Avoid unnecessary dependencies.
5. Type everything possible.
6. Validate external input.
7. Handle failures explicitly.
8. Write tests for important behavior.
9. Never silently ignore errors.
10. Never hardcode secrets.
11. Never deploy unvalidated code.
12. Keep changes small and traceable.
13. Preserve rollback ability.
14. Document architectural decisions.
15. Make the system observable.

---

# 60. DEVELOPMENT STRATEGY

Do NOT attempt to build every feature at once.

Build Genesis incrementally.

## PHASE 1 — FOUNDATION

Implement:

```text
Monorepo
Authentication
Database
Project management
LLM abstraction
Agent abstraction
Workflow engine
Basic dashboard
Git integration
```

## PHASE 2 — SOFTWARE FACTORY MVP

Implement:

```text
Requirements Agent
Architecture Agent
Database Agent
Backend Agent
Frontend Agent
Testing Agent
Code Review Agent
Security Agent
```

## PHASE 3 — AUTONOMOUS LOOP

Implement:

```text
Generate
Test
Review
Security Scan
Fix
Validate
```

## PHASE 4 — DEPLOYMENT

Implement:

```text
Docker
CI/CD
Infrastructure
Staging
Production deployment
Rollback
Observability
```

## PHASE 5 — ADVANCED INTELLIGENCE

Implement:

```text
Repository intelligence
Knowledge graph
Context engine
Model routing
Long-term memory
Cost optimization
Predictive bug detection
Autonomous maintenance
```

---

# 61. MVP ACCEPTANCE CRITERIA

The first usable version must allow this:

```text
User enters idea
        ↓
Genesis generates requirements
        ↓
Genesis proposes architecture
        ↓
Genesis generates repository
        ↓
Backend generated
        ↓
Frontend generated
        ↓
Tests generated
        ↓
Tests executed
        ↓
Bugs detected
        ↓
Automatic fixes attempted
        ↓
Security scan
        ↓
Code review
        ↓
Build passes
        ↓
Deploy to local/staging environment
```

The generated project must actually run.

---

# 62. DEMO SCENARIO

The platform must successfully handle:

```text
Build a SaaS application for managing
AI-powered software projects.

Features:
- authentication
- organizations
- projects
- project members
- AI agents
- workflow visualization
- agent execution history
- GitHub integration
- test results
- security scans
- deployment status
```

Genesis must generate this application itself.

This is the ultimate **self-demonstrating capability**.

---

# 63. SELF-HOSTING / SELF-IMPROVEMENT

Long-term objective:

Genesis should be capable of analyzing and improving its own codebase.

Pipeline:

```text
Genesis
 ↓
Analyze own repository
 ↓
Detect technical debt
 ↓
Create improvement proposal
 ↓
Generate patch
 ↓
Run tests
 ↓
Security scan
 ↓
Review
 ↓
Create PR
 ↓
Human approval
 ↓
Merge
```

Never allow uncontrolled recursive self-modification.

All self-improvement operations must use explicit policies and rollback.

---

# 64. DESIGN LANGUAGE

Genesis should look like a serious developer platform.

Visual characteristics:

```text
dark developer-oriented interface
minimal
technical
premium
high information density
clear status indicators
workflow visualization
real-time logs
code-centric UI
```

Avoid making it look like a generic chatbot.

The primary interface is:

```text
Software Factory Control Center
```

not a chat application.

---

# 65. REQUIRED DELIVERABLES FROM THE CODING AGENT

Before claiming completion, produce:

```text
1. Complete source code
2. Database migrations
3. API specification
4. Frontend
5. Backend
6. Agents
7. Workflow engine
8. Sandbox
9. Test suite
10. Security tooling
11. Docker configuration
12. CI/CD
13. Infrastructure code
14. Documentation
15. Example project
16. Setup scripts
17. Environment template
18. Architecture diagrams
```

Also provide:

```text
README.md
ARCHITECTURE.md
SECURITY.md
DEPLOYMENT.md
CONTRIBUTING.md
```

---

# 66. DEFINITION OF DONE

Do NOT say the project is complete simply because source files were generated.

The project is complete only when:

```text
✓ Application builds
✓ Database migrations succeed
✓ Backend starts
✓ Frontend starts
✓ APIs respond
✓ Authentication works
✓ Core workflow works
✓ Agents execute
✓ Tests execute
✓ Failures are detected
✓ Automatic fixes can be attempted
✓ Security scans execute
✓ Code review executes
✓ Git integration works
✓ Artifacts are stored
✓ Audit events are created
✓ Deployment pipeline works
✓ Health checks work
✓ Documentation exists
```

---

# 67. EXECUTION INSTRUCTIONS

Start by inspecting the repository.

Then create:

```text
SYSTEM_ARCHITECTURE.md
IMPLEMENTATION_PLAN.md
```

Break development into small independently testable increments.

For every increment:

```text
Implement
→ Test
→ Review
→ Fix
→ Test again
```

After each major milestone provide:

```text
implemented components
files changed
tests passed
tests failed
known limitations
security issues
next milestone
```

Do not produce fake completion reports.

Do not leave core functionality as pseudo-code when a real implementation is expected.

Use production-quality engineering practices throughout.

---

# FINAL OBJECTIVE

Genesis must become more than:

```text
"AI code generator"
```

It must become:

```text
AI Software Engineering Organization
```

with the ability to:

```text
Think
Plan
Architect
Build
Test
Review
Secure
Fix
Deploy
Monitor
Maintain
```

The defining Genesis loop is:

```text
                     ┌───────────────┐
                     │     IDEA      │
                     └───────┬───────┘
                             ↓
                     ┌───────────────┐
                     │   PLAN / PRD  │
                     └───────┬───────┘
                             ↓
                     ┌───────────────┐
                     │  ARCHITECTURE │
                     └───────┬───────┘
                             ↓
                     ┌───────────────┐
                     │     BUILD     │
                     └───────┬───────┘
                             ↓
                     ┌───────────────┐
                     │     TEST      │
                     └───────┬───────┘
                             ↓
                  ┌──────────────────────┐
                  │       REVIEW         │
                  └──────────┬───────────┘
                             ↓
                  ┌──────────────────────┐
                  │   SECURITY SCAN      │
                  └──────────┬───────────┘
                             ↓
                    ┌────────────────┐
                    │    VALIDATE    │
                    └───────┬────────┘
                            │
                  ┌─────────┴─────────┐
                  │                   │
                FAIL                 PASS
                  │                   │
                  ↓                   ↓
             ┌─────────┐       ┌──────────┐
             │   FIX   │       │  DEPLOY  │
             └────┬────┘       └────┬─────┘
                  │                 ↓
                  └──────→ TEST ←───┘
```

Build Genesis as a **real software factory**, not a demo chatbot.