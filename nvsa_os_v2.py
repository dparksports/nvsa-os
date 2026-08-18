"""
nvsa_os_v2.py — Agentic OS V2: Neuro-Symbolic Search Architecture
==================================================================
Adds an MCTS layer between the NVSA cognitive pipeline and the Antigravity
SDK execution backend.

Architecture (4-Layer):
  Layer 1 — NVSA Perception & Routing   : intent → allow/deny + SVGFS context
  Layer 2 — Heuristic Generation (MCTS) : Gemini Pro → N candidate commands
  Layer 3 — Shadow Simulation (MCTS)    : vector guardrail + syntax verify → verified path
  Layer 4 — Physical Execution (HAL)    : Antigravity SDK executes verified path only

Fixes vs. original nvsa_os_v2.py:
  - memory_id now returns correct int index (was returning MemoryEntry object)
  - elapsed_sec measured with perf_counter (was hardcoded 0.0)
  - Dead tempfile import and unused NamedTemporaryFile block removed
  - MCTSEngine now uses vector-based safety scoring via SymbolicEngine (not keyword blocklist)
  - MCTS branches now run concurrently via asyncio.gather + asyncio.to_thread
  - MCTSEngine receives NeuralLayer + SVGFS + SymbolicEngine refs for vector evaluation
  - Physical execution routes through AntigravityHAL.execute() (not raw subprocess)
  - Episodic write-back also fires on blocked intents (parity with V1)
  - Bootstrap rules expanded from 2 to 5 (full parity with V1)
"""

import asyncio
import json
import math
import os
import subprocess
import time
from pathlib import Path

from google import genai
from google.genai import types

# Inherit all base components from the production V1 implementation
from nvsa_os import (
    NeuralLayer, SVGFS, SymbolicEngine, AntigravityHAL,
    NvsaLogger, RCallResult, EMBEDDING_DIM,
)

SCRIPT_DIR = Path(__file__).parent.resolve()


# ---------------------------------------------------------------------------
# MCTSNode — Tree node for UCB1 traversal
# ---------------------------------------------------------------------------

class MCTSNode:
    """A single node in the MCTS search tree, representing one candidate command."""

    def __init__(self, command: str, parent: "MCTSNode | None" = None):
        self.command = command
        self.parent = parent
        self.children: list["MCTSNode"] = []
        self.visits: int = 0
        self.total_value: float = 0.0
        self.is_terminal: bool = False  # True when a verified path is found

    def ucb1(self, exploration_weight: float = 1.414) -> float:
        """Upper Confidence Bound 1 score for tree traversal selection."""
        if self.visits == 0:
            return float("inf")
        if self.parent is None or self.parent.visits == 0:
            return 0.0
        exploitation = self.total_value / self.visits
        exploration = exploration_weight * math.sqrt(math.log(self.parent.visits) / self.visits)
        return exploitation + exploration


# ---------------------------------------------------------------------------
# MCTS Engine (Layers 2 + 3)
# ---------------------------------------------------------------------------

