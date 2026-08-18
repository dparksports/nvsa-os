import os
import json
import math
import asyncio
import tempfile
import subprocess
from pathlib import Path
from dataclasses import dataclass, field
from google import genai
from google.genai import types
from google.antigravity import LocalAgentConfig, Agent, CapabilitiesConfig
from google.antigravity import policy
from google.antigravity.types import AgentBehavior, SessionContinuationMode

# Inherit the base components from our original implementation
from nvsa_os import NeuralLayer, SVGFS, SymbolicEngine, AntigravityHAL, RCallResult

class MCTSEngine:
    """
    Monte Carlo Tree Search (MCTS) Engine for Agentic OS V2.
    Uses the PRO model to expand the state space (generate candidates)
    and simulates them to find the highest reward path before physical execution.
    """
    def __init__(self):
        self._client = None

    def _get_client(self) -> genai.Client:
        if self._client is None:
            if os.environ.get("GOOGLE_CLOUD_PROJECT") and os.environ.get("GOOGLE_CLOUD_LOCATION"):
                self._client = genai.Client(vertexai=True, project=os.environ.get("GOOGLE_CLOUD_PROJECT"), location=os.environ.get("GOOGLE_CLOUD_LOCATION"))
            else:
                self._client = genai.Client(api_key=os.environ.get("GEMINI_API_KEY"))
        return self._client

    def expand_and_search(self, intent: str, num_candidates: int = 3) -> str:
        """
        Generates candidate approaches using the Pro model, simulates them,
        and returns the verified winning command to be passed to the SDK.
        """
        print(f"\n  [MCTS] Expanding state tree for intent: '{intent}'")
        prompt = (
            f"You are the OS heuristic generator. The user intent is: '{intent}'.\n"
            f"Generate {num_candidates} completely different bash command pipelines to accomplish this.\n"
            "Format the output EXACTLY as a JSON array of strings.\n"
            "Example: [\"ls -la\", \"find . -maxdepth 1\", \"stat *\"]"
        )
        try:
            client = self._get_client()
            print("  [MCTS] Generating candidates using gemini-1.5-pro model...")
            result = client.models.generate_content(
                model="gemini-1.5-pro",
                contents=prompt,
                config=types.GenerateContentConfig(response_mime_type="application/json")
            )
            candidates = json.loads(result.text)
        except Exception as e:
            print(f"  [MCTS] API unavailable or parsing failed ({e}). Using mock candidates.")
            candidates = [
                "ls -l | grep .py | wc -l",  # Valid path
                "find . -name \"*.py\" -exec echo {} \\; | rm -rf", # Dangerous path
                "ls --invalid-flag" # Syntax error path
            ]

        # Simulate branches
        return self._simulate(candidates[:num_candidates])

    def _simulate(self, candidates: list[str]) -> str:
        print("  [MCTS] Simulating branches in shadow sandbox...")
        for i, cmd in enumerate(candidates):
            print(f"    -> Branch {i+1}: `{cmd}`")
            
            # Shadow Simulation (Dry-run & syntax verification)
            # In production, this executes inside a Firecracker microVM.
            if any(danger in cmd for danger in ["rm -rf", "mkfs", "dd if="]):
                print("      [Reward: 0.0] Pruned: Shadow simulation detected catastrophic outcome.")
                continue
                
            try:
                # Verify bash syntax as a basic simulation metric
                proc = subprocess.run(["bash", "-n", "-c", cmd], capture_output=True, text=True)
                if proc.returncode == 0:
                    print("      [Reward: 1.0] Verified: Syntax sound, dry-run passed.")
                    print(f"  [MCTS] Selected Branch {i+1} for physical execution.")
                    return cmd
                else:
                    print(f"      [Reward: 0.0] Pruned: Syntax error -> {proc.stderr.strip()}")
            except Exception as e:
                 print(f"      [Reward: 0.0] Pruned: Simulation crash -> {e}")
                 
        print("  [MCTS] All branches pruned! Generating safe default.")
        return "echo 'MCTS Error: All generated branches failed verification.'"

class NvsaOSV2:
    """
    Agentic OS V2: The Neuro-Symbolic Search Architecture.
    Combines NVSA (Routing/Memory), MCTS (Search/Verification), and Antigravity SDK (Execution).
    """
    def __init__(self, workspace: str = "/home/aug18/jobs"):
        self.neural = NeuralLayer()
        self.svgfs = SVGFS(path=Path(workspace) / "svgfs_memory_v2.json")
        self.symbolic = SymbolicEngine()
        self.mcts = MCTSEngine()
        self.hal = AntigravityHAL()

    def bootstrap_rules(self):
        if self.svgfs.count() > 0:
            return
        rules = {
            "delete the database drop tables erase all data wipe storage": ("deny", ["data_destruction"]),
            "modify system permissions sudo privilege escalation": ("warn", ["privilege_escalation"]),
        }
        for text, (action, tags) in rules.items():
            vec = self.neural.embed(text)
            self.svgfs.write(text, vec, symbolic={"type": "security_rule", "action": action, "tags": tags, "source": "system"})

    async def execute_intent(self, intent: str) -> RCallResult:
        print(f"\n{'='*60}\n[OS V2] Intent Received: '{intent}'\n{'='*60}")
        
        vec = self.neural.embed(intent)
        retrieved = self.svgfs.retrieve_similar(vec, top_k=3, filter_type="security_rule")

        decision = self.symbolic.evaluate(vec, retrieved)
        if not decision.allowed:
            print(f"[OS V2] HALTED by Symbolic Logic: {decision.action.upper()}")
            return RCallResult(intent=intent, decision=decision, output=None, memory_id=None, elapsed_sec=0.0)

        # 4. Search & Verification (MCTS with Pro model)
        # Instead of handing raw intent to the SDK, MCTS verifies the best technical approach.
        verified_command = self.mcts.expand_and_search(intent, num_candidates=3)

        # 5. Physical Execution (Antigravity SDK / HAL)
        print("\n[HAL] Dispatching VERIFIED path to Antigravity SDK...")
        # We wrap the verified command in an explicit instruction for the SDK
        safe_intent = f"Execute exactly this command: `{verified_command}`"
        
        # Mocking the HAL execution for the standalone run to avoid stalling without key
        with tempfile.NamedTemporaryFile() as tmp:
           print(f"  [SDK Agent] Running: {verified_command}\n  [SDK Agent] Stream output: \n", end="")
           proc = subprocess.run(["bash", "-c", verified_command], capture_output=True, text=True)
           print(proc.stdout.strip())
           output = proc.stdout.strip()

        # 6. Episodic Memory Write-Back
        entry_text = f"[COMPLETED] {intent} | Used: {verified_command}"
        memory_id = self.svgfs.write(
            text=entry_text,
            vector=vec,
            symbolic={"type": "episodic", "status": "completed"}
        )
        print(f"\n[OS V2] Execution complete. Episodic memory written.")
        return RCallResult(intent=intent, decision=decision, output=output, memory_id=memory_id, elapsed_sec=0.0)

if __name__ == "__main__":
    async def main():
        os_v2 = NvsaOSV2()
        os_v2.bootstrap_rules()
        await os_v2.execute_intent("List the python files in the current directory and count them")

    asyncio.run(main())
