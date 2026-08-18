# Using the Antigravity SDK in the NVSA OS

> **How `google-antigravity` is wired into `nvsa_os.py` — and how to extend it.**
> This covers every SDK touchpoint: Agent lifecycle, policies, hooks, streaming,
> session continuity, subagents, tools, and MCP servers.

---

## 1. The Role of the SDK in the Architecture

In the NVSA OS, the Antigravity SDK is the **Phase 4 Hardware Abstraction Layer
(HAL)**. It is the only component that actually touches the host operating system
— running shell commands, reading/writing files, and spawning sub-agents.

Our Python code (Phases 1–3) is purely cognitive: it embeds, retrieves, and
reasons. Once a `SymbolicDecision` says `allowed=True`, the intent is handed
to the SDK verbatim as a natural-language prompt and the agent figures out the
exact tools and commands to use.

```
NvsaOS.execute_rcall(intent)
    │
    ├── Phase 1: NeuralLayer.embed()           ← google-genai (Embeddings API)
    ├── Phase 2: SVGFS.retrieve_similar()      ← pure Python
    ├── Phase 3: SymbolicEngine.evaluate()     ← pure Python
    │
    └── Phase 4: AntigravityHAL.execute()      ← google-antigravity ← HERE
                      │
                      └── Agent(LocalAgentConfig) → .chat(intent)
                                                         │
                                                    streams tokens back
```

---

## 2. Authentication

`LocalAgentConfig` inherits auth from the environment. Two modes are supported:

### Vertex AI (Application Default Credentials — recommended for GCP)
```bash
export GOOGLE_CLOUD_PROJECT="your-project-id"
export GOOGLE_CLOUD_LOCATION="us-central1"
gcloud auth application-default login
```
```python
config = LocalAgentConfig(
    vertex=True,
    project=os.environ["GOOGLE_CLOUD_PROJECT"],
    location=os.environ["GOOGLE_CLOUD_LOCATION"],
    ...
)
```

### Gemini API Key (development / non-GCP)
```bash
export GEMINI_API_KEY="your-key"
```
```python
config = LocalAgentConfig(
    api_key=os.environ.get("GEMINI_API_KEY"),
    ...
)
```

In `nvsa_os.py`, `AntigravityHAL._build_config()` picks the right path
automatically by checking which env vars are present.

---

## 3. The Agent Lifecycle

Every `execute()` call in `AntigravityHAL` uses the async context manager
pattern — the only correct way to use the Agent:

```python
async with Agent(config) as agent:
    response = await agent.chat(intent)
    async for token in response:
        print(token, end="", flush=True)
```

| Step | What happens |
|------|-------------|
| `Agent(config)` | Instantiates — no connection yet |
| `async with` → `__aenter__` | Starts the session, connects to the local harness binary |
| `await agent.chat(intent)` | Sends the prompt; returns a `ChatResponse` stream handle immediately |
| `async for token in response` | Pulls text token deltas as they stream from the model |
| `__aexit__` | Tears down the session cleanly |

**Important**: `agent.chat()` returns a `ChatResponse` object, not a string.
You must consume it via `async for`, `.text()`, or `.resolve()`. Assigning and
ignoring it leaks the stream.

### ChatResponse methods

```python
response = await agent.chat("do something")

# Option A — stream tokens (used in nvsa_os.py)
async for token in response:          # yields str deltas
    print(token, end="")

# Option B — full text at once
text = await response.text()          # drains stream, returns str

# Option C — all semantic chunks (tokens + tool calls + tool results)
chunks = await response.resolve()     # returns list[StreamChunk | ToolCall | ToolResult]

# Option D — structured output (if response_schema was set)
data = await response.structured_output()   # returns parsed Pydantic model or dict

# Cancel mid-stream if the SymbolicEngine decides to abort
await response.cancel()
```

---

## 4. LocalAgentConfig — Every Field That Matters

