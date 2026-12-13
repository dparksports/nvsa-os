<div align="center">

# 🌌 NVSA Agentic OS
### Neuro-Vector Symbolic Architecture & System 2 Search Kernel
**Bridging Cognitive Reasoning, Vector Symbolic Memory, and Google Antigravity SDK Physical Execution**

[![Python 3.12](https://img.shields.io/badge/Python-3.12+-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![Google Antigravity](https://img.shields.io/badge/Google-Antigravity_SDK-4285F4?style=for-the-badge&logo=google&logoColor=white)](https://ai.google.dev)
[![Gemini Embeddings](https://img.shields.io/badge/Gemini-text--embedding--004-00A67E?style=for-the-badge&logo=google-gemini&logoColor=white)](https://ai.google.dev)
[![Tests: 45/45 Passing](https://img.shields.io/badge/Tests-45%2F45%20Passing-success?style=for-the-badge)](./run_tests.py)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg?style=for-the-badge)](./LICENSE)

<br/>

![NVSA Architecture Infographic](./assets/nvsa_architecture_infographic.jpg)

</div>

---

## 📖 Executive Summary

The **NVSA Agentic OS** is an open-source research and production prototype for autonomous AI agents. While modern LLM frameworks treat agents as linear autoregressive loops (hoping the model doesn't hallucinate commands), NVSA introduces a **strict separation between Cognitive Reasoning and Physical Execution**:

* **The Brain (NVSA + MCTS)**: High-dimensional geometric perception, persistent vector-graph memory (SVGFS), deterministic symbolic logic gates, and Monte Carlo Tree Search simulation.
* **The Body (Google Antigravity SDK)**: Sandboxed OS terminal access, tool orchestration, token streaming, and subagent lifecycle management.

```
                   ┌─────────────────────────────────────────────────────────────┐
                   │                      NVSA HYPERKERNEL                       │
                   ├─────────────────────────────────────────────────────────────┤
USER INTENT ──────►│  [Phase 1] Neural Perception (Gemini Embedding Vector)     │
                   │                           │                                 │
                   │                           ▼                                 │
                   │  [Phase 2] Semantic Retrieval (SVGFS Vector-Graph Memory)   │
                   │                           │                                 │
                   │                           ▼                                 │
                   │  [Phase 3] Symbolic Reasoning (Deterministic Logic Gates)   │
                   │                           │                                 │
                   │                           ▼                                 │
                   │  [MCTS Engine] Shadow Simulation & Compiler Verification    │
                   ├───────────────────────────┬─────────────────────────────────┤
                   │                           ▼                                 │
                   │  [Phase 4] Antigravity HAL Physical Execution               │
                   │                           │                                 │
                   │                           ▼                                 │
                   │  [Phase 5] Episodic Memory Write-Back (Continuous Learning) │
                   └─────────────────────────────────────────────────────────────┘
```

---

## ⚡ Why NVSA? Solving the Fundamental Flaws of LLM Agents

| Challenge in Standard Agents | How Google Antigravity SDK Solves It | How NVSA & MCTS Elevates It |
|---|---|---|
| **Syntactic Security Bypass** | `policy.deny("run_command", when=...)` blocks known strings (e.g. `rm -rf`). | **Geometric Guardrails**: Vector distance catches intent (`python -c "import shutil; shutil.rmtree('/')"`) before agent invocation. |
| **Session Amnesia** | Maintains working memory across turns within a single `conversation_id`. | **Infinite-Horizon SVGFS**: Persists episodic knowledge across thousands of isolated sessions via associative recall ($O(\log N)$). |
| **Linear Hallucination compounding** | Streams stdout/stderr back into context. | **System 2 MCTS Simulation**: Expands $N$ candidate execution branches in ephemeral shadow sandboxes, prunes syntax errors, and only commits verified paths. |
| **Fragile Prompt-Based Routing** | Model decides when to call tools based on prompt attention. | **Computable Symbolic Control**: Logic gates deterministically route subagents (`sys_spawn_subagent`) via structured metadata. |

---

## 🔬 System 2 AI: MCTS Simulation & Formal Verification

Standard agent architectures are **System 1 (Linear Autoregressive)**: they guess a command, execute it on the host OS, and if it breaks, apologize and attempt to fix the damage.

**Agentic OS V2** introduces **System 2 Reasoning**:

<div align="center">

![System 2 MCTS Infographic](./assets/system2_mcts_infographic.jpg)

</div>

1. **Heuristic Expansion (Gemini 1.5 Pro)**: Generates $N$ distinct technical approaches to fulfill the user's intent.
2. **Ephemeral Shadow Simulation**: Tests each candidate branch against dry-run environments, syntax linters, and compiler verifiers.
3. **Tree Pruning & Backtracking**: Branches with nonzero exit codes or safety violations receive a $0.0$ reward and are immediately pruned.
4. **Physical Execution Hand-Off**: Only the mathematically verified path ($1.0$ reward) is passed to the Google Antigravity HAL.

---

## 🏛️ The 5-Phase Cognitive Pipeline

### 1. Phase 1: Neural Perception (`NeuralLayer`)
Converts raw unstructured human intent into native 768-dimensional vector embeddings using Gemini `text-embedding-004`. Includes a deterministic, seeded 768-dim mock fallback for zero-dependency offline testing.

### 2. Phase 2: Semantic Retrieval (`SVGFS`)
The **Semantic Vector-Graph File System** stores typed memory nodes (`security_rule`, `episodic`, `knowledge`). Performs cosine similarity searches with dimension safety guards and type filtering.

### 3. Phase 3: Symbolic Reasoning (`SymbolicEngine`)
Evaluates vector distances against retrieved guardrails using deterministic Python control flow:
* **DENY** ($\text{similarity} > 0.75$ on destructive rules): Execution is physically halted in Python before any agent is spawned.
* **WARN** ($0.55 < \text{similarity} \le 0.75$): Flags cautionary flags to the execution harness.
* **ALLOW**: Safe execution path approved.

### 4. Phase 4: Hardware Abstraction Layer (`AntigravityHAL`)
Dispatches verified intents to the **Google Antigravity SDK**:
* Autonomous execution via `policy.allow_all()` or layered security policies.
* Workspace scoping (sandboxed to local repository).
* Stateful multi-turn continuity via `conversation_id`.
* Subagent orchestration via `SubagentConfig`.

### 5. Phase 5: Episodic Memory Write-Back
Every completed R-Call outcome, execution time, and generated command is committed back to SVGFS, allowing the OS to exhibit **Learned Caution** in future sessions.

---

## 📚 In-Depth Documentation Index

The repository contains comprehensive technical specifications developed throughout the project:

* 📄 [`ARCHITECTURE.md`](./ARCHITECTURE.md): Complete 5-phase pipeline architecture, class diagrams, and mathematical formulations.
* 📄 [`CHANGES.md`](./CHANGES.md): Comprehensive change log, design rationales, and audit history.
* 📄 [`PHASE_1_REVIEW_AND_NEXT_STEPS.md`](./PHASE_1_REVIEW_AND_NEXT_STEPS.md): Phase 1 retrospective and Phase 2 architecture roadmap.
* 📄 [`APT_DEFENSE_ARCHITECTURE.md`](./APT_DEFENSE_ARCHITECTURE.md): Agentic EDR architecture leveraging NVSA and eBPF sensors.
* 📄 [`APT_DEFENSE_IMPLEMENTATION.md`](./APT_DEFENSE_IMPLEMENTATION.md): Step-by-step implementation guide for real-time cyber defense and kill chain execution.
* 📄 [`SDK_INTEGRATION.md`](./SDK_INTEGRATION.md): Deep-dive reference on `google-antigravity` (Agent lifecycle, hooks, policies, MCP servers, subagents).
* 📄 [`VERIFICATION.md`](./VERIFICATION.md): Verification test plan, unit & integration test suite with expected outputs.
* 📄 [`NVSA_VALUE_PROPOSITION.md`](./NVSA_VALUE_PROPOSITION.md): Conceptual breakdown of why NVSA is necessary on top of the Antigravity SDK.
* 📄 [`NVSA_LOGIC_AND_RAG.md`](./NVSA_LOGIC_AND_RAG.md): Why NVSA is deterministic control flow, not traditional text-augmentation RAG.
* 📄 [`BEYOND_TRAFFIC_ROUTING.md`](./BEYOND_TRAFFIC_ROUTING.md): Architectural roadmap from semantic traffic routing to full System 2 search.
* 📄 [`NEURO_SYMBOLIC_SEARCH.md`](./NEURO_SYMBOLIC_SEARCH.md): Analysis of DeepMind's AlphaCode & AlphaGeometry alongside open-source frameworks.
* 📄 [`AGENTIC_OS_V2_BLUEPRINT.md`](./AGENTIC_OS_V2_BLUEPRINT.md): 4-layer blueprint for the complete Neuro-Symbolic Search OS.
* 📄 [`MCTS_NVSA_VS_SDK.md`](./MCTS_NVSA_VS_SDK.md): Historical timeline (2022–2024) and current open problems in System 2 AI.

---

## 🚀 Quickstart & Verification

### Prerequisites
* Python 3.12+
* Google Antigravity SDK (`pip install google-antigravity`)
* Google GenAI SDK (`pip install google-genai`)
* NumPy & FAISS (`pip install numpy faiss-cpu`)

```bash
# Clone the repository
git clone https://github.com/dparksports/nvsa-os.git
cd nvsa-os

# Activate virtual environment
source .venv/bin/activate
```

### Running the Full Test Suite
The automated test suite runs 45 verification tests covering neural embeddings, SVGFS vector operations, FAISS index acceleration, symbolic thresholding, V1 pipeline, V2 MCTS UCB1 engine, Process Reward Model (PRM), and the EDR HyperKernel with MITRE ATT&CK rules:

```bash
python run_tests.py
```

**Expected Output:**
```text
--- NeuralLayer ---
  PASS  mock_embed_deterministic
  PASS  mock_embed_dim
  PASS  mock_embed_distinct_vectors
  PASS  mock_embed_unit_norm

--- SVGFS ---
  PASS  svgfs_self_similarity
  PASS  svgfs_dim_guard
  PASS  svgfs_filter_type
  PASS  svgfs_retrieval_count

--- SymbolicEngine ---
  PASS  sym_deny
  PASS  sym_warn_allows
  PASS  sym_below_threshold_allows
  PASS  sym_deny_beats_warn

--- sys_infer ---
  PASS  sys_infer_ruleset_filters_matching
  PASS  sys_infer_ruleset_filters_nonmatching

--- sys_teach ---
  PASS  sys_teach_stores_entry
  PASS  sys_teach_entry_in_svgfs
  PASS  sys_teach_tags_correct

--- V1 Pipeline ---
  PASS  rcall_safe_allowed
  PASS  rcall_output_not_none
  PASS  rcall_episodic_written
  PASS  rcall_memory_id_is_int
  PASS  rcall_has_rcall_id
  PASS  rcall_elapsed_nonzero
  PASS  rcall_episodic_in_svgfs
  PASS  rcall_blocked_not_allowed
  PASS  rcall_blocked_no_output
  PASS  rcall_blocked_episodic_written

--- MCTSNode UCB1 ---
  PASS  ucb1_unvisited_inf
  PASS  ucb1_high_value_beats_low
  PASS  ucb1_no_parent_returns_zero

--- V2 MCTS expand_and_search ---
  PASS  mcts_returns_verified_cmd
  PASS  mcts_exhausted_returns_fallback

--- V2 bootstrap_rules idempotency ---
  PASS  v2_bootstrap_idempotent_rule_count
  PASS  v2_bootstrap_preserves_episodic

--- V2 execute_intent ---
  PASS  v2_execute_allowed
  PASS  v2_execute_output
  PASS  v2_execute_memory_id_int
  PASS  v2_execute_elapsed_nonzero
  PASS  v2_execute_blocked
  PASS  v2_execute_blocked_no_output
  PASS  v2_execute_blocked_episodic_written

--- EDR HyperKernel ---
  PASS  edr_mitre_rules_loaded
  PASS  edr_alert_added
  PASS  edr_status_total_alerts
  PASS  edr_status_svgfs_mitre

========================================
Results: 45 passed, 0 failed
```

### Running Agentic OS V2 (MCTS + NVSA)
```bash
python nvsa_os_v2.py
```

### Running Agentic EDR HyperKernel & Sensor Daemon
```bash
python edr_hyperkernel.py
python ebpf_sensor.py
```

---

## 📜 Historical Timeline of System 2 AI

```
Feb 2022            Jun 2023        Oct 2023        Jan 2024        Jan 2024
   │                   │               │               │               │
AlphaCode          Lean Dojo         LATS        AlphaGeometry   AlphaCodium
(DeepMind)         (Formal Proof)   (MCTS Agent)   (Neuro-Symbolic) (Flow Eng.)
```

* **AlphaCode (2022)**: Proved that brute-force sampling (1M candidates) + compiler verification beats zero-shot LLM reasoning.
* **Lean Dojo (2023)**: Connected LLMs to formal proof engines, eliminating mathematical hallucinations.
* **LATS (2023)**: Brought Monte Carlo Tree Search to general agent decision-making.
* **AlphaGeometry (2024)**: Combined neural heuristic guessing with deterministic algebraic deduction.
* **AlphaCodium (2024)**: Implemented iterative test-driven repair loops for software generation.

Distributed for the Google Antigravity and Agentic AI Research Community.

---

Copyright © 2026 Dan Park.
Released under the [Apache License 2.0](LICENSE).
Made with ❤️ in California.
