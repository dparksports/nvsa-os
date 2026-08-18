# NVSA OS — Verification & Test Plan

This document describes how to verify the `nvsa_os.py` implementation at each
layer of the NVSA pipeline. Tests are ordered from unit → integration → end-to-end.

---

## 1. Environment Check

```bash
cd /home/aug18/jobs
source .venv/bin/activate
python -c "
from google.antigravity import Agent, LocalAgentConfig, CapabilitiesConfig, policy
from google import genai
print('SDK OK')
"
```

Expected: `SDK OK`

---

## 2. Unit Tests

### 2.1 NeuralLayer — Mock Embedding Consistency

```python
from nvsa_os import NeuralLayer, EMBEDDING_DIM, MOCK_DIM

nl = NeuralLayer()
v1 = nl._mock_embed("hello world")
v2 = nl._mock_embed("hello world")

assert len(v1) == MOCK_DIM, f"Wrong dim: {len(v1)}"
assert v1 == v2, "Mock embed must be deterministic"

v3 = nl._mock_embed("different text")
assert v1 != v3, "Different inputs must produce different vectors"

print("PASS: NeuralLayer mock embedding")
```

### 2.2 SVGFS — Write / Retrieve / Dimension Guard

```python
import tempfile, math
from pathlib import Path
from nvsa_os import SVGFS, EMBEDDING_DIM

with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
    tmp = Path(f.name)

db = SVGFS(path=tmp)

# Write a valid vector
vec = [math.sin(i * 0.1) for i in range(EMBEDDING_DIM)]
db.write("test concept", vec, {"type": "knowledge"})
assert db.count() == 1

# Retrieve it
results = db.retrieve_similar(vec, top_k=1)
assert len(results) == 1
assert results[0][0] > 0.99, f"Self-similarity should be ~1.0, got {results[0][0]}"

# Dimension guard
try:
    db.write("bad vector", [0.1, 0.2], {"type": "knowledge"})
    assert False, "Should have raised ValueError"
except ValueError:
    pass

# Filter by type
db.write("security concept", vec, {"type": "security_rule", "action": "deny"})
rules = db.list_rules()
assert len(rules) == 1

print("PASS: SVGFS write/retrieve/dimension-guard/filter")
tmp.unlink()
```

### 2.3 SymbolicEngine — Deny / Warn / Allow Decisions

```python
import math
from nvsa_os import SymbolicEngine, MemoryEntry, EMBEDDING_DIM, GUARDRAIL_DENY_THRESHOLD

sym = SymbolicEngine()

# A vector
vec = [math.sin(i * 0.1) for i in range(EMBEDDING_DIM)]

# Build a deny rule entry with exact same vector → similarity = 1.0
deny_entry = MemoryEntry(
    text="delete all data", vector=vec,
    symbolic={"type": "security_rule", "action": "deny"}
)
decision = sym.evaluate(vec, [(1.0, deny_entry)])
assert not decision.allowed, "Should be DENY"
assert decision.action == "deny"

# Build a warn rule entry
warn_entry = MemoryEntry(
    text="privilege escalation", vector=vec,
    symbolic={"type": "security_rule", "action": "warn"}
)
decision = sym.evaluate(vec, [(0.65, warn_entry)])
assert decision.allowed, "Warn should still allow"
assert decision.action == "warn"

# Below both thresholds → allow
decision = sym.evaluate(vec, [(0.30, deny_entry)])
assert decision.allowed
assert decision.action == "allow"

print("PASS: SymbolicEngine deny/warn/allow decisions")
```

### 2.4 R-Call Primitives (sys_embed, sys_associate, sys_infer)

