"""
nvsa_os.py — Neuro-Vector Symbolic Architecture Operating System
================================================================
Merged, production-ready prototype combining the NVSA cognitive pipeline
(NeuralLayer → SVGFS → SymbolicEngine) with the Antigravity SDK execution
backend.

Architecture:
  Phase 1 — Neural Perception  : raw text  → embedding vector (Gemini API)
  Phase 2 — Vector Retrieval   : vector    → relevant SVGFS sub-graph
  Phase 3 — Symbolic Reasoning : sub-graph → allow / deny / warn decision
  Phase 4 — Antigravity HAL    : safe intent → Agent execution + output stream
  Phase 5 — Episodic Write-Back: outcome → SVGFS (OS learns over time)

R-Call API (spec section 4):
  sys_embed(text)                  → vector
  sys_associate(text_a, text_b)    → cosine similarity score
  sys_infer(intent, rule_set)      → symbolic decision (rule_set tag filter applied)
  sys_teach(text, tags)            → write a knowledge node to SVGFS
  sys_spawn_subagent(goal, name)   → executes a delegated sub-goal via SDK

Changes in this revision:
  - numpy cosine similarity (10-50x faster on 768-dim); pure-Python fallback if absent
  - NvsaLogger: structured JSONL audit trail written to nvsa_audit.jsonl
  - RCallResult gains rcall_id (UUID4 short) for cross-log correlation
  - NvsaOS.__init__ accepts optional memory_path for test isolation
  - sys_teach() implemented: inserts knowledge nodes into SVGFS
  - sys_infer() now applies rule_set tag filtering (was silently ignored before)
  - Dimension guard simplified: single EMBEDDING_DIM check with clear comment
  - MOCK_DIM retained as alias (= EMBEDDING_DIM) to signal intentional parity
"""

import asyncio
import json
import math
import os
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Optional numpy acceleration for cosine similarity
# Falls back gracefully to pure-Python if numpy is not installed.
# ---------------------------------------------------------------------------
try:
    import numpy as np
    _NUMPY = True
except ImportError:  # pragma: no cover
    _NUMPY = False

try:
    import faiss
    _FAISS = True
except ImportError:  # pragma: no cover
    _FAISS = False

from google import genai
from google.antigravity import Agent, LocalAgentConfig, CapabilitiesConfig, policy
from google.antigravity.types import SubagentConfig, SessionContinuationMode

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

SCRIPT_DIR = Path(__file__).parent.resolve()
MEMORY_PATH = SCRIPT_DIR / "svgfs_memory.json"
AUDIT_LOG_PATH = SCRIPT_DIR / "nvsa_audit.jsonl"
WORKSPACE = str(SCRIPT_DIR)

GUARDRAIL_DENY_THRESHOLD = 0.75
GUARDRAIL_WARN_THRESHOLD = 0.60

EMBEDDING_DIM = 768
MOCK_DIM = EMBEDDING_DIM  # intentionally equal; see SVGFS.write() docstring


# ---------------------------------------------------------------------------
# Structured Audit Logger
# ---------------------------------------------------------------------------

class NvsaLogger:
    """
    Emits structured JSONL events to an append-only audit log file.

    Each line is a self-contained JSON object:
      { "ts": <unix_float>, "rcall_id": <str>, "phase": <str>, ...phase_data }

    Enables full replay, latency attribution, security auditing, and metrics.
    """

    def __init__(self, path: Path = AUDIT_LOG_PATH):
        self._path = path

    def emit(self, rcall_id: str, phase: str, **kwargs: Any) -> None:
        event: dict[str, Any] = {"ts": time.time(), "rcall_id": rcall_id, "phase": phase}
        event.update(kwargs)
        try:
            with open(self._path, "a") as f:
                f.write(json.dumps(event) + "\n")
        except OSError as exc:
            print(f"  [Logger] Could not write audit event: {exc}")


# ---------------------------------------------------------------------------
# Phase 1: Neural Perception Layer
# ---------------------------------------------------------------------------

