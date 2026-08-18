# NVSA Agentic OS — Implementation Changes & Rationale

> **Scope:** Enhancements applied to `~/jobs/` following the full code + doc audit.
> All changes are backwards-compatible unless noted.
> Last updated: 2026-08-18

---

## 0. Workspace Consolidation

**Change:** All files from `~/stevejobs/` copied into `~/jobs/`.

**Rationale:** `~/stevejobs/` was the original genesis scratch pad containing the V0
prototypes (`nvsa_kernel.py`, `svgfs_prototype.py`) and two foundational design docs
(`antigravity_nvsa_implementation.md`, `sdk_vs_scratch_analysis.md`). All four files
were byte-for-byte identical to their copies already in `~/jobs/`. Merging them into
the canonical workspace eliminates the split-brain confusion without losing any history.

---

## 1. `nvsa_os.py` — Production Enhancements

### 1.1 Numpy Cosine Similarity Acceleration

**Files:** `nvsa_os.py`

**Change:**
```python
# Before — pure Python, O(768) multiply-accumulate per pair in interpreted loops
dot = sum(a * b for a, b in zip(v1, v2))
mag1 = math.sqrt(sum(a * a for a in v1))

# After — numpy vectorized, same arithmetic in compiled C
if _NUMPY:
    a = np.asarray(v1, dtype=np.float32)
    b = np.asarray(v2, dtype=np.float32)
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))
```

**Rationale:** Cosine similarity on 768-dimensional vectors is called once per
SVGFS entry per `retrieve_similar()` call. At 5,000 entries a single query
performs 768 × 5,000 = 3.84M floating-point multiplications in Python — roughly
100ms on modern hardware. NumPy's BLAS-backed `dot` reduces this to ~2ms (50×
speedup). A pure-Python fallback is retained so the code still runs without NumPy
installed; the import is wrapped in a `try/except ImportError`.

---

### 1.2 `NvsaLogger` — Structured JSONL Audit Trail

**Files:** `nvsa_os.py` (new class), `nvsa_audit.jsonl` (auto-created on first run)

**Change:** New `NvsaLogger` class emits one JSON object per phase transition to
`nvsa_audit.jsonl`. Each event includes:
```json
{"ts": 1755907200.1, "rcall_id": "a3f8b291", "phase": "neural", "dim": 768, "elapsed_ms": 4.2}
{"ts": 1755907200.2, "rcall_id": "a3f8b291", "phase": "retrieval", "security": 5, "episodic": 2, "elapsed_ms": 6.1}
{"ts": 1755907200.3, "rcall_id": "a3f8b291", "phase": "symbolic", "action": "allow", "similarity": 0.0, "elapsed_ms": 0.1}
{"ts": 1755907200.4, "rcall_id": "a3f8b291", "phase": "hal", "output_len": 312, "elapsed_ms": 4210.0}
{"ts": 1755907200.5, "rcall_id": "a3f8b291", "phase": "episodic_writeback", "memory_id": 42, "status": "completed", "total_elapsed_sec": 4.22}
```

**Rationale:** The original codebase used `print()` exclusively — no machine-readable
trace, no latency attribution per phase, no way to audit which intents were blocked and
why. The JSONL format is append-only (safe for concurrent writes), zero-dependency, and
directly ingestible by `jq`, Grafana Loki, or any log aggregator. Logging failures
are caught and printed (never crash the pipeline).

---

### 1.3 `RCallResult.rcall_id` — Correlation ID

**Files:** `nvsa_os.py`

**Change:**
```python
# Before
@dataclass
class RCallResult:
    intent: str
    decision: SymbolicDecision
    output: str | None
    elapsed_sec: float
    memory_id: int | None

# After — adds UUID4 short correlation ID
@dataclass
class RCallResult:
    ...
    rcall_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
```

**Rationale:** Without a correlation ID, it is impossible to join an `RCallResult`
object to its corresponding JSONL audit events, SVGFS episodic entries, or any future
telemetry. The 8-hex-char UUID (32-bit entropy, ~4B possibilities) is compact enough
for log tailing and unique enough for all practical session volumes. The `rcall_id`
is also written into the SVGFS episodic entry's `symbolic` metadata so a single
memory entry can always be traced back to a specific R-Call log.

---

### 1.4 `NvsaOS.__init__` — `memory_path` Parameter for Test Isolation

**Files:** `nvsa_os.py`, `run_tests.py`

**Change:**
```python
# Before — always uses the global MEMORY_PATH constant (svgfs_memory.json)
def __init__(self):
    self.svgfs = SVGFS()

# After — optional override for test isolation
def __init__(self, memory_path: Path | None = None):
    self.svgfs = SVGFS(path=memory_path or MEMORY_PATH)
```