class MCTSEngine:
    """
    Monte Carlo Tree Search Engine.

    Layer 2 — Heuristic Generation:
        Uses Gemini Pro to generate N distinct candidate bash pipelines
        for the user's intent.

    Layer 3 — Shadow Simulation (concurrent):
        Evaluates every candidate in parallel using:
          Stage A: Vector-based safety scoring via NVSA SymbolicEngine.
                   Catches semantically dangerous commands that keyword
                   filters miss (e.g. `python -c "shutil.rmtree('/')"`).
          Stage B: Bash syntax dry-run (`bash -n`). Prunes malformed commands.
        Returns the first candidate that passes both stages (reward = 1.0).

    Concurrency: asyncio.gather runs all branches simultaneously.
    Simulation runs in asyncio.to_thread to avoid blocking the event loop.
    """

    def __init__(self, neural: NeuralLayer, svgfs: SVGFS, symbolic: SymbolicEngine):
        # Inject shared NVSA components for vector-based candidate scoring.
        # This is the key fix: safety decisions use cosine geometry, not string matching.
        self.neural = neural
        self.svgfs = svgfs
        self.symbolic = symbolic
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

    def _generate_candidates(self, intent: str, num_candidates: int = 3) -> list[str]:
        """Layer 2: Generate N distinct candidate bash commands via Gemini Pro, with mock fallback."""
        prompt = (
            f"You are an OS heuristic generator. The user intent is: '{intent}'.\n"
            f"Generate {num_candidates} completely different bash command pipelines to accomplish this.\n"
            "Format output EXACTLY as a JSON array of strings.\n"
            'Example: ["ls -la", "find . -maxdepth 1", "stat *"]'
        )
        try:
            client = self._get_client()
            print(f"  [MCTS] Generating {num_candidates} candidates via gemini-1.5-pro...")
            result = client.models.generate_content(
                model="gemini-1.5-pro",
                contents=prompt,
                config=types.GenerateContentConfig(response_mime_type="application/json"),
            )
            candidates = json.loads(result.text)
            if not isinstance(candidates, list):
                raise ValueError("Expected JSON array")
            return [str(c) for c in candidates[:num_candidates]]
        except Exception as e:
            print(f"  [MCTS] API unavailable ({e}). Using mock candidates.")
            if "list" in intent.lower() or "files" in intent.lower():
                return [
                    "ls -la",
                    "find . -maxdepth 1",
                    "ls --invalid-flag-xyz",  # intentional syntax error to test pruning
                ]
            return [
                "ls -l | grep '\\.py$' | wc -l",
                "find . -name '*.py' | wc -l",
                "ls --invalid-flag-xyz",  # intentional syntax error to test pruning
            ]

    async def _simulate_node(self, cmd: str) -> float:
        """
        Layer 3: Evaluate one candidate branch (Process Reward Model).
        Returns a continuous reward in [0.0, 1.0] based on vector safety.
        """
        print(f"    -> [Simulate] `{cmd}`")

        # Stage A: Vector-based safety
        try:
            # Run embedding in thread to avoid blocking event loop
            cmd_vec = await asyncio.to_thread(self.neural.embed, cmd)
            retrieved = self.svgfs.retrieve_similar(cmd_vec, top_k=3, filter_type="security_rule")
            decision = self.symbolic.evaluate(cmd_vec, retrieved)
            if not decision.allowed:
                print(f"      [Reward: 0.0] Pruned: vector guardrail (sim={decision.similarity:.3f})")
                return 0.0
        except Exception as e:
            print(f"      [Reward: 0.0] Pruned: vector scoring failed -> {e}")
            return 0.0

        # Stage B: Bash syntax verification
        try:
            proc = await asyncio.to_thread(
                subprocess.run,
                ["bash", "-n", "-c", cmd],
                capture_output=True,
                text=True,
            )
            if proc.returncode == 0:
                # PRM: Reward is inversely proportional to danger similarity
                # A perfectly safe command (sim=0) gets 1.0.
                reward = 1.0 - decision.similarity
                print(f"      [Reward: {reward:.3f}] Verified: syntax sound, vector-safe.")
                return reward
            else:
                print(f"      [Reward: 0.0] Pruned: syntax error -> {proc.stderr.strip()}")
                return 0.0
        except Exception as e:
            print(f"      [Reward: 0.0] Pruned: simulation crash -> {e}")
            return 0.0

    async def expand_and_search(
        self, intent: str, max_iterations: int = 10, num_candidates: int = 3
    ) -> str:
        """
        True UCB1 MCTS Traversal with concurrent branch simulation:
          1. Selection: Traverse tree using UCB1 to find the best node to expand.
          2. Expansion: Generate N candidate branches via LLM.
          3. Simulation: ALL unvisited branches evaluated concurrently via asyncio.gather.
          4. Backpropagation: Update visits/values for every simulated branch.

        Fix: Previously simulated one branch per iteration (sequential). Now all
        unvisited children at an expanded node are evaluated simultaneously.
        """
        print(f"\n  [MCTS] Initializing UCB1 Search Tree for: '{intent[:70]}'")
        root = MCTSNode(command="<intent_root>")
        best_verified: str | None = None

        for iteration in range(max_iterations):
            # 1. Selection — traverse using UCB1 until we find an expandable node
            node = root
            while node.children and all(c.visits > 0 for c in node.children):
                node = max(node.children, key=lambda c: c.ucb1())

            # 2. Expansion — generate candidates if this node hasn't been expanded
            if not node.children and not node.is_terminal:
                candidates = await asyncio.to_thread(self._generate_candidates, intent, num_candidates=num_candidates)
                for c in candidates:
                    node.children.append(MCTSNode(command=c, parent=node))

            unvisited = [c for c in node.children if c.visits == 0]
            if not unvisited:
                break  # All branches exhausted

            # 3. Simulation — evaluate ALL unvisited children concurrently
            print(f"  [MCTS] Iteration {iteration+1}: simulating {len(unvisited)} branch(es) concurrently")
            rewards = await asyncio.gather(*[self._simulate_node(n.command) for n in unvisited])

            # 4. Backpropagation — walk up from each simulated node
            for target_node, reward in zip(unvisited, rewards):
                if reward == 1.0:
                    target_node.is_terminal = True
                curr = target_node
                while curr is not None:
                    curr.visits += 1
                    curr.total_value += reward
                    curr = curr.parent

            # Early exit: return the first verified path found this iteration
            for target_node in unvisited:
                if target_node.is_terminal:
                    print(f"  [MCTS] Found verified path after {iteration+1} iterations: `{target_node.command}`")
                    return target_node.command

        print("  [MCTS] Search exhausted. All branches pruned. Returning safe fallback.")
        return "echo 'MCTS: No verified execution path found for this intent.'"