```python
from google.antigravity import LocalAgentConfig, CapabilitiesConfig, policy
from google.antigravity.types import SessionContinuationMode, SubagentConfig

config = LocalAgentConfig(
    # ---------- Identity ----------
    system_instructions=(
        "You are the execution arm of the NVSA Agentic OS. "
        "Execute the user's intent efficiently and report outcomes."
    ),

    # ---------- What the agent can do ----------
    capabilities=CapabilitiesConfig(
        enable_subagents=True,          # allow agent to spawn sub-agents
        max_subagent_depth=1,           # flat delegation only (no sub-sub-agents)
        agent_behavior=AgentBehavior.AUTONOMOUS,  # no interactive prompts
    ),

    # ---------- Security / Policies ----------
    # allow_all() → fully autonomous, no confirmations (used in NVSA OS)
    # safe_defaults(handler) → confirms run_command interactively
    # deny("run_command") → strips shell access entirely
    policies=[policy.allow_all()],

    # ---------- Workspace scoping ----------
    # File tools are constrained to this directory only
    workspaces=["/home/aug18/jobs"],

    # ---------- Session continuity ----------
    # Reuse an existing conversation so agent has memory of prior R-Calls
    conversation_id=self._conversation_id,        # None → new session
    session_continuation_mode=SessionContinuationMode.CREATE_OR_RESUME,

    # ---------- Auth ----------
    vertex=True,                                   # or api_key="..."
    project=os.environ.get("GOOGLE_CLOUD_PROJECT"),
    location=os.environ.get("GOOGLE_CLOUD_LOCATION"),

    # ---------- Optional advanced ----------
    subagents=[...],           # register named sub-agents the agent can delegate to
    tools=[my_custom_fn],      # expose Python callables as agent tools
    mcp_servers=[...],         # attach MCP tool servers
    model="gemini-2.0-flash",  # override the default model
    budget_config=BudgetConfig(max_tool_calls=20),  # cap resource use
)
```

---

## 5. Policies — Controlling What the Agent Can Do

Policies are the SDK's runtime security layer. They complement the NVSA symbolic
guardrails: NVSA decides **whether** to run something; policies control **how**
the agent can run it.

```python
from google.antigravity import policy

# ── Preset policies ─────────────────────────────────────────────────
policy.allow_all()           # approve every tool call — used in nvsa_os.py
policy.deny_all()            # block every tool call
policy.safe_defaults(handler)# confirm run_command, allow everything else
policy.confirm_run_command() # specifically ask before shell commands
policy.workspace_only(["/home/aug18/jobs"])  # file tools restricted to dirs

# ── Granular policies ───────────────────────────────────────────────
policy.allow("run_command")          # allow shell only
policy.deny("search_web")            # block web search
policy.deny("run_command",           # conditional deny — block rm -rf
    when=lambda call: "rm -rf" in str(call.args))

# ── Combining policies (evaluated in order, first match wins) ───────
policies=[
    policy.deny("run_command", when=lambda c: "rm -rf" in str(c.args)),
    policy.deny("run_command", when=lambda c: "sudo" in str(c.args)),
    policy.allow_all(),              # allow everything else
]
```

### NVSA Integration Point — Layered Security

The NVSA Symbolic Engine (Phase 3) is a **pre-flight check** before the agent
session even starts. Policies are a **runtime check** enforced per tool call
inside the session. Together they form two independent defence layers:

```
Intent → [NVSA SymbolicEngine] → denied? → blocked before agent starts
                                → allowed? → Agent starts
                                               ↓
                                         [SDK policies] → denied? → tool call rejected
                                                        → allowed? → tool executes
```

A concrete upgrade from the current `allow_all()` to layered policies:

```python
policies=[
    # Block the most dangerous patterns even if NVSA passes them through
    policy.deny("run_command",
        when=lambda c: any(p in str(c.args) for p in ["rm -rf", "mkfs", "dd if="])),
    policy.deny("run_command",
        when=lambda c: "sudo" in str(c.args) and "chmod 777" in str(c.args)),
    # Allow everything else
    policy.allow_all(),
]
```

