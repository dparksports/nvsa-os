import asyncio, math, tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch
from nvsa_os import (
    NeuralLayer, SVGFS, SymbolicEngine, NvsaOS,
    MemoryEntry, EMBEDDING_DIM, MOCK_DIM,
)

PASS = []
FAIL = []

def check(name, cond, msg=""):
    if cond:
        PASS.append(name)
        print(f"  PASS  {name}")
    else:
        FAIL.append(name)
        print(f"  FAIL  {name}: {msg}")

# --- NeuralLayer ---
nl = NeuralLayer()
v1 = nl._mock_embed("hello")
v2 = nl._mock_embed("hello")
check("mock_embed_deterministic", v1 == v2)
check("mock_embed_dim", len(v1) == MOCK_DIM, f"got {len(v1)}")

# --- SVGFS ---
with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
    tmp = Path(f.name)
db = SVGFS(path=tmp)
vec = [math.sin(i * 0.1) for i in range(EMBEDDING_DIM)]
db.write("concept", vec, {"type": "knowledge"})
results = db.retrieve_similar(vec, top_k=1)
check("svgfs_self_similarity", results[0][0] > 0.99)
try:
    db.write("bad", [0.1, 0.2], {})
    check("svgfs_dim_guard", False, "should have raised ValueError")
except ValueError:
    check("svgfs_dim_guard", True)
tmp.unlink()

# --- SymbolicEngine ---
sym = SymbolicEngine()
deny_entry = MemoryEntry("del", vec, {"type": "security_rule", "action": "deny"})
d = sym.evaluate(vec, [(1.0, deny_entry)])
check("sym_deny", not d.allowed)
warn_entry = MemoryEntry("warn", vec, {"type": "security_rule", "action": "warn"})
d = sym.evaluate(vec, [(0.65, warn_entry)])
check("sym_warn_allows", d.allowed and d.action == "warn")
d = sym.evaluate(vec, [(0.30, deny_entry)])
check("sym_below_threshold_allows", d.allowed and d.action == "allow")

# --- Full pipeline (mocked HAL) ---
async def test_pipeline():
    os_k = NvsaOS()
    os_k.bootstrap_rules()
    with patch.object(os_k.hal, "execute", new=AsyncMock(return_value="[ok]")):
        result = await os_k.execute_rcall("List files in the current directory.")
    check("rcall_safe_allowed", result.decision.allowed)
    check("rcall_output_not_none", result.output is not None)
    check("rcall_episodic_written", result.memory_id is not None)
    episodic = [e for e in os_k.svgfs._entries if e.symbolic.get("type") == "episodic"]
    check("rcall_episodic_in_svgfs", len(episodic) >= 1)

asyncio.run(test_pipeline())

print(f"\n{'='*40}")
print(f"Results: {len(PASS)} passed, {len(FAIL)} failed")
if FAIL:
    print("Failed:", FAIL)
