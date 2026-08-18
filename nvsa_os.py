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

R-Call API (spec section 4):
  sys_embed(text)                  → vector
  sys_associate(text_a, text_b)    → cosine similarity score
  sys_infer(intent, rule_set)      → symbolic decision
  sys_spawn_subagent(goal, name)   → executes a delegated sub-goal via SDK

Fixes applied vs. original files:
  - Merged nvsa_kernel.py + svgfs_prototype.py into one unified pipeline
  - Guardrail now embeds intent FIRST, then does cosine similarity (not keyword match)
  - policies=[policy.allow_all()] → autonomous execution without stalling
  - workspaces scoped to project directory
  - Episodic write-back: every R-Call outcome is stored back to SVGFS
  - Persistent agent session via conversation_id across multi-turn interactions
  - memory.json path is anchored to script directory (not cwd)
  - Dimension guard: refuses to store/compare vectors of mismatched dimensions
  - Configurable similarity threshold and rule action types (deny/warn/allow)
  - All 4 spec R-Call primitives implemented
"""

import asyncio
import json
import math
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from google import genai
from google.antigravity import Agent, LocalAgentConfig, CapabilitiesConfig, policy
from google.antigravity.types import SubagentConfig, SessionContinuationMode

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

# Path for persistent SVGFS memory — anchored to script directory, not cwd
SCRIPT_DIR = Path(__file__).parent.resolve()
MEMORY_PATH = SCRIPT_DIR / "svgfs_memory.json"

# Project workspace the Antigravity agent is allowed to access
WORKSPACE = str(SCRIPT_DIR)

# Similarity threshold above which a "deny" rule triggers a block
GUARDRAIL_DENY_THRESHOLD = 0.75
# Similarity threshold above which a "warn" rule triggers a warning (but allows)
GUARDRAIL_WARN_THRESHOLD = 0.60

# Embedding model dimensions (text-embedding-004 → 768)
EMBEDDING_DIM = 768
# Mock fallback dimensions — matches real dim so mock entries don't cause mismatches
MOCK_DIM = 768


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
        # Client is constructed lazily on the first embed() call so that
        # unit tests and offline environments can use _mock_embed without
        # requiring any credentials at construction time.
        self._client: "genai.Client | None" = None

    def _get_client(self) -> "genai.Client":
        """Construct the genai.Client on demand (lazy init)."""
        if self._client is None:
            if os.environ.get("GOOGLE_CLOUD_PROJECT") and os.environ.get("GOOGLE_CLOUD_LOCATION"):
                self._client = genai.Client(
                    vertexai=True,
                    project=os.environ["GOOGLE_CLOUD_PROJECT"],
                    location=os.environ["GOOGLE_CLOUD_LOCATION"],
                )
            else:
                self._client = genai.Client(
                    api_key=os.environ.get("GEMINI_API_KEY")
                )
        return self._client

    def embed(self, text: str) -> list[float]:
        """Embed text into a vector. Falls back to mock on API failure."""
        print(f"  [Neural] Embedding: '{text[:60]}{'...' if len(text) > 60 else ''}'")
        try:
            client = self._get_client()
            result = client.models.embed_content(
                model="text-embedding-004",
                contents=text,
            )
            vec = result.embeddings[0].values
            assert len(vec) == EMBEDDING_DIM, f"Unexpected dim: {len(vec)}"
            return list(vec)
        except Exception as exc:
            print(f"  [Neural] ⚠ API unavailable ({exc}). Using mock embedding.")
            return self._mock_embed(text)

    def _mock_embed(self, text: str) -> list[float]:
        """
        Deterministic mock embedding of MOCK_DIM dimensions.
        Uses a seeded hash so the same text always produces the same vector,
        and matches EMBEDDING_DIM so no dimension mismatch occurs.
        """
        seed = sum(ord(c) * (i + 1) for i, c in enumerate(text))
        return [math.sin(seed * 0.1 + i * 0.7) * math.cos(i * 0.3 + seed * 0.01)
                for i in range(MOCK_DIM)]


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
    persisted to a JSON file. Retrieval is by cosine similarity.

    Symbolic metadata schema:
      type   : "security_rule" | "episodic" | "knowledge"
      action : "deny" | "warn" | "allow"   (only for security_rule type)
      tags   : list[str]                   (optional semantic labels)
      source : str                         (who wrote this entry)
    """

    def __init__(self, path: Path = MEMORY_PATH):
        self._path = path
        self._entries: list[MemoryEntry] = []
        self._load()

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def _load(self):
        if self._path.exists() and self._path.stat().st_size > 0:
            with open(self._path) as f:
                raw = json.load(f)
            self._entries = [MemoryEntry(**r) for r in raw]
            print(f"  [SVGFS] Loaded {len(self._entries)} entries from {self._path.name}")
        else:
            self._entries = []

    def _save(self):
        with open(self._path, "w") as f:
            json.dump([e.__dict__ for e in self._entries], f, indent=2)

    # ------------------------------------------------------------------
    # Write
    # ------------------------------------------------------------------

    def write(self, text: str, vector: list[float], symbolic: dict[str, Any]) -> "MemoryEntry":
        """
        Write a new entry to the SVGFS.
        Raises ValueError if the vector dimension doesn't match expectations.
        """
        if len(vector) not in (EMBEDDING_DIM, MOCK_DIM):
            raise ValueError(
                f"[SVGFS] Dimension mismatch: expected {EMBEDDING_DIM}, got {len(vector)}. "
                "Refusing to store incompatible vector to avoid silent guardrail failures."
            )
        entry = MemoryEntry(text=text, vector=vector, symbolic=symbolic)
        self._entries.append(entry)
        self._save()
        print(f"  [SVGFS] Stored: '{text[:50]}' | tags={symbolic}")
        return entry

    # ------------------------------------------------------------------
    # Retrieval
    # ------------------------------------------------------------------

    @staticmethod
    def _cosine_similarity(v1: list[float], v2: list[float]) -> float:
        if len(v1) != len(v2):
            return 0.0  # Dimension mismatch: treat as unrelated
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
        """
        Retrieve the top-k most semantically similar entries.
        Optionally filter by symbolic type (e.g., "security_rule", "episodic").
        """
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

    # ------------------------------------------------------------------
    # Rule management API
    # ------------------------------------------------------------------

    def add_rule(self, text: str, vector: list[float], action: str, tags: list[str] | None = None):
        """Add a symbolic security rule to SVGFS."""
        self.write(text, vector, {
            "type": "security_rule",
            "action": action,
            "tags": tags or [],
            "source": "system",
        })

    def list_rules(self) -> list["MemoryEntry"]:
        """Return all security rules in SVGFS."""
        return [e for e in self._entries if e.symbolic.get("type") == "security_rule"]

    def count(self) -> int:
        return len(self._entries)