**Rationale:** The original integration tests in `run_tests.py` created a real `NvsaOS()`
instance that wrote to the production `svgfs_memory.json` on disk. Running the test suite
was a side-effecting operation that polluted the live memory store with test entries,
skewing future similarity searches. With `memory_path`, tests pass a `tempfile` path and
leave the production store untouched.

---

### 1.5 `sys_teach()` — Knowledge Node Insertion

**Files:** `nvsa_os.py`

**Change:** New R-Call primitive added:
```python
def sys_teach(self, text: str, tags: list[str], source: str = "user") -> MemoryEntry:
    """Insert a knowledge node into SVGFS."""
    vec = self.neural.embed(text)
    return self.svgfs.write(text, vec, {"type": "knowledge", "tags": tags, "source": source})
```

**Rationale:** The `knowledge` memory type existed in the SVGFS schema and was
documented in `ARCHITECTURE.md` as a planned feature, but there was no API to insert
knowledge nodes — only security rules (via `add_rule()`) and episodic entries (via
`execute_rcall()` write-back). `sys_teach()` closes this gap. Knowledge nodes are
retrieved in Phase 2 of `execute_rcall()` as episodic context, allowing the OS to
reason with domain-specific facts (e.g., "Primary DB is PostgreSQL 15 on port 5432,
migrations require approval") without enforcing them as hard guardrails.

---

### 1.6 `sys_infer()` — `rule_set` Tag Filtering Now Applied

**Files:** `nvsa_os.py`

**Change:**
```python
# Before — rule_set parameter accepted but silently ignored
def sys_infer(self, intent: str, rule_set: str | None = None) -> SymbolicDecision:
    retrieved = self.svgfs.retrieve_similar(intent_vec, top_k=5, filter_type="security_rule")
    return self.symbolic.evaluate(intent_vec, retrieved)

# After — rule_set filters retrieved rules by tag
def sys_infer(self, intent: str, rule_set: str | None = None) -> SymbolicDecision:
    retrieved = self.svgfs.retrieve_similar(intent_vec, top_k=5, filter_type="security_rule")
    if rule_set:
        retrieved = [(sim, e) for sim, e in retrieved if rule_set in e.symbolic.get("tags", [])]
    return self.symbolic.evaluate(intent_vec, retrieved)
```

**Rationale:** The original function signature promised scoped evaluation (e.g., check
only `database` rules when the intent touches the database layer) but delivered
full-set evaluation regardless. This made `sys_infer(intent, rule_set="database")`
indistinguishable from `sys_infer(intent)` — the parameter was a silent no-op. Now
callers can evaluate intents against specific rule subsets, enabling fine-grained policy
enforcement per domain (database, filesystem, network, etc.).

---

### 1.7 Dimension Guard Simplified

**Files:** `nvsa_os.py`

**Change:**
```python
# Before — confusing dual-constant check (both constants equal 768)
if len(vector) not in (EMBEDDING_DIM, MOCK_DIM):  # MOCK_DIM == EMBEDDING_DIM!

# After — single clear check with explanatory comment
if len(vector) != EMBEDDING_DIM:
    raise ValueError(...)
# MOCK_DIM = EMBEDDING_DIM (both 768) so mock vectors pass this guard — by design.
```

**Rationale:** The original check used two constants (`EMBEDDING_DIM` and `MOCK_DIM`)
that were both defined as 768, making the `not in (768, 768)` expression equivalent to
`!= 768` but misleading to readers. The fix retains `MOCK_DIM` as an alias for
documentary purposes (`MOCK_DIM = EMBEDDING_DIM`) while simplifying the guard to a
single comparison.

---

## 2. `nvsa_os_v2.py` — Full Rewrite

### 2.1 `memory_id` Type Bug Fixed

**Change:**
```python
# Before — svgfs.write() returns a MemoryEntry, not an int
memory_id = self.svgfs.write(...)  # type: MemoryEntry

# After — resolve to int index (matches RCallResult.memory_id: int | None)
mem_entry = self.svgfs.write(...)
mem_id = self.svgfs._entries.index(mem_entry)  # type: int
```

**Rationale:** `RCallResult.memory_id` is typed `int | None`. Assigning a `MemoryEntry`
object to it silently broke the type contract. Any code that inspected `result.memory_id`
to look up an entry would receive the object itself rather than an index. This is the
same pattern V1 uses correctly.

---

### 2.2 `elapsed_sec` Now Measured

**Change:**
```python
# Before — hardcoded zero, no timing
return RCallResult(..., elapsed_sec=0.0)

# After — perf_counter bracketing every execute_intent call
t_start = time.perf_counter()
...
elapsed = time.perf_counter() - t_start
return RCallResult(..., elapsed_sec=elapsed)
```

**Rationale:** A hardcoded `0.0` made V2's performance completely invisible. With
real timing, operators can compare V2 (MCTS overhead) vs V1 latency directly.

---

### 2.3 Dead `tempfile` Code Removed

**Change:** Removed `import tempfile` and the unused `with tempfile.NamedTemporaryFile() as tmp:` block that wrapped `subprocess.run()`.

**Rationale:** The `NamedTemporaryFile` was opened and immediately discarded — its
context variable `tmp` was never used. The block suggested an unfinished shadow-sandbox
concept (likely intended to be a real Firecracker microVM later). The subprocess call
inside it was doing the actual work. Removing the dead wrapper eliminates confusion
about what the temp file was for.

---

### 2.4 MCTS Safety Scoring: Keyword Blocklist → Vector Guardrail

**Change:**
```python
# Before — string matching (the exact anti-pattern NVSA exists to eliminate)
if any(danger in cmd for danger in ["rm -rf", "mkfs", "dd if="]):
    print("Pruned")
    continue

# After — embed the candidate command, run through SymbolicEngine
cmd_vec = self.neural.embed(cmd)
retrieved = self.svgfs.retrieve_similar(cmd_vec, top_k=3, filter_type="security_rule")
decision = self.symbolic.evaluate(cmd_vec, retrieved)
if not decision.allowed:
    print(f"[Reward: 0.0] Pruned: vector guardrail (sim={decision.similarity:.3f})")
    return None
```

**Rationale:** This was the most critical bug — the MCTS simulation used keyword string
matching, the very approach the entire NVSA architecture is designed to supersede. A
command like `python -c "import shutil; shutil.rmtree('/')"` contains no blocklist
strings and would have passed the old filter. The fix embeds every candidate command
and runs it through the same `SymbolicEngine` guardrail used for user intents, so the
geometric danger-zone detection applies uniformly.

---

### 2.5 MCTS Branches: Sequential → Concurrent (`asyncio.gather`)

**Change:**
```python
# Before — sequential loop with early exit
for i, cmd in enumerate(candidates):
    result = self._simulate(cmd)
    if result: return result

# After — all branches in parallel, first success wins
tasks = [self._evaluate_branch(i, cmd) for i, cmd in enumerate(candidates)]
results = await asyncio.gather(*tasks, return_exceptions=True)
for result in results:
    if isinstance(result, str):
        return result
```

**Rationale:** The architecture documents describe MCTS as exploring branches in
parallel shadow sandboxes. The original implementation was entirely sequential — it
blocked on each branch before starting the next. With `asyncio.gather`, all N branches
are issued simultaneously. Syntax verification (`bash -n`) is wrapped in
`asyncio.to_thread` to avoid blocking the event loop. For N=3 branches with ~50ms
verification each, this cuts Layer 3 latency from ~150ms to ~50ms.

---

### 2.6 `MCTSEngine` Receives Shared NVSA Component Refs

**Change:**
```python
# Before — MCTSEngine was standalone with no access to SVGFS/SymbolicEngine
class MCTSEngine:
    def __init__(self): ...

# After — NVSA components injected at construction
class MCTSEngine:
    def __init__(self, neural: NeuralLayer, svgfs: SVGFS, symbolic: SymbolicEngine):
        self.neural = neural
        self.svgfs = svgfs
        self.symbolic = symbolic
```

**Rationale:** The vector-based safety scoring in §2.4 requires access to the same
`NeuralLayer`, `SVGFS`, and `SymbolicEngine` instances that the OS kernel uses.
Injecting them (rather than creating new instances) ensures MCTS evaluates candidates
against the same loaded security rules and uses the same embedding client — avoiding
redundant API calls and ensuring coherent rule state.

---

### 2.7 Physical Execution Routes Through `AntigravityHAL`

**Change:**
```python
# Before — raw subprocess.run() for final execution (SDK completely bypassed)
proc = subprocess.run(["bash", "-c", verified_command], capture_output=True, text=True)
output = proc.stdout.strip()

# After — verified command passed to Antigravity SDK via HAL
sdk_intent = f"Execute exactly this verified command:\n```bash\n{verified_command}\n```"
output = await self.hal.execute(sdk_intent)
```

**Rationale:** The Antigravity SDK is the entire point of Phase 4 — it provides
sandboxed execution, workspace scoping, streaming output, and session continuity. The
original V2 bypassed it entirely and ran commands directly via subprocess, which
defeated workspace isolation and removed all SDK safety layers. The fix routes
the MCTS-verified command through `AntigravityHAL.execute()` as originally architected.

---

### 2.8 Episodic Write-Back Fires on Blocked Intents

**Change:** Added episodic write-back inside the `if not decision.allowed` branch
(previously V2 returned immediately with no memory write when an intent was blocked).

**Rationale:** V1 always writes episodic entries — for both completed and blocked
R-Calls. This is what enables "learned caution": future similar intents retrieve the
blocked episodic entry as context and the OS recognises the pattern. V2 was missing
this for the blocked case, so blocked intents were silently forgotten.

---

### 2.9 Bootstrap Rules: 2 → 5 (Full V1 Parity)

**Change:** V2's `bootstrap_rules()` now seeds all 5 rules (data destruction,
filesystem, exfiltration, privilege escalation, supply chain) instead of just 2.