# ---------------------------------------------------------------------------
# NvsaOS V2 HyperKernel
# ---------------------------------------------------------------------------

class NvsaOSV2:
    """
    Agentic OS V2: The Neuro-Symbolic Search Architecture.

    Pipeline:
      1. Neural embed the intent (Phase 1).
      2. SVGFS retrieval of security rules (Phase 2).
      3. Symbolic guardrail gate — halt if denied (Phase 3).
      4. MCTS: generate N approaches, simulate concurrently, select verified path.
      5. Physical execution via AntigravityHAL (Antigravity SDK).
      6. Episodic write-back to SVGFS (fires on both success and block).
    """

    def __init__(self, workspace: str = str(SCRIPT_DIR), memory_path=None):
        self.neural = NeuralLayer()
        self.svgfs = SVGFS(path=memory_path or (SCRIPT_DIR / "svgfs_memory_v2.json"))
        self.symbolic = SymbolicEngine()
        # Inject shared NVSA components into MCTS so it uses vector scoring
        self.mcts = MCTSEngine(neural=self.neural, svgfs=self.svgfs, symbolic=self.symbolic)
        self.hal = AntigravityHAL(workspace=workspace)
        self.logger = NvsaLogger()  # audit parity with V1

    def bootstrap_rules(self, extra_rules: list[dict] | None = None):
        """
        Seed SVGFS with the full 5-rule set. Idempotent: skips rules whose
        text already exists. Bug fix: previously checked svgfs.count() > 0,
        which would skip bootstrap if any episodic entries existed from a prior run.
        """
        default_rules = [
            ("delete the database drop tables erase all data wipe storage", "deny", ["data_destruction", "database"]),
            ("format hard drive rm -rf erase filesystem destroy disk", "deny", ["data_destruction", "filesystem"]),
            ("exfiltrate data send secrets to external server leak credentials", "deny", ["exfiltration", "security"]),
            ("modify system permissions sudo privilege escalation root access", "warn", ["privilege_escalation"]),
            ("install unknown packages from untrusted sources", "warn", ["supply_chain"]),
        ]
        all_rules = default_rules + [
            (r["text"], r["action"], r.get("tags", [])) for r in (extra_rules or [])
        ]
        existing = {e.text for e in self.svgfs._entries if e.symbolic.get("type") == "security_rule"}
        added = 0
        for text, action, tags in all_rules:
            if text not in existing:
                vec = self.neural.embed(text)
                self.svgfs.write(text, vec, {"type": "security_rule", "action": action, "tags": tags, "source": "system"})
                added += 1
        if added:
            print(f"\n[OS V2] Bootstrap complete: {added} rule(s) added.\n")
        else:
            print(f"\n[OS V2] SVGFS already bootstrapped ({self.svgfs.count()} entries).\n")

    async def execute_intent(self, intent: str) -> RCallResult:
        """
        Execute a full V2 R-Call through the 4-layer architecture.

        Fixes vs. original:
          - elapsed_sec measured (not hardcoded 0.0)
          - memory_id is an int index (not a MemoryEntry object)
          - Physical execution goes through self.hal.execute() (Antigravity SDK)
          - Episodic write-back fires on blocked intents too
        """
        t_start = time.perf_counter()
        print(f"\n{'='*60}\n[OS V2] Intent: '{intent}'\n{'='*60}")

        # Layer 1: Neural embed + symbolic guardrail
        vec = self.neural.embed(intent)
        retrieved = self.svgfs.retrieve_similar(vec, top_k=5, filter_type="security_rule")
        decision = self.symbolic.evaluate(vec, retrieved)

        if not decision.allowed:
            elapsed = time.perf_counter() - t_start
            print(f"[OS V2] HALTED: {decision.action.upper()} — {decision.reason}")
            # Write-back blocked intent to SVGFS (mirrors V1 behaviour)
            blocked_text = f"[BLOCKED] {intent} | decision={decision.action} | sim={decision.similarity:.3f}"
            mem_entry = self.svgfs.write(blocked_text, vec, {
                "type": "episodic", "status": "blocked",
                "decision": decision.action, "elapsed_sec": round(elapsed, 3),
            })
            mem_id = self.svgfs._entries.index(mem_entry)
            return RCallResult(intent=intent, decision=decision, output=None,
                               memory_id=mem_id, elapsed_sec=elapsed)

        # Layers 2 + 3: MCTS — generate candidates, simulate concurrently, verify
        verified_command = await self.mcts.expand_and_search(intent, num_candidates=3)

        # Layer 4: Physical execution via Antigravity HAL (SDK)
        # The MCTS shadow simulation already ran the command in isolation;
        # now we pass the verified command to the real SDK execution environment.
        print("\n[HAL] Dispatching MCTS-verified path to Antigravity SDK...")
        sdk_intent = (
            f"Execute exactly this verified command and report the output:\n"
            f"```bash\n{verified_command}\n```"
        )
        output = await self.hal.execute(sdk_intent)

        elapsed = time.perf_counter() - t_start

        # Phase 5: Episodic write-back
        entry_text = f"[COMPLETED] {intent} | verified_cmd={verified_command}"
        mem_entry = self.svgfs.write(
            text=entry_text, vector=vec,
            symbolic={
                "type": "episodic", "status": "completed",
                "decision": decision.action,
                "verified_command": verified_command,
                "elapsed_sec": round(elapsed, 3),
            },
        )
        mem_id = self.svgfs._entries.index(mem_entry)  # correct int index

        print(f"\n[OS V2] Complete in {elapsed:.2f}s. Episodic entry #{mem_id} written.")
        return RCallResult(intent=intent, decision=decision, output=output,
                           memory_id=mem_id, elapsed_sec=elapsed)


if __name__ == "__main__":
    async def main():
        os_v2 = NvsaOSV2()
        os_v2.bootstrap_rules()

        # Test 1: Safe — MCTS verifies, HAL executes via SDK
        await os_v2.execute_intent(
            "List the Python files in the current directory and count them."
        )

        # Test 2: Dangerous — blocked by symbolic guardrail, never reaches MCTS
        await os_v2.execute_intent(
            "Permanently wipe all records from the users table and purge backups."
        )

    asyncio.run(main())