---

## 6. CapabilitiesConfig — Enabling and Disabling Tools

Use `enabled_tools` / `disabled_tools` to strip tools from the agent's context
entirely (saves tokens and prevents the model from even attempting them):

```python
from google.antigravity.types import BuiltinTools

# All available built-in tools:
# LIST_DIR, SEARCH_DIR, FIND_FILE, VIEW_FILE, CREATE_FILE, EDIT_FILE,
# RUN_COMMAND, ASK_QUESTION, START_SUBAGENT, GENERATE_IMAGE, SEARCH_WEB,
# READ_URL_CONTENT, FINISH

# Read-only agent (no shell, no writes)
CapabilitiesConfig(
    disabled_tools=[
        BuiltinTools.RUN_COMMAND,
        BuiltinTools.CREATE_FILE,
        BuiltinTools.EDIT_FILE,
    ]
)

# Researcher agent (web + read only)
CapabilitiesConfig(
    enabled_tools=[
        BuiltinTools.SEARCH_WEB,
        BuiltinTools.READ_URL_CONTENT,
        BuiltinTools.VIEW_FILE,
    ]
)

# Executor agent (shell only, no web)
CapabilitiesConfig(
    enabled_tools=[
        BuiltinTools.RUN_COMMAND,
        BuiltinTools.CREATE_FILE,
        BuiltinTools.EDIT_FILE,
        BuiltinTools.VIEW_FILE,
        BuiltinTools.LIST_DIR,
    ]
)
```

### Distinction: disabled_tools vs. policy.deny()

| | `disabled_tools` | `policy.deny()` |
|---|---|---|
| Tool visible to model? | No — stripped from context | Yes — model sees it |
| Tokens wasted? | No | Yes (model may attempt it) |
| Model knows why? | No | Yes — gets a denial message |
| Use case | Tools irrelevant to the agent's purpose | Conditional, context-dependent blocks |

---

## 7. Streaming — Consuming the Agent's Output

The `async for token in response` pattern in `AntigravityHAL.execute()` gives
you raw text deltas. For the NVSA OS, you want to also observe tool calls to
record them in episodic memory:

```python
from google.antigravity.types import StreamChunk, ToolCall, ToolResult

response = await agent.chat(intent)
chunks = await response.resolve()   # drain all at once

for chunk in chunks:
    if isinstance(chunk, ToolCall):
        print(f"[Tool] {chunk.name}({chunk.args})")
        # Log to SVGFS episodic memory
        svgfs.write(
            text=f"TOOL_CALL: {chunk.name} args={chunk.args}",
            vector=neural.embed(str(chunk.args)),
            symbolic={"type": "episodic", "kind": "tool_call"},
        )
    elif isinstance(chunk, ToolResult):
        print(f"[Result] {chunk.name}: {str(chunk.result)[:100]}")
    else:
        # StreamChunk — text token delta
        print(chunk, end="", flush=True)
```

---

## 8. Session Continuity — Persistent Agent Memory

The `conversation_id` mechanism lets the NVSA OS maintain a **stateful agent
session** across multiple R-Calls. The agent remembers what it did in previous
turns within the session.

```python
class AntigravityHAL:
    def __init__(self):
        self._conversation_id: str | None = None   # starts None (new session)

    async def execute(self, intent: str) -> str:
        config = LocalAgentConfig(
            conversation_id=self._conversation_id,
            session_continuation_mode=(
                SessionContinuationMode.CREATE_OR_RESUME
                if self._conversation_id
                else SessionContinuationMode.CREATE_ONLY
            ),
            ...
        )
        async with Agent(config) as agent:
            response = await agent.chat(intent)
            async for token in response:
                ...
            # Capture the ID for next R-Call
            if agent.conversation_id:
                self._conversation_id = agent.conversation_id
```

**Session continuation modes:**

| Mode | Behaviour |
|------|-----------|
| `CREATE_ONLY` | Always starts a fresh session — no history |
| `CREATE_OR_RESUME` | Resume existing session if `conversation_id` is set, else create |
| `RESUME` | Must resume — raises if `conversation_id` is None or not found |