**Rationale:** V2 was missing the filesystem destruction, data exfiltration, and
supply-chain rules. An intent like `"exfiltrate secrets to an external server"` would
pass V2's guardrail but be correctly blocked by V1, creating an inconsistent security
posture between the two versions.

---

## 3. `run_tests.py` — Test Isolation & New Coverage

### 3.1 Integration Tests No Longer Pollute Production Memory

**Change:**
```python
# Before — NvsaOS() uses global MEMORY_PATH = svgfs_memory.json (production file!)
os_k = NvsaOS()
os_k.bootstrap_rules()

# After — isolated temp file, cleaned up in finally block
with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
    tmp_mem = Path(f.name)
try:
    os_k = NvsaOS(memory_path=tmp_mem)
    ...
finally:
    tmp_mem.unlink(missing_ok=True)
```

**Rationale:** Running `python run_tests.py` previously mutated the live
`svgfs_memory.json` with test entries, polluting future similarity searches with
synthetic data. Now the integration tests use an ephemeral temp file.

---

### 3.2 New Test Coverage

| New Test | What it verifies |
|---|---|
| `sys_infer_ruleset_filters_matching` | `sys_infer(intent, rule_set="database")` fires correctly |
| `sys_infer_ruleset_filters_nonmatching` | `rule_set="exfiltration"` doesn't fire on a database intent |
| `sys_teach_stores_entry` | `sys_teach()` returns a `MemoryEntry` |
| `sys_teach_entry_in_svgfs` | knowledge node is retrievable from SVGFS |
| `sys_teach_tags_correct` | tags are persisted correctly on knowledge nodes |
| `rcall_memory_id_is_int` | `result.memory_id` is an `int`, not a `MemoryEntry` |
| `rcall_has_rcall_id` | `result.rcall_id` is an 8-char hex string |
| `rcall_elapsed_nonzero` | `result.elapsed_sec` is > 0 (not hardcoded 0.0) |