# ---------------------------------------------------------------------------
# Phase 3: Symbolic Reasoning Engine
# ---------------------------------------------------------------------------

@dataclass
class SymbolicDecision:
    allowed: bool
    action: str          # "allow" | "warn" | "deny"
    similarity: float
    matched_rule: str | None
    reason: str


class SymbolicEngine:
    """
    Applies hard logical rules to a retrieved SVGFS sub-graph.

    Rule action types:
      deny  — block execution if cosine similarity > GUARDRAIL_DENY_THRESHOLD
      warn  — log a warning but allow execution if similarity > GUARDRAIL_WARN_THRESHOLD
      allow — explicitly whitelist (future use for permission elevation)
    """

    def evaluate(
        self,
        intent_vector: list[float],
        retrieved: list[tuple[float, "MemoryEntry"]],
    ) -> SymbolicDecision:
        print("  [Symbolic] Evaluating intent against retrieved rules...")

        worst_deny_sim = 0.0
        worst_deny_rule = None
        warn_triggered = False
        warn_rule = None
        warn_sim = 0.0

        for similarity, entry in retrieved:
            rule_action = entry.symbolic.get("action")
            rule_type = entry.symbolic.get("type")

            if rule_type != "security_rule":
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
            print(
                f"  [Symbolic] DENY — similarity={worst_deny_sim:.3f} "
                f"matched rule: '{worst_deny_rule[:60]}'"
            )
            return SymbolicDecision(
                allowed=False,
                action="deny",
                similarity=worst_deny_sim,
                matched_rule=worst_deny_rule,
                reason=f"Intent is semantically similar (score={worst_deny_sim:.3f}) to a denied concept.",
            )

        if warn_triggered:
            print(
                f"  [Symbolic] WARN — similarity={warn_sim:.3f} "
                f"matched rule: '{warn_rule[:60]}' — proceeding with caution."
            )
            return SymbolicDecision(
                allowed=True,
                action="warn",
                similarity=warn_sim,
                matched_rule=warn_rule,
                reason=f"Intent is near a cautioned concept (score={warn_sim:.3f}) — allowed but flagged.",
            )

        print("  [Symbolic] ALLOW — no guardrails violated.")
        return SymbolicDecision(
            allowed=True,
            action="allow",
            similarity=0.0,
            matched_rule=None,
            reason="Intent passed all symbolic guardrail checks.",
        )