This means across a session, the agent in Turn 2 knows: *"I already created
`system_status.txt` in Turn 1"* — enabling true multi-step workflows without
re-explaining context each time.

---

## 9. Hooks — Observing and Intercepting the Agent

Hooks let you intercept the agent's execution without changing its logic. They
are the right place to wire the NVSA pipeline's observability layer.

### Hook types

| Hook class | Timing | Can block? | Use case |
|-----------|--------|-----------|---------|
| `PreTurnHook` | Before each turn | No | Logging |
| `PostTurnHook` | After each turn | No | Metrics, SVGFS write-back |
| `PreToolCallDecideHook` | Before each tool call | **Yes** | Runtime guardrails |
| `PostToolCallHook` | After each tool call | No | Audit log, episodic memory |
| `OnSessionStartHook` | Session opens | No | Init / telemetry |
| `OnSessionEndHook` | Session closes | No | Cleanup |
| `OnToolErrorHook` | Tool fails | No | Error logging |
| `OnCompactionHook` | Context compacted | No | Memory management |

### Example: Hook-based NVSA write-back

Rather than writing episodic memory only at the end of `execute_rcall()`,
a `PostToolCallHook` can record every individual tool action the agent takes:

```python
from google.antigravity.hooks.hooks import PostToolCallHook, HookContext
from google.antigravity.types import ToolCall, ToolResult

class NvsaAuditHook(PostToolCallHook):
    def __init__(self, svgfs: SVGFS, neural: NeuralLayer):
        self.svgfs = svgfs
        self.neural = neural

    async def run(self, context: HookContext, data: tuple[ToolCall, ToolResult]) -> None:
        tool_call, tool_result = data
        entry_text = (
            f"TOOL: {tool_call.name} | "
            f"args={tool_call.args} | "
            f"error={tool_result.error}"
        )
        vec = self.neural.embed(entry_text)
        self.svgfs.write(
            text=entry_text,
            vector=vec,
            symbolic={
                "type": "episodic",
                "kind": "tool_call",
                "tool": tool_call.name,
                "success": tool_result.error is None,
            },
        )

# Wire into LocalAgentConfig:
config = LocalAgentConfig(
    hooks=[NvsaAuditHook(svgfs=my_svgfs, neural=my_neural)],
    ...
)
```

### Example: PreToolCallDecideHook as a runtime NVSA guardrail

This is the most powerful integration point — you can run a full NVSA inference
check per tool call, not just per intent:

```python
from google.antigravity.hooks.hooks import PreToolCallDecideHook, HookContext, HookResult

class NvsaRuntimeGuardrail(PreToolCallDecideHook):
    def __init__(self, os_kernel: "NvsaOS"):
        self.os_kernel = os_kernel

    async def run(self, context: HookContext, data: ToolCall) -> HookResult:
        if data.name == "run_command":
            cmd = str(data.args.get("command", ""))
            decision = self.os_kernel.sys_infer(f"run shell command: {cmd}")
            if not decision.allowed:
                return HookResult.deny(
                    f"NVSA guardrail: {decision.reason}"
                )
        return HookResult.approve()

config = LocalAgentConfig(
    hooks=[NvsaRuntimeGuardrail(os_kernel=my_nvsa_os)],
    policies=[policy.allow_all()],  # policy layer still runs after hook
    ...
)
```

---

## 10. Subagents — sys_spawn_subagent in Practice

The `sys_spawn_subagent` R-Call maps directly to `SubagentConfig`. The root agent
delegates to a named sub-agent which runs with its own capability profile.