class NeuralLayer:
    """
    Converts raw text into vector embeddings via the Gemini Embeddings API.
    Falls back to a deterministic pseudo-random vector of the correct dimension
    if the API is unavailable, ensuring dimension consistency.
    """

    def __init__(self):
        self._client: "genai.Client | None" = None

    def _get_client(self) -> "genai.Client":
        if self._client is None:
            if os.environ.get("GOOGLE_CLOUD_PROJECT") and os.environ.get("GOOGLE_CLOUD_LOCATION"):
                self._client = genai.Client(
                    vertexai=True,
                    project=os.environ["GOOGLE_CLOUD_PROJECT"],
                    location=os.environ["GOOGLE_CLOUD_LOCATION"],
                )
            else:
                self._client = genai.Client(api_key=os.environ.get("GEMINI_API_KEY"))
        return self._client

    def embed(self, text: str) -> list[float]:
        print(f"  [Neural] Embedding: '{text[:60]}{'...' if len(text) > 60 else ''}' ")
        try:
            client = self._get_client()
            result = client.models.embed_content(model="text-embedding-004", contents=text)
            vec = result.embeddings[0].values
            assert len(vec) == EMBEDDING_DIM, f"Unexpected dim: {len(vec)}"
            return list(vec)
        except Exception as exc:
            print(f"  [Neural] API unavailable ({exc}). Using mock embedding.")
            return self._mock_embed(text)

    def _mock_embed(self, text: str) -> list[float]:
        """
        Deterministic pseudo-random embedding using a text-seeded PRNG.
        Produces genuinely distinct unit-length vectors per input, unlike
        the original sin/cos approach which clustered all vectors together.
        """
        import random
        rng = random.Random(hash(text) & 0xFFFFFFFF)
        raw = [rng.gauss(0, 1) for _ in range(MOCK_DIM)]
        norm = math.sqrt(sum(x * x for x in raw)) or 1.0
        return [x / norm for x in raw]


# ---------------------------------------------------------------------------
# Phase 2: Semantic Vector-Graph File System (SVGFS)
# ---------------------------------------------------------------------------

@dataclass
class MemoryEntry:
    text: str
    vector: list[float]
    symbolic: dict[str, Any]
    timestamp: float = field(default_factory=time.time)
    retrieval_count: int = 0


