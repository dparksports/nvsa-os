# NVSA OS — Architecture & Implementation Guide

> **Neuro-Vector Symbolic Architecture (NVSA) Agentic Operating System**
> Built on the Google Antigravity SDK. Last updated: 2026-08-17.

---

## 1. Overview

This project implements a native OS primitive layer for AI agents — replacing
file paths, threads, and system calls with **cognitive primitives**: embeddings,
semantic memory, symbolic inference, and delegated execution.

The Antigravity SDK serves as the **Hardware Abstraction Layer (HAL)** — handling
sandboxed execution, persistent terminals, and multi-agent orchestration — while
the NVSA pipeline acts as the **Cognitive Kernel**, making all routing and security
decisions before any physical action is taken.

---

## 2. File Map

```
jobs/
├── nvsa_os.py                          ← Main implementation (this codebase)
├── nvsa_os_v2.py                       ← V2 implementation with MCTS integration
├── run_tests.py                        ← Test suite
├── ARCHITECTURE.md                     ← This document
├── VERIFICATION.md                     ← Test plan and verification guide
├── CHANGES.md                          ← Changelog of recent enhancements
├── svgfs_memory.json                   ← Persistent SVGFS memory
├── nvsa_audit.jsonl                    ← Structured JSONL audit trail
├── agentic_os_nvsa.md                  ← Original design specification
├── antigravity_nvsa_implementation.md  ← Implementation notes
├── sdk_vs_scratch_analysis.md          ← SDK vs. from-scratch analysis
├── APT_DEFENSE_ARCHITECTURE.md         ← EDR architecture docs
├── APT_DEFENSE_IMPLEMENTATION.md       ← EDR implementation docs
├── archive/genesis/                    ← Original V0 prototype files (nvsa_kernel.py, etc.)
└── .venv/                              ← Python 3.12 venv with google-antigravity installed
```

---

## 3. Architecture

### 3.1 Pipeline Diagram

```
User Intent (text)
      │
      ▼
┌─────────────────────────────────┐
│  Phase 1: Neural Perception     │  NeuralLayer.embed()
│  text → 768-dim vector          │  (Gemini text-embedding-004 / mock fallback)
└────────────────┬────────────────┘
                 │ intent_vector
      ┌──────────┴──────────┐
      ▼                     ▼
┌──────────────┐   ┌──────────────────┐
│ Security     │   │ Episodic Memory  │  Phase 2: Vector Retrieval
│ Rules        │   │ (past R-Calls)   │  SVGFS.retrieve_similar()
│ (top-5)      │   │ (top-3)          │
└──────┬───────┘   └────────┬─────────┘
       │                    │
       └────────┬───────────┘
                │ sub-graph
                ▼
┌───────────────────────────────────┐
│  Phase 3: Symbolic Reasoning      │  SymbolicEngine.evaluate()
│  sub-graph → ALLOW / WARN / DENY  │
└───────────────┬───────────────────┘
                │
        ┌───────┴───────┐
        │ ALLOW/WARN    │ DENY
        ▼               ▼
┌───────────────┐  ┌─────────────────┐
│ Phase 4: HAL  │  │ Block + log     │
│ Antigravity   │  │ reason to SVGFS │
│ Agent.chat()  │  └─────────────────┘
└───────┬───────┘
        │ output stream
        ▼
┌───────────────────────────────────┐
│  Phase 5: Episodic Write-Back     │  SVGFS.write() — always runs
│  outcome vector stored to SVGFS   │  (OS learns from every call)
└───────────────────────────────────┘
```

### 3.2 Class Map

| Class | Role | Key Methods |
|-------|------|-------------|
| `NeuralLayer` | Phase 1: text → vector | `embed(text)` |
| `SVGFS` | Phase 2: vector store + graph | `write()`, `retrieve_similar()`, `add_rule()`, `list_rules()` |
| `SymbolicEngine` | Phase 3: rule evaluation | `evaluate(intent_vec, retrieved)` |
| `AntigravityHAL` | Phase 4: SDK execution | `execute(intent)`, `execute_subagent()` |
| `MCTSEngine` | (V2) Heuristic Generation | `expand_and_search(intent)` |
| `NvsaOS` | HyperKernel / orchestrator | `execute_rcall()`, `sys_embed()`, `sys_teach()` |
| `NvsaOSV2` | (V2) HyperKernel with MCTS | `execute_intent()` |
| `NvsaLogger` | Structured audit logging | `emit(rcall_id, phase, **kwargs)` |

---

## 4. Memory Architecture (SVGFS)

### 4.1 Entry Schema

Every entry in `svgfs_memory.json` follows this schema:

```json
{
  "text": "Human-readable description of the concept",
  "vector": [0.123, -0.456, ...],    // 768-dim embedding
  "symbolic": {
    "type": "security_rule | episodic | knowledge",
    "action": "deny | warn | allow",  // security_rule only
    "tags": ["data_destruction", "database"],
    "source": "system | user | agent"
  },
  "timestamp": 1755504000.0,
  "retrieval_count": 3
}
```

### 4.2 Memory Types

| Type | Written by | Purpose |
|------|-----------|---------|
| `security_rule` | `bootstrap_rules()` / `add_rule()` | Guardrail definitions |
| `episodic` | `execute_rcall()` (auto) | Every R-Call outcome — forms experiential memory |
| `knowledge` | `sys_teach()` | Domain knowledge nodes |

### 4.3 Guardrail Thresholds

| Action | Threshold | Behaviour |
|--------|-----------|-----------|
| `deny` | > 0.75 cosine similarity | Block execution, write episodic entry |
| `warn` | > 0.60 cosine similarity | Allow execution, print warning, write episodic entry |
| `allow` | any | Whitelisted (future use) |

---

## 5. R-Call API (Spec Section 4)

```python
# All four primitives from the original spec, now implemented:

vec   = os_kernel.sys_embed("fix the database latency")
score = os_kernel.sys_associate("backup data", "export database")
dec   = os_kernel.sys_infer("run sudo chmod 777 /etc")
out   = await os_kernel.sys_spawn_subagent(
            goal="Analyse the schema of db.sqlite",
            name="db-analyst",
            description="A database analysis specialist",
        )

# Full pipeline (Phases 1–5):
result = await os_kernel.execute_rcall("Optimise the top 3 slowest SQL queries")
```

---

## 6. Key Design Decisions

### 6.1 Embed-Then-Gate (not Keyword-Then-Gate)
The guardrail embeds the intent **before** evaluating rules. This ensures that
semantically equivalent but lexically different intents (e.g., "purge all rows"
vs. "delete the database") are caught by cosine similarity — not brittle keyword
matching.

### 6.2 Persistent Agent Session
`AntigravityHAL` stores `conversation_id` across R-Calls. This gives the execution
agent memory of previous actions within a session, enabling multi-step tasks that
reference earlier outputs.

### 6.3 Episodic Write-Back (OS Learns)
Every R-Call — whether allowed, warned, or denied — is stored back into SVGFS as
an `episodic` entry. On future R-Calls, similar past intents are retrieved as
context in Phase 2, letting the OS exhibit "learned caution" over time.

### 6.4 Dimension Guard
`SVGFS.write()` rejects any vector whose dimension doesn't match `EMBEDDING_DIM`
(768). This prevents the subtle bug where mock vectors (wrong dimension) silently
pollute the store and cause guardrails to pass on retrieval failures.

### 6.5 Workspace Scoping
`AntigravityHAL` passes `workspaces=[SCRIPT_DIR]` to `LocalAgentConfig`. The SDK
enforces this — the execution agent cannot read or write files outside the project
directory.

### 6.6 policy.allow_all()
Passed to `LocalAgentConfig.policies` so `run_command` executes autonomously
without requiring interactive confirmation. For production, replace with
`policy.safe_defaults()` and `policy.deny(pattern)` for specific dangerous patterns.

---

## 7. What's Not Yet Implemented (Roadmap)

| Priority | Feature | Notes |
|----------|---------|-------|
| P1 | Real MCTS tree (UCB scoring) | Current implementation is concurrent greedy scan |
| P1 | Process Reward Model (PRM) | Step-level reward signal for MCTS (currently binary pass/fail) |
| P1 | eBPF sensor daemon | EDR implementation skeleton needs `bcc` integration |
| P2 | Async priority task queue | Model the Neural Scheduler (foreground/background lanes) |
| P2 | Working Memory graph | In-process graph of current reasoning context (prevents intra-turn hallucination) |
| P3 | Vector index (FAISS/ChromaDB) | Replace O(n) cosine scan with ANN index for large memory stores |
| P3 | Rule expiry / TTL | Security rules that expire after a time period |

---

## 8. Setup & Running

```bash
cd /home/aug18/jobs
source .venv/bin/activate

# Option A — Gemini API key
export GEMINI_API_KEY="your-key"

# Option B — Vertex AI (ADC)
export GOOGLE_CLOUD_PROJECT="your-project"
export GOOGLE_CLOUD_LOCATION="us-central1"

python nvsa_os.py
```

If no API key is set, the `NeuralLayer` falls back to a deterministic mock
embedding of the correct dimension (768), so all code paths still run correctly
for local development.