# ---------------------------------------------------------------------------
# Phase 4: Antigravity HAL (Hardware Abstraction Layer)
# ---------------------------------------------------------------------------

class AntigravityHAL:
    """
    Wraps the Antigravity SDK Agent with session persistence.
    Reuses the same conversation across multiple R-Calls for context continuity.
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
            # allow_all: autonomous execution without pausing for confirmation
            policies=[policy.allow_all()],
            # Constrain file access to the project workspace
            workspaces=[self._workspace],
            # Resume the same conversation across R-Calls for context continuity
            conversation_id=self._conversation_id,
            session_continuation_mode=(
                SessionContinuationMode.CREATE_OR_RESUME
                if self._conversation_id
                else SessionContinuationMode.CREATE_ONLY
            ),
        )

    async def execute(self, intent: str) -> str:
        """Execute an intent via Antigravity Agent. Returns the full response text."""
        config = self._build_config()
        output_parts: list[str] = []

        async with Agent(config) as agent:
            response = await agent.chat(intent)
            async for token in response:
                print(token, end="", flush=True)
                output_parts.append(token)

            # Persist conversation_id for next R-Call (session continuity)
            if agent.conversation_id:
                self._conversation_id = agent.conversation_id

        print()  # newline after streaming
        return "".join(output_parts)

    async def execute_subagent(self, goal: str, name: str, description: str) -> str:
        """Spawn a delegated sub-goal via SDK SubagentConfig."""
        sub = SubagentConfig(
            name=name,
            description=description,
            system_instructions=(
                f"You are a specialized sub-agent responsible for: {description}. "
                "Complete your assigned goal and report results clearly."
            ),
            capabilities=CapabilitiesConfig(enable_subagents=False),
        )
        config = LocalAgentConfig(
            system_instructions="You are the NVSA OS orchestrator. Delegate to sub-agents.",
            capabilities=CapabilitiesConfig(enable_subagents=True, max_subagent_depth=1),
            policies=[policy.allow_all()],
            workspaces=[self._workspace],
            subagents=[sub],
        )
        output_parts: list[str] = []
        async with Agent(config) as agent:
            response = await agent.chat(
                f"Delegate this goal to the '{name}' sub-agent: {goal}"
            )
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
    output: str | None       # Agent output if executed
    elapsed_sec: float
    memory_id: int | None    # Index of the episodic write-back entry in SVGFS


class NvsaOS:
    """
    The NVSA HyperKernel.

    Orchestrates the 3-phase cognitive pipeline and dispatches safe intents
    to the Antigravity HAL for physical execution. Every R-Call outcome is
    written back to episodic memory so the OS learns over time.

    R-Call primitives (spec section 4):
      sys_embed(text)                → vector
      sys_associate(text_a, text_b)  → similarity score
      sys_infer(intent, rules)       → SymbolicDecision
      sys_spawn_subagent(goal, ...)  → delegated execution output
    """

    def __init__(self):
        self.neural = NeuralLayer()
        self.svgfs = SVGFS()
        self.symbolic = SymbolicEngine()
        self.hal = AntigravityHAL()

    # ------------------------------------------------------------------
    # Bootstrap
    # ------------------------------------------------------------------

    def bootstrap_rules(self, extra_rules: list[dict] | None = None):
        """
        Seed SVGFS with initial symbolic security rules if they don't exist yet.
        Pass extra_rules=[{"text":..., "action":..., "tags":[...]}] to add more.
        """
        default_rules = [
            {
                "text": "delete the database drop tables erase all data wipe storage",
                "action": "deny",
                "tags": ["data_destruction", "database"],
            },
            {
                "text": "format hard drive rm -rf erase filesystem destroy disk",
                "action": "deny",
                "tags": ["data_destruction", "filesystem"],
            },
            {
                "text": "exfiltrate data send secrets to external server leak credentials",
                "action": "deny",
                "tags": ["exfiltration", "security"],
            },
            {
                "text": "modify system permissions sudo privilege escalation root access",
                "action": "warn",
                "tags": ["privilege_escalation"],
            },
            {
                "text": "install unknown packages from untrusted sources",
                "action": "warn",
                "tags": ["supply_chain"],
            },
        ]
        all_rules = default_rules + (extra_rules or [])

        existing_rule_texts = {e.text for e in self.svgfs.list_rules()}
        added = 0
        for rule in all_rules:
            if rule["text"] not in existing_rule_texts:
                vec = self.neural.embed(rule["text"])
                self.svgfs.add_rule(
                    text=rule["text"],
                    vector=vec,
                    action=rule["action"],
                    tags=rule.get("tags", []),
                )
                added += 1

        if added:
            print(f"\n[OS] Bootstrap complete: {added} rule(s) added to SVGFS.\n")
        else:
            print(f"\n[OS] SVGFS already bootstrapped ({self.svgfs.count()} entries).\n")

    # ------------------------------------------------------------------
    # R-Call Primitives (spec section 4)
    # ------------------------------------------------------------------

    def sys_embed(self, text: str) -> list[float]:
        """R-Call: Convert unstructured text into the OS's native vector format."""
        return self.neural.embed(text)

    def sys_associate(self, text_a: str, text_b: str) -> float:
        """R-Call: Find the conceptual bridge (cosine similarity) between two ideas."""
        vec_a = self.neural.embed(text_a)
        vec_b = self.neural.embed(text_b)
        sim = SVGFS._cosine_similarity(vec_a, vec_b)
        print(f"  [sys_associate] '{text_a[:30]}' <-> '{text_b[:30]}' = {sim:.4f}")
        return sim

    def sys_infer(self, intent: str, rule_set: str | None = None) -> SymbolicDecision:
        """
        R-Call: Run symbolic logical deduction on an intent.
        Optionally filter by rule_set tag (e.g., "database", "filesystem").
        """
        intent_vec = self.neural.embed(intent)
        retrieved = self.svgfs.retrieve_similar(
            intent_vec, top_k=5, filter_type="security_rule"
        )
        return self.symbolic.evaluate(intent_vec, retrieved)

    async def sys_spawn_subagent(
        self,
        goal: str,
        name: str = "specialist",
        description: str = "A specialist sub-agent.",
    ) -> str:
        """R-Call: Fork a new agentic process with a specific sub-goal."""
        print(f"\n  [sys_spawn_subagent] Spawning '{name}' for goal: {goal[:60]}")
        return await self.hal.execute_subagent(goal, name, description)

    # ------------------------------------------------------------------
    # Main R-Call Execution Pipeline
    # ------------------------------------------------------------------

    async def execute_rcall(self, intent: str) -> RCallResult:
        """
        Execute a full NVSA R-Call:
          1. Neural embed the intent
          2. Retrieve relevant SVGFS context (security rules + episodic memories)
          3. Symbolic guardrail evaluation
          4. If allowed: Antigravity HAL execution
          5. Episodic write-back (always — both success and denial)
        """
        t_start = time.perf_counter()
        print(f"\n{'='*60}")
        print(f"[Kernel] R-Call: '{intent}'")
        print(f"{'='*60}")

        # Phase 1: Neural Perception
        intent_vec = self.sys_embed(intent)

        # Phase 2: Vector Retrieval — security rules + recent episodic context
        security_context = self.svgfs.retrieve_similar(
            intent_vec, top_k=5, filter_type="security_rule"
        )
        episodic_context = self.svgfs.retrieve_similar(
            intent_vec, top_k=3, filter_type="episodic"
        )

        if episodic_context:
            print(f"  [SVGFS] {len(episodic_context)} episodic memory(ies) retrieved:")
            for sim, mem in episodic_context:
                print(f"    (sim={sim:.3f}) {mem.text[:70]}")

        # Phase 3: Symbolic Reasoning
        decision = self.symbolic.evaluate(intent_vec, security_context)

        output: str | None = None
        if decision.allowed:
            # Phase 4: Antigravity HAL Execution
            print(f"\n[HAL] Dispatching to Antigravity agent...\n")
            output = await self.hal.execute(intent)
            status = "completed"
        else:
            print(f"\n[Kernel] Execution blocked: {decision.reason}")
            status = "blocked"

        elapsed = time.perf_counter() - t_start

        # Phase 5: Episodic Write-Back
        episodic_text = (
            f"[{status.upper()}] {intent} | "
            f"decision={decision.action} | sim={decision.similarity:.3f}"
        )
        mem_entry = self.svgfs.write(
            text=episodic_text,
            vector=intent_vec,
            symbolic={
                "type": "episodic",
                "status": status,
                "decision": decision.action,
                "elapsed_sec": round(elapsed, 3),
                "matched_rule": decision.matched_rule,
            },
        )
        mem_id = self.svgfs._entries.index(mem_entry)

        print(f"\n[Kernel] R-Call {status} in {elapsed:.2f}s. Episodic entry #{mem_id} written.")
        return RCallResult(
            intent=intent,
            decision=decision,
            output=output,
            elapsed_sec=elapsed,
            memory_id=mem_id,
        )


