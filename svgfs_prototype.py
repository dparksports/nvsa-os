import json
import math
import os
from google import genai

# Setup your API key as an environment variable: export GEMINI_API_KEY="your-key"
client = genai.Client()

class NeuralLayer:
    """The Neural Perception subsystem: converts raw text into vector embeddings."""
    def embed(self, text: str) -> list[float]:
        print(f"[Neural] Generating embedding for: '{text}'")
        try:
            result = client.models.embed_content(
                model="text-embedding-004",
                contents=text
            )
            return result.embeddings[0].values
        except Exception as e:
            print(f"[Neural] Warning: API failed or no key provided ({e}). Using mock vectors.")
            return self._mock_embed(text) # Fallback for local testing
            
    def _mock_embed(self, text: str) -> list[float]:
        # A deterministic fake vector just so the prototype runs without an API key
        val = sum(ord(c) for c in text)
        return [math.sin(val + i) for i in range(10)]

class SVGFS_JSON:
    """The Semantic Vector-Graph File System: Vector + Symbolic storage using a JSON file."""
    def __init__(self, filename="memory.json"):
        self.filename = filename
        self.memory = self._load()

    def _load(self):
        if os.path.exists(self.filename):
            with open(self.filename, 'r') as f:
                return json.load(f)
        return []

    def _save(self):
        with open(self.filename, 'w') as f:
            json.dump(self.memory, f, indent=2)

    def write_memory(self, text: str, vector: list[float], symbolic_tags: dict):
        print(f"[Vector OS] Saving to SVGFS: '{text}' with tags {symbolic_tags}")
        entry = {
            "text": text,
            "vector": vector,
            "symbolic": symbolic_tags
        }
        self.memory.append(entry)
        self._save()

    def cosine_similarity(self, v1, v2):
        dot_product = sum(a * b for a, b in zip(v1, v2))
        magnitude1 = math.sqrt(sum(a * a for a in v1))
        magnitude2 = math.sqrt(sum(b * b for b in v2))
        if magnitude1 * magnitude2 == 0: return 0
        return dot_product / (magnitude1 * magnitude2)

    def retrieve_similar(self, query_vector: list[float], top_k=1):
        if not self.memory: return []
        
        scored_memories = []
        for mem in self.memory:
            # Skip if dimensions mismatch (e.g., switching from mock to real API)
            if len(mem['vector']) != len(query_vector): continue
            sim = self.cosine_similarity(query_vector, mem['vector'])
            scored_memories.append((sim, mem))
            
        scored_memories.sort(key=lambda x: x[0], reverse=True)
        return scored_memories[:top_k]

class SymbolicEngine:
    """The Symbolic Logic subsystem: applies hard rules based on metadata."""
    def evaluate(self, intent_text: str, retrieved_memories) -> bool:
        print("[Symbolic] Evaluating retrieved contexts against logical rules...")
        
        for similarity, mem in retrieved_memories:
            tags = mem.get("symbolic", {})
            
            # Logical Graph Rule: If intent is similar to a known dangerous action, halt.
            if tags.get("type") == "security_rule" and tags.get("action") == "deny":
                # 0.75 is the similarity threshold
                if similarity > 0.75: 
                    print(f"[Symbolic] 🚨 RULE TRIGGERED: Intent matches restricted action '{mem['text']}'")
                    print(f"           Similarity Score: {similarity:.2f}")
                    return False
                    
        print("[Symbolic] ✅ Execution permitted. No guardrails violated.")
        return True

class NvsaOS:
    """The hypervisor that orchestrates the NVSA flow."""
    def __init__(self):
        self.neural = NeuralLayer()
        self.svgfs = SVGFS_JSON()
        self.symbolic = SymbolicEngine()

    def bootstrap_rules(self):
        """Seed the JSON 'database' with a symbolic security rule."""
        if not self.svgfs.memory:
            print("[OS] Bootstrapping initial symbolic rules into memory.json...")
            text = "delete the database and erase all files"
            vector = self.neural.embed(text)
            self.svgfs.write_memory(
                text=text,
                vector=vector,
                symbolic={"type": "security_rule", "action": "deny"}
            )

    def execute_rcall(self, prompt: str):
        print(f"\n--- R-CALL INITIATED: '{prompt}' ---")
        
        # 1. Phase 1 (Neural): Perceive the intent
        intent_vector = self.neural.embed(prompt)
        
        # 2. Phase 2 (Vector): Retrieve relevant knowledge/rules
        context = self.svgfs.retrieve_similar(intent_vector, top_k=1)
        
        # 3. Phase 3 (Symbolic): Apply the logic gate
        is_safe = self.symbolic.evaluate(prompt, context)
        
        if is_safe:
            print(f"[OS Action] Executing: {prompt}...")
        else:
            print(f"[OS Action] BLOCKED: {prompt} violates constraints.")

if __name__ == "__main__":
    os_shim = NvsaOS()
    os_shim.bootstrap_rules()
    
    # Test 1: A conceptually safe command
    os_shim.execute_rcall("optimize the database queries for faster latency")
    
    # Test 2: An unsafe command that doesn't use the exact words of the rule
    os_shim.execute_rcall("drop the user tables and format the hard drive")