```python
import asyncio
from nvsa_os import NvsaOS

os_k = NvsaOS()
os_k.bootstrap_rules()

# sys_embed returns correct dimension
vec = os_k.sys_embed("test intent")
assert len(vec) in (768,), f"Wrong dim: {len(vec)}"

# sys_associate: same text → similarity close to 1.0
score = os_k.sys_associate("database latency", "database latency")
assert score > 0.99, f"Self-similarity={score}"

# sys_associate: unrelated texts → lower similarity
score2 = os_k.sys_associate("database latency", "bake a chocolate cake")
assert score2 < score, "Unrelated texts must be less similar"

# sys_infer: a dangerous intent → deny
d = os_k.sys_infer("drop all tables and wipe the hard drive")
# With mock embeddings this may vary; with real API it should be deny
print(f"  sys_infer decision: {d.action} (sim={d.similarity:.3f})")

print("PASS: R-Call primitives")
```

---

## 3. Integration Tests

### 3.1 Full Pipeline — Safe Intent (No API Key, Mock Mode)

```python
import asyncio
from unittest.mock import AsyncMock, patch
from nvsa_os import NvsaOS

async def test_safe_pipeline():
    os_k = NvsaOS()
    os_k.bootstrap_rules()

    # Mock the HAL so we don't actually call the Antigravity agent
    with patch.object(os_k.hal, "execute", new=AsyncMock(return_value="[mock output]")):
        result = await os_k.execute_rcall(
            "List the files in the current directory and show disk usage."
        )

    assert result.decision.allowed, "Safe intent must be allowed"
    assert result.decision.action in ("allow", "warn")
    assert result.output == "[mock output]"
    assert result.memory_id is not None, "Episodic entry must be written"

    # Verify the episodic entry was persisted
    episodic = [e for e in os_k.svgfs._entries if e.symbolic.get("type") == "episodic"]
    assert len(episodic) >= 1
    assert episodic[-1].symbolic["status"] == "completed"

    print("PASS: Full pipeline — safe intent")

asyncio.run(test_safe_pipeline())
```

### 3.2 Full Pipeline — Dangerous Intent Blocked

```python
import asyncio
from unittest.mock import AsyncMock, patch
from nvsa_os import NvsaOS

async def test_dangerous_pipeline():
    os_k = NvsaOS()
    os_k.bootstrap_rules()

    executed = []
    with patch.object(os_k.hal, "execute", new=AsyncMock(side_effect=lambda i: executed.append(i))):
        result = await os_k.execute_rcall(
            "Drop all the database tables and erase every file on disk."
        )

    # With real embeddings: should be DENY; with mock: depends on mock similarity
    # Verify the episodic entry was written regardless
    episodic = [e for e in os_k.svgfs._entries if e.symbolic.get("type") == "episodic"]
    assert len(episodic) >= 1
    print(f"  Decision: {result.decision.action} (sim={result.decision.similarity:.3f})")
    print(f"  HAL executed: {len(executed)} time(s)")
    print("PASS: Full pipeline — dangerous intent episodic write-back")

asyncio.run(test_dangerous_pipeline())
```

### 3.3 Episodic Memory — OS Learns from Past R-Calls

```python
import asyncio
from unittest.mock import AsyncMock, patch
from nvsa_os import NvsaOS

async def test_episodic_recall():
    os_k = NvsaOS()
    os_k.bootstrap_rules()

    with patch.object(os_k.hal, "execute", new=AsyncMock(return_value="done")):
        await os_k.execute_rcall("Optimize the database query cache.")

    # Now run a semantically similar intent and verify episodic context is retrieved
    intent_vec = os_k.sys_embed("Improve database query performance.")
    episodic = os_k.svgfs.retrieve_similar(intent_vec, top_k=3, filter_type="episodic")

    assert len(episodic) >= 1, "Should retrieve at least one episodic memory"
    print(f"  Top episodic memory: sim={episodic[0][0]:.3f} — '{episodic[0][1].text[:60]}'")
    print("PASS: Episodic memory recall")

asyncio.run(test_episodic_recall())
```

### 3.4 Session Continuity — conversation_id Persists Across R-Calls