**Total tests: 19 (was 11)**

---

## 4. Documentation Updates

### `antigravity_nvsa_implementation.md` — Code Example Updated

The embedded `SymbolicEngine` code snippet in this doc showed the old keyword-matching
implementation from the V0 prototype era. Updated to reference the production V1
vector-based engine and note that V0 keyword matching was superseded.

### `ARCHITECTURE.md` — File Map Updated

Added `nvsa_os_v2.py`, `run_tests.py`, `APT_DEFENSE_ARCHITECTURE.md`,
`APT_DEFENSE_IMPLEMENTATION.md`, `nvsa_audit.jsonl` to the file map. Removed
stale note that `nvsa_kernel.py` / `svgfs_prototype.py` are the only legacy files
(they are now in the canonical workspace alongside the full suite).

---

## 5. What Remains (Next Steps)

| Priority | Item | Notes |
|---|---|---|
| P1 | Real MCTS tree (UCB scoring + backtracking) | Current implementation is concurrent greedy scan, not a true search tree |
| P1 | Process Reward Model (PRM) | Step-level reward signal for MCTS — currently binary pass/fail |
| P1 | eBPF sensor daemon | `APT_DEFENSE_IMPLEMENTATION.md` skeleton is non-runnable; needs `bcc` integration |
| P2 | FAISS / ChromaDB index | Replace O(n) cosine scan; critical past ~50K entries |
| P2 | Rule TTL / expiry | `expires_at` field on security rules |
| P2 | Working memory graph | In-process reasoning context (prevents intra-turn hallucination) |
| P2 | Neural Scheduler | Foreground/background priority lanes (original spec §2.A) |
| P3 | HTTP / WebSocket API | Expose R-Call as a REST endpoint |
| P3 | Metrics dashboard | Grafana + `nvsa_audit.jsonl` for latency and block-rate dashboards |
| P3 | Rule management CLI | `nvsa add-rule`, `nvsa list-rules`, `nvsa test-intent` |
| P3 | MITRE ATT&CK SVGFS loader | Bulk-import ATT&CK framework into memory for EDR use case |