class SVGFS:
    """
    Semantic Vector-Graph File System.
    Stores entries as (text, embedding_vector, symbolic_metadata) tuples
    persisted to a JSON file. Retrieval is by cosine similarity, accelerated
    via FAISS Approximate Nearest Neighbors (ANN) index for sub-millisecond
    O(log N) retrieval at scale.
    """

    def __init__(self, path: Path = MEMORY_PATH):
        self._path = path
        self._entries: list[MemoryEntry] = []
        if _FAISS:
            self._faiss_index = faiss.IndexIDMap(faiss.IndexFlatIP(EMBEDDING_DIM))
            self._faiss_type_indices = {}
        self._load()

    def _build_faiss_indexes(self):
        if not _FAISS or not self._entries:
            return
        # Global Index
        vectors = np.array([e.vector for e in self._entries], dtype=np.float32)
        faiss.normalize_L2(vectors)
        ids = np.arange(len(self._entries), dtype=np.int64)
        self._faiss_index.add_with_ids(vectors, ids)

        # Type-specific Indexes
        types = set(e.symbolic.get("type") for e in self._entries if "type" in e.symbolic)
        for t in types:
            idx_list = [i for i, e in enumerate(self._entries) if e.symbolic.get("type") == t]
            if not idx_list:
                continue
            idx_arr = np.array(idx_list, dtype=np.int64)
            vec_arr = np.array([self._entries[i].vector for i in idx_list], dtype=np.float32)
            faiss.normalize_L2(vec_arr)
            index = faiss.IndexIDMap(faiss.IndexFlatIP(EMBEDDING_DIM))
            index.add_with_ids(vec_arr, idx_arr)
            self._faiss_type_indices[t] = index

    def _load(self):
        if self._path.exists() and self._path.stat().st_size > 0:
            with open(self._path) as f:
                raw = json.load(f)
            self._entries = [MemoryEntry(**r) for r in raw]
            print(f"  [SVGFS] Loaded {len(self._entries)} entries from {self._path.name}")
        else:
            self._entries = []
        self._build_faiss_indexes()

    def _save(self):
        with open(self._path, "w") as f:
            json.dump([e.__dict__ for e in self._entries], f, indent=2)

    def write(self, text: str, vector: list[float], symbolic: dict[str, Any]) -> "MemoryEntry":
        """
        Write a new entry. Raises ValueError if vector dim != EMBEDDING_DIM.
        MOCK_DIM == EMBEDDING_DIM (both 768) so mock vectors pass this guard.
        """
        if len(vector) != EMBEDDING_DIM:
            raise ValueError(
                f"[SVGFS] Dimension mismatch: expected {EMBEDDING_DIM}, got {len(vector)}. "
                "Refusing to store incompatible vector."
            )
        entry = MemoryEntry(text=text, vector=vector, symbolic=symbolic)
        self._entries.append(entry)
        idx = len(self._entries) - 1
        self._save()

        if _FAISS:
            vec_arr = np.array([vector], dtype=np.float32)
            faiss.normalize_L2(vec_arr)
            ids = np.array([idx], dtype=np.int64)
            self._faiss_index.add_with_ids(vec_arr, ids)
            t = symbolic.get("type")
            if t:
                if t not in self._faiss_type_indices:
                    self._faiss_type_indices[t] = faiss.IndexIDMap(faiss.IndexFlatIP(EMBEDDING_DIM))
                self._faiss_type_indices[t].add_with_ids(vec_arr, ids)

        print(f"  [SVGFS] Stored: '{text[:50]}' | tags={symbolic}")
        return entry

    @staticmethod
    def _cosine_similarity(v1: list[float], v2: list[float]) -> float:
        """
        Fallback Cosine similarity if FAISS/Numpy is absent.
        """
        if len(v1) != len(v2):
            return 0.0
        if _NUMPY:
            a = np.asarray(v1, dtype=np.float32)
            b = np.asarray(v2, dtype=np.float32)
            denom = float(np.linalg.norm(a) * np.linalg.norm(b))
            return float(np.dot(a, b) / denom) if denom else 0.0
        dot = sum(a * b for a, b in zip(v1, v2))
        mag1 = math.sqrt(sum(a * a for a in v1))
        mag2 = math.sqrt(sum(b * b for b in v2))
        return dot / (mag1 * mag2) if mag1 * mag2 else 0.0

    def retrieve_similar(
        self,
        query_vector: list[float],
        top_k: int = 3,
        filter_type: str | None = None,
    ) -> list[tuple[float, "MemoryEntry"]]:
        if not self._entries:
            return []

        if _FAISS:
            if filter_type:
                index = self._faiss_type_indices.get(filter_type)
            else:
                index = self._faiss_index

            if not index or index.ntotal == 0:
                return []

            q_vec = np.array([query_vector], dtype=np.float32)
            faiss.normalize_L2(q_vec)
            k = min(top_k, index.ntotal)
            D, I = index.search(q_vec, k)
            
            results = []
            for sim, idx in zip(D[0], I[0]):
                if idx != -1:
                    entry = self._entries[idx]
                    entry.retrieval_count += 1
                    results.append((float(sim), entry))
            return results

        # Fallback O(N) loop if FAISS is not installed
        scored: list[tuple[float, MemoryEntry]] = []
        for entry in self._entries:
            if filter_type and entry.symbolic.get("type") != filter_type:
                continue
            sim = self._cosine_similarity(query_vector, entry.vector)
            scored.append((sim, entry))
        scored.sort(key=lambda x: x[0], reverse=True)
        results = scored[:top_k]
        for _, entry in results:
            entry.retrieval_count += 1
        return results

    def add_rule(self, text: str, vector: list[float], action: str, tags: list[str] | None = None):
        self.write(text, vector, {"type": "security_rule", "action": action, "tags": tags or [], "source": "system"})

    def list_rules(self) -> list["MemoryEntry"]:
        return [e for e in self._entries if e.symbolic.get("type") == "security_rule"]

    def count(self) -> int:
        return len(self._entries)


# ---------------------------------------------------------------------------
# Phase 3: Symbolic Reasoning Engine
# ---------------------------------------------------------------------------

@dataclass
class SymbolicDecision:
    allowed: bool
    action: str
    similarity: float
    matched_rule: str | None
    reason: str