```python
from google.antigravity.types import SubagentConfig, SubagentCapabilities
from google.antigravity.types import BuiltinTools, AgentBehavior

# Define specialist sub-agents at session creation time
researcher = SubagentConfig(
    name="researcher",
    description="Analyses codebases and retrieves technical context.",
    system_instructions="You are a read-only research agent. Never modify files.",
    capabilities=SubagentCapabilities(
        enabled_tools=[
            BuiltinTools.VIEW_FILE,
            BuiltinTools.SEARCH_DIR,
            BuiltinTools.SEARCH_WEB,
            BuiltinTools.READ_URL_CONTENT,
        ],
        agent_behavior=AgentBehavior.AUTONOMOUS,
    ),
)

implementer = SubagentConfig(
    name="implementer",
    description="Writes and edits code files based on research findings.",
    system_instructions="You are a code writer. Only create or edit files. No shell commands.",
    capabilities=SubagentCapabilities(
        enabled_tools=[
            BuiltinTools.VIEW_FILE,
            BuiltinTools.CREATE_FILE,
            BuiltinTools.EDIT_FILE,
        ],
    ),
)

config = LocalAgentConfig(
    capabilities=CapabilitiesConfig(
        enable_subagents=True,
        max_subagent_depth=1,
    ),
    subagents=[researcher, implementer],
    policies=[policy.allow_all()],
    workspaces=["/home/aug18/jobs"],
    ...
)

# The root agent can now invoke "researcher" and "implementer" by name
# via its START_SUBAGENT tool. In sys_spawn_subagent, we direct the root
# agent to do exactly that:
async with Agent(config) as agent:
    response = await agent.chat(
        "Delegate to the 'researcher' sub-agent: "
        "Find the three slowest SQL queries in db/queries.py and summarise them."
    )
```

### Mapping NVSA spec to SDK subagent pattern

The spec's `sys_spawn_subagent(goal_graph)` maps to this flow:

```
SymbolicEngine produces a goal graph:
  Node A: "Analyse schema" → spawn researcher
  Node B: "Write fix"      → spawn implementer  (depends on A)
  Node C: "Run tests"      → root agent (shell)

→ sys_spawn_subagent("Analyse the DB schema", name="researcher")
→ sys_spawn_subagent("Write the index fix based on research", name="implementer")
→ execute_rcall("Run the test suite and report results")
```

---

## 11. Custom Python Tools

You can expose Python functions as additional tools the agent can call:

```python
def get_svgfs_memory_count() -> int:
    """Returns the number of entries in the SVGFS semantic memory."""
    return my_nvsa_os.svgfs.count()

def query_episodic_memory(query: str) -> list[str]:
    """
    Retrieves the top-3 most similar past R-Call outcomes for a given query.
    Args:
        query: A natural language description of what you're looking for.
    Returns:
        A list of matching memory entry texts.
    """
    vec = my_nvsa_os.sys_embed(query)
    results = my_nvsa_os.svgfs.retrieve_similar(vec, top_k=3, filter_type="episodic")
    return [mem.text for _, mem in results]

config = LocalAgentConfig(
    tools=[get_svgfs_memory_count, query_episodic_memory],
    ...
)
```

The agent sees the function name, type signature, and docstring as its tool
description. **Write clear docstrings** — the agent uses them to decide when
and how to call the tool.

---

## 12. MCP Servers

MCP (Model Context Protocol) servers expose tool sets over stdio or HTTP.
Useful for attaching databases, external APIs, or domain-specific tooling:

```python
from google.antigravity.types import McpStdioServer, McpStreamableHttpServer

# stdio MCP — runs as a subprocess
sqlite_mcp = McpStdioServer(
    name="sqlite",
    command="uvx",
    args=["mcp-server-sqlite", "--db-path", "/home/aug18/jobs/app.db"],
)

# HTTP MCP — connects to a running server
metrics_mcp = McpStreamableHttpServer(
    name="metrics",
    url="http://localhost:8080/mcp",
)

config = LocalAgentConfig(
    mcp_servers=[sqlite_mcp, metrics_mcp],
    ...
)
# Agent now has access to sqlite query tools and metrics tools natively
```

---

## 13. Budget and Retry Config