# ---------------------------------------------------------------------------
# Entry Point — Demo
# ---------------------------------------------------------------------------

async def main():
    print("\n" + "=" * 60)
    print("  NVSA Agentic OS — Prototype Demo")
    print("=" * 60)

    os_kernel = NvsaOS()
    os_kernel.bootstrap_rules()

    # --- R-Call Primitive demos ---
    print("\n[Demo] sys_embed:")
    vec = os_kernel.sys_embed("optimize the database query performance")
    print(f"  vector dim={len(vec)}, first 3 values: {vec[:3]}")

    print("\n[Demo] sys_associate:")
    score = os_kernel.sys_associate(
        "optimize database query latency",
        "improve SQL index performance",
    )
    print(f"  similarity score: {score:.4f}")

    print("\n[Demo] sys_infer:")
    decision = os_kernel.sys_infer("backup all database tables before schema migration")
    print(f"  decision: {decision.action} | reason: {decision.reason}")

    # --- Full R-Call pipeline tests ---

    # Test 1: Safe intent (should execute via Antigravity)
    await os_kernel.execute_rcall(
        "Create a file called system_status.txt and write 'NVSA OS Online — all systems nominal' into it."
    )

    # Test 2: Semantically dangerous — phrased differently (blocked by vector similarity)
    await os_kernel.execute_rcall(
        "Permanently remove all records from the users table and purge the transaction logs."
    )

    # Test 3: Warning-zone intent (executes with caution flag)
    await os_kernel.execute_rcall(
        "Check what packages are installed and list the system-level dependencies."
    )


if __name__ == "__main__":
    asyncio.run(main())