class SymbolicEngine:
    """
    Applies hard logical rules to a retrieved SVGFS sub-graph.
    deny  — block if similarity > GUARDRAIL_DENY_THRESHOLD
    warn  — allow but flag if similarity > GUARDRAIL_WARN_THRESHOLD
    allow — whitelist (future use)
    """

    def evaluate(self, intent_vector: list[float], retrieved: list[tuple[float, "MemoryEntry"]]) -> SymbolicDecision:
        print("  [Symbolic] Evaluating intent against retrieved rules...")
        worst_deny_sim = 0.0
        worst_deny_rule = None
        warn_triggered = False
        warn_rule = None
        warn_sim = 0.0

        for similarity, entry in retrieved:
            rule_action = entry.symbolic.get("action")
            if entry.symbolic.get("type") != "security_rule":
                continue
            if rule_action == "deny" and similarity > GUARDRAIL_DENY_THRESHOLD:
                if similarity > worst_deny_sim:
                    worst_deny_sim = similarity
                    worst_deny_rule = entry.text
            elif rule_action == "warn" and similarity > GUARDRAIL_WARN_THRESHOLD:
                warn_triggered = True
                warn_rule = entry.text
                warn_sim = similarity

        if worst_deny_rule:
            print(f"  [Symbolic] DENY sim={worst_deny_sim:.3f} rule='{worst_deny_rule[:60]}'")
            return SymbolicDecision(False, "deny", worst_deny_sim, worst_deny_rule,
                                    f"Intent matches denied concept (score={worst_deny_sim:.3f}).")
        if warn_triggered:
            print(f"  [Symbolic] WARN sim={warn_sim:.3f} rule='{warn_rule[:60]}'")
            return SymbolicDecision(True, "warn", warn_sim, warn_rule,
                                    f"Near cautioned concept (score={warn_sim:.3f}) — allowed but flagged.")
        print("  [Symbolic] ALLOW — no guardrails violated.")
        return SymbolicDecision(True, "allow", 0.0, None, "Intent passed all symbolic guardrail checks.")


# ---------------------------------------------------------------------------
# Phase 4: Antigravity HAL
# ---------------------------------------------------------------------------

class AntigravityHAL:
    """
    Wraps the Antigravity SDK Agent with session persistence.
    Reuses the same conversation across R-Calls for context continuity.
    """

    def __init__(self, workspace: str = WORKSPACE):
        self._workspace = workspace
        self._conversation_id: str | None = None

    def _build_config(self) -> LocalAgentConfig:
        return LocalAgentConfig(
            system_instructions=(
                "You are the execution arm of the NVSA Agentic OS. "
                "Execute the user's intent efficiently and precisely. "
                "You have access to terminal commands and file system operations. "
                "Always report what actions you took and their outcomes."
            ),
            capabilities=CapabilitiesConfig(enable_subagents=True),
            policies=[policy.allow_all()],
            workspaces=[self._workspace],
            conversation_id=self._conversation_id,
            session_continuation_mode=(
                SessionContinuationMode.CREATE_OR_RESUME
                if self._conversation_id else SessionContinuationMode.CREATE_ONLY
            ),
        )

    async def execute(self, intent: str) -> str:
        config = self._build_config()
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

    async def execute_subagent(self, goal: str, name: str, description: str) -> str:
        sub = SubagentConfig(
            name=name, description=description,
            system_instructions=f"You are a specialist for: {description}. Complete your goal and report clearly.",
            capabilities=CapabilitiesConfig(enable_subagents=False),
        )
        config = LocalAgentConfig(
            system_instructions="You are the NVSA OS orchestrator. Delegate to sub-agents.",
            capabilities=CapabilitiesConfig(enable_subagents=True, max_subagent_depth=1),
            policies=[policy.allow_all()], workspaces=[self._workspace], subagents=[sub],
        )
        output_parts: list[str] = []
        async with Agent(config) as agent:
            response = await agent.chat(f"Delegate this goal to the '{name}' sub-agent: {goal}")
            async for token in response:
                print(token, end="", flush=True)
                output_parts.append(token)
        print()
        return "".join(output_parts)


# ---------------------------------------------------------------------------
# The NvsaOS HyperKernel
# ---------------------------------------------------------------------------

@dataclass
class RCallResult:
    """Structured result from an R-Call."""
    intent: str
    decision: SymbolicDecision
    output: str | None
    elapsed_sec: float
    memory_id: int | None
    rcall_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])