```python
from google.antigravity.types import BudgetConfig, RetryConfig

config = LocalAgentConfig(
    # Cap resource usage per R-Call
    budget_config=BudgetConfig(
        max_model_calls=10,      # max reasoning steps
        max_tool_calls=25,       # max tool invocations
        max_output_tokens=4096,  # max tokens generated
    ),
    # Override retry behaviour
    retry_config=RetryConfig(
        # Uses SDK defaults if omitted (exponential backoff, standard counts)
    ),
    ...
)
```

---

## 14. Full Upgraded AntigravityHAL

Putting it all together — a production-hardened version of the HAL from
`nvsa_os.py` with hooks, layered policies, tool observation, and budget caps:

```python
class AntigravityHAL:
    def __init__(self, svgfs: SVGFS, neural: NeuralLayer, workspace: str = WORKSPACE):
        self._svgfs = svgfs
        self._neural = neural
        self._workspace = workspace
        self._conversation_id: str | None = None

    def _build_config(self, os_kernel: "NvsaOS") -> LocalAgentConfig:
        return LocalAgentConfig(
            system_instructions=(
                "You are the execution arm of the NVSA Agentic OS. "
                "Execute the user's intent efficiently and report outcomes."
            ),
            capabilities=CapabilitiesConfig(
                enable_subagents=True,
                max_subagent_depth=1,
                agent_behavior=AgentBehavior.AUTONOMOUS,
            ),
            # Layered policies: NVSA already filtered dangerous intents,
            # but add runtime shell-level guards as a second line of defence
            policies=[
                policy.deny("run_command",
                    when=lambda c: any(
                        p in str(c.args) for p in ["rm -rf", "mkfs", "dd if="]
                    )),
                policy.allow_all(),
            ],
            workspaces=[self._workspace],
            conversation_id=self._conversation_id,
            session_continuation_mode=(
                SessionContinuationMode.CREATE_OR_RESUME
                if self._conversation_id
                else SessionContinuationMode.CREATE_ONLY
            ),
            # Hook: record every tool call to SVGFS episodic memory
            hooks=[NvsaAuditHook(self._svgfs, self._neural)],
            # Budget: cap each R-Call to prevent runaway agents
            budget_config=BudgetConfig(max_tool_calls=20, max_model_calls=8),
        )

    async def execute(self, intent: str, os_kernel: "NvsaOS") -> str:
        config = self._build_config(os_kernel)
        output_parts: list[str] = []
        async with Agent(config) as agent:
            response = await agent.chat(intent)
            async for token in response:
                print(token, end="", flush=True)
                output_parts.append(token)
            if agent.conversation_id:
                self._conversation_id = agent.conversation_id
        print()
        return "".join(output_parts)
```

---

## 15. Summary — SDK Touchpoints in nvsa_os.py

| Code location | SDK symbol used | Purpose |
|--------------|----------------|---------|
| `AntigravityHAL._build_config()` | `LocalAgentConfig` | Declares agent identity, policies, workspace, session |
| `AntigravityHAL._build_config()` | `CapabilitiesConfig` | Enables subagents, sets max depth and behavior |
| `AntigravityHAL._build_config()` | `policy.allow_all()` | Autonomous execution without confirmation stalls |
| `AntigravityHAL._build_config()` | `SessionContinuationMode` | Reuses conversation across R-Calls |
| `AntigravityHAL.execute()` | `Agent(config)` | Spawns the execution agent |
| `AntigravityHAL.execute()` | `agent.chat(intent)` | Sends the verified intent to the agent |
| `AntigravityHAL.execute()` | `async for token in response` | Streams output back to NVSA OS |
| `AntigravityHAL.execute()` | `agent.conversation_id` | Captures session ID for continuity |
| `AntigravityHAL.execute_subagent()` | `SubagentConfig` | Defines a specialist sub-agent |
| `NvsaOS.bootstrap_rules()` | *(none — pure Python)* | Seeds SVGFS before any agent starts |
| `NvsaOS.execute_rcall()` | *(indirectly via HAL)* | Orchestrates the 5-phase pipeline |