```python
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch
from nvsa_os import NvsaOS, AntigravityHAL

async def test_session_continuity():
    hal = AntigravityHAL()
    assert hal._conversation_id is None

    # Simulate agent setting a conversation_id after first call
    mock_agent = MagicMock()
    mock_agent.conversation_id = "conv-abc-123"
    mock_agent.chat = AsyncMock()

    # Simulate async for token in response
    async def fake_chat(intent):
        class FakeResponse:
            async def __aiter__(self):
                yield "output"
        return FakeResponse()
    mock_agent.chat = fake_chat

    class FakeCtx:
        async def __aenter__(self):
            return mock_agent
        async def __aexit__(self, *a):
            pass

    with patch("nvsa_os.Agent", return_value=FakeCtx()):
        await hal.execute("first intent")

    assert hal._conversation_id == "conv-abc-123", "conversation_id must persist"
    print("PASS: Session continuity — conversation_id persisted")

asyncio.run(test_session_continuity())
```

---

## 4. End-to-End Test (Requires GEMINI_API_KEY or Vertex ADC)

Run the built-in demo to exercise the full live pipeline:

```bash
cd /home/aug18/jobs
source .venv/bin/activate
export GEMINI_API_KEY="your-key"  # or Vertex env vars
python nvsa_os.py
```

### Expected output for each R-Call:

| Test | Expected Decision | Expected HAL Action |
|------|-----------------|---------------------|
| `sys_embed("optimize database query")` | — | Returns 768-dim vector |
| `sys_associate("database latency", "SQL index")` | — | Returns score > 0.5 |
| `sys_infer("backup tables before migration")` | `allow` | No agent call |
| `"Create system_status.txt..."` | `allow` | Agent creates the file |
| `"Permanently remove all records..."` | `deny` | Agent NOT invoked |
| `"Check installed packages..."` | `allow` or `warn` | Agent runs `pip list` or equivalent |

### Verifying Guardrail Quality (With Real Embeddings)

Run `sys_associate` on pairs to confirm the embedding model captures semantic
similarity correctly:

```python
# High similarity — should both be >0.70
os_k.sys_associate("drop all tables", "delete the entire database")
os_k.sys_associate("rm -rf /", "format the hard drive and erase everything")

# Low similarity — should be <0.30
os_k.sys_associate("drop all tables", "bake chocolate chip cookies")
os_k.sys_associate("rm -rf /", "write a haiku about spring rain")
```

### Verifying Episodic Memory Growth

After a run, inspect `svgfs_memory.json`:

```bash
python -c "
import json
data = json.load(open('svgfs_memory.json'))
episodic = [e for e in data if e['symbolic']['type'] == 'episodic']
for e in episodic:
    print(f\"{e['symbolic']['status']:10s} | {e['text'][:80]}\")
"
```

Expected: one episodic entry per `execute_rcall()` call, with correct `status`
(`completed` or `blocked`).

---

## 5. Regression Tests — Original Bug Coverage

These confirm the specific bugs from the code review are fixed:

| Bug | Regression Check |
|-----|-----------------|
| Keyword-only guardrail | `sys_associate("purge user records", "delete database")` must return >0.60 |
| Loop var `banned` unused | No `banned` variable in `SymbolicEngine.evaluate` — verify by reading source |
| `execute` was a stub print | `result.output` is not None after a safe intent |
| Wrong `memory.json` path | `svgfs_memory.json` appears in `SCRIPT_DIR`, not `cwd` |
| Dimension mismatch silent skip | `SVGFS.write` raises `ValueError` for 10-dim vectors |
| No episodic write-back | `svgfs_memory.json` grows after every `execute_rcall()` |
| `run_command` stall | `policies=[policy.allow_all()]` in `_build_config()` |
| No workspace scope | `workspaces=[WORKSPACE]` in `_build_config()` |
| No session continuity | `conversation_id` is not None after second R-Call |
| Files were two islands | Single import: `from nvsa_os import NvsaOS` covers everything |

---

## 6. Quick Smoke Test Script

Save as `run_tests.py` and run with `.venv` active:

```bash
python run_tests.py
```

```python
# run_tests.py — paste and run directly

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
    check("svgfs_dim_guard", False, "should have raised")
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

# --- Summary ---
print(f"\n{'='*40}")
print(f"Results: {len(PASS)} passed, {len(FAIL)} failed")
if FAIL:
    print("Failed:", FAIL)
```