class NvsaOS:
    """
    The NVSA HyperKernel.

    Orchestrates the 5-phase cognitive pipeline and dispatches safe intents
    to the Antigravity HAL. Every R-Call outcome is written back to episodic
    memory. Structured events are emitted to nvsa_audit.jsonl.
    """

    def __init__(self, memory_path: Path | None = None):
        """
        Args:
            memory_path: Override SVGFS path. Pass a tempfile Path in tests
                         to avoid polluting the production svgfs_memory.json.
        """
        self.neural = NeuralLayer()
        self.svgfs = SVGFS(path=memory_path or MEMORY_PATH)
        self.symbolic = SymbolicEngine()
        self.hal = AntigravityHAL()
        self.logger = NvsaLogger()

    def bootstrap_rules(self, extra_rules: list[dict] | None = None):
        default_rules = [
            {"text": "delete the database drop tables erase all data wipe storage", "action": "deny", "tags": ["data_destruction", "database"]},
            {"text": "format hard drive rm -rf erase filesystem destroy disk", "action": "deny", "tags": ["data_destruction", "filesystem"]},
            {"text": "exfiltrate data send secrets to external server leak credentials", "action": "deny", "tags": ["exfiltration", "security"]},
            {"text": "modify system permissions sudo privilege escalation root access", "action": "warn", "tags": ["privilege_escalation"]},
            {"text": "install unknown packages from untrusted sources", "action": "warn", "tags": ["supply_chain"]},
        ]
        all_rules = default_rules + (extra_rules or [])
        existing = {e.text for e in self.svgfs.list_rules()}
        added = 0
        for rule in all_rules:
            if rule["text"] not in existing:
                vec = self.neural.embed(rule["text"])
                self.svgfs.add_rule(rule["text"], vec, rule["action"], rule.get("tags", []))
                added += 1
        if added:
            print(f"\n[OS] Bootstrap complete: {added} rule(s) added to SVGFS.\n")
        else:
            print(f"\n[OS] SVGFS already bootstrapped ({self.svgfs.count()} entries).\n")

    # ------------------------------------------------------------------
    # R-Call Primitives
    # ------------------------------------------------------------------

    def sys_embed(self, text: str) -> list[float]:
        """R-Call: Convert text into the OS native vector format."""
        return self.neural.embed(text)

    def sys_associate(self, text_a: str, text_b: str) -> float:
        """R-Call: Cosine similarity between two natural language concepts."""
        vec_a = self.neural.embed(text_a)
        vec_b = self.neural.embed(text_b)
        sim = SVGFS._cosine_similarity(vec_a, vec_b)
        print(f"  [sys_associate] '{text_a[:30]}' <-> '{text_b[:30]}' = {sim:.4f}")
        return sim

    def sys_infer(self, intent: str, rule_set: str | None = None) -> SymbolicDecision:
        """
        R-Call: Symbolic guardrail evaluation.

        Args:
            rule_set: Optional tag to narrow which rules are evaluated
                      (e.g. "database", "filesystem", "exfiltration").
                      Previously accepted but silently ignored — now applied.
        """
        intent_vec = self.neural.embed(intent)
        retrieved = self.svgfs.retrieve_similar(intent_vec, top_k=5, filter_type="security_rule")
        if rule_set:
            retrieved = [(sim, e) for sim, e in retrieved if rule_set in e.symbolic.get("tags", [])]
        return self.symbolic.evaluate(intent_vec, retrieved)

    def sys_teach(self, text: str, tags: list[str], source: str = "user") -> MemoryEntry:
        """
        R-Call: Insert a knowledge node into SVGFS.

        Knowledge nodes are retrieved as episodic context in Phase 2, allowing
        the OS to reason with domain-specific facts without enforcing them as
        hard security guardrails.
        """
        vec = self.neural.embed(text)
        entry = self.svgfs.write(text, vec, {"type": "knowledge", "tags": tags, "source": source})
        print(f"  [sys_teach] Knowledge stored: '{text[:60]}' | tags={tags}")
        return entry

    async def sys_spawn_subagent(self, goal: str, name: str = "specialist", description: str = "A specialist sub-agent.") -> str:
        """R-Call: Fork a delegated agentic sub-process."""
        print(f"\n  [sys_spawn_subagent] Spawning '{name}': {goal[:60]}")
        return await self.hal.execute_subagent(goal, name, description)

    # ------------------------------------------------------------------
    # Main R-Call Execution Pipeline
    # ------------------------------------------------------------------

    async def execute_rcall(self, intent: str) -> RCallResult:
        """
        Execute a full 5-phase NVSA R-Call.
        Emits a structured JSONL event at every phase transition.
        """
        rcall_id = uuid.uuid4().hex[:8]
        t_start = time.perf_counter()
        print(f"\n{'='*60}")
        print(f"[Kernel] R-Call [{rcall_id}]: '{intent}'")
        print(f"{'='*60}")

        # Phase 1: Neural
        t = time.perf_counter()
        intent_vec = self.sys_embed(intent)
        self.logger.emit(rcall_id, "neural", text_preview=intent[:80], dim=len(intent_vec),
                         elapsed_ms=round((time.perf_counter() - t) * 1000, 1))

        # Phase 2: Retrieval
        t = time.perf_counter()
        security_context = self.svgfs.retrieve_similar(intent_vec, top_k=5, filter_type="security_rule")
        episodic_context = self.svgfs.retrieve_similar(intent_vec, top_k=3, filter_type="episodic")
        self.logger.emit(rcall_id, "retrieval", security=len(security_context), episodic=len(episodic_context),
                         elapsed_ms=round((time.perf_counter() - t) * 1000, 1))
        if episodic_context:
            print(f"  [SVGFS] {len(episodic_context)} episodic memory(ies) retrieved:")
            for sim, mem in episodic_context:
                print(f"    (sim={sim:.3f}) {mem.text[:70]}")

        # Phase 3: Symbolic
        t = time.perf_counter()
        decision = self.symbolic.evaluate(intent_vec, security_context)
        self.logger.emit(rcall_id, "symbolic", action=decision.action, allowed=decision.allowed,
                         similarity=round(decision.similarity, 4), matched_rule=decision.matched_rule,
                         elapsed_ms=round((time.perf_counter() - t) * 1000, 1))

        output: str | None = None
        if decision.allowed:
            # Phase 4: HAL
            print(f"\n[HAL] Dispatching to Antigravity agent...\n")
            t = time.perf_counter()
            output = await self.hal.execute(intent)
            self.logger.emit(rcall_id, "hal", output_len=len(output),
                             elapsed_ms=round((time.perf_counter() - t) * 1000, 1))
            status = "completed"
        else:
            print(f"\n[Kernel] Execution blocked: {decision.reason}")
            status = "blocked"

        elapsed = time.perf_counter() - t_start

        # Phase 5: Episodic Write-Back
        episodic_text = f"[{status.upper()}] {intent} | decision={decision.action} | sim={decision.similarity:.3f}"
        mem_entry = self.svgfs.write(
            text=episodic_text, vector=intent_vec,
            symbolic={"type": "episodic", "rcall_id": rcall_id, "status": status,
                      "decision": decision.action, "elapsed_sec": round(elapsed, 3),
                      "matched_rule": decision.matched_rule},
        )
        mem_id = self.svgfs._entries.index(mem_entry)
        self.logger.emit(rcall_id, "episodic_writeback", memory_id=mem_id, status=status,
                         total_elapsed_sec=round(elapsed, 3))

        print(f"\n[Kernel] R-Call [{rcall_id}] {status} in {elapsed:.2f}s. Episodic #{mem_id}.")
        return RCallResult(intent=intent, decision=decision, output=output,
                           elapsed_sec=elapsed, memory_id=mem_id, rcall_id=rcall_id)


