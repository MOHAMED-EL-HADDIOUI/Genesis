# Agent Runtime (v0.3)

How agents are defined, resolved, and executed.

## Code

| Path | Symbol | Role |
|---|---|---|
| `packages/agents/registry.py` | `AgentSpec`, `get_agent(name)` | 22 agent definitions (names asserted in `tests/test_agents.py`) |
| `packages/agents/runner.py` | `execute_agent(agent_name, task, context)`, `list_agents()` | single-agent execution entrypoint |
| `packages/runtime/runtime.py` | runtime | multi-step agent loop wiring |
| `packages/runtime/registry.py` | registry | runtime-side agent/tool registration |
| `packages/runtime/prompts.py` | prompts | system/task prompt templates |
| `packages/orchestration/executor.py` | `AgentExecutor` | runs queued tasks against agents, records `agent_runs` |
| `packages/orchestration/queue.py` | `Task`, `TaskQueue` | in-process task queue |
| `packages/orchestration/statemachine.py` | state machine | project lifecycle transitions (emits event + audit per transition) |

## Flow

`TaskQueue` → `AgentExecutor` → `execute_agent` → tool calls (permission-gated, see
`TOOL_SECURITY.md`) → `agent_runs` row (`state, attempt, tokens_in/out, cost_usd,
duration_ms, error`) → events on the SSE bus (`agent.started/progress/completed`).

## Frontend

`ProjectDetail → agents` tab (`AgentCard` grid) lists `agent_runs` via
`GET /api/v1/projects/{id}/agents`; live progress streams over
`GET /api/v1/stream?project_id=…` (SSE).