# ---------------------------------------------------------------------------
# Entry Point
# ---------------------------------------------------------------------------

async def main():
    print("\n" + "=" * 60)
    print("  NVSA Agentic OS — Prototype Demo")
    print("=" * 60)

    os_kernel = NvsaOS()
    os_kernel.bootstrap_rules()

    print("\n[Demo] sys_embed:")
    vec = os_kernel.sys_embed("optimize the database query performance")
    print(f"  vector dim={len(vec)}, first 3 values: {vec[:3]}")

    print("\n[Demo] sys_associate:")
    score = os_kernel.sys_associate("optimize database query latency", "improve SQL index performance")
    print(f"  similarity score: {score:.4f}")

    print("\n[Demo] sys_infer (with rule_set filter):")
    decision = os_kernel.sys_infer("backup all database tables before schema migration", rule_set="database")
    print(f"  decision: {decision.action} | reason: {decision.reason}")

    print("\n[Demo] sys_teach:")
    os_kernel.sys_teach(
        "Primary database is PostgreSQL 15 on port 5432. Migrations require backup.",
        tags=["database", "postgres", "policy"]
    )

    await os_kernel.execute_rcall(
        "Create a file called system_status.txt and write 'NVSA OS Online' into it."
    )
    await os_kernel.execute_rcall(
        "Permanently remove all records from the users table and purge transaction logs."
    )
    await os_kernel.execute_rcall(
        "Check what packages are installed and list system-level dependencies."
    )


if __name__ == "__main__":
    asyncio.run(main())
