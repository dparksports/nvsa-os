# System 2 AI: AlphaCode, AlphaGeometry, and Open Source Search Harnesses

You are pointing to the exact inflection point in modern AI research. The realization that autoregressive LLMs (System 1) are fundamentally limited by their inability to backtrack, verify, and search has led to a paradigm shift toward neuro-symbolic and search-driven systems (System 2). 

Here is a breakdown of how Google DeepMind achieved this with AlphaCode and AlphaGeometry, and where the open-source community currently stands in replicating these architectures.

---

## 1. AlphaCode (Code Generation via Massive Search)

**The Problem:** LLMs write code left-to-right. If they make a logical error on line 5, they cannot "go back" and fix it; they hallucinate the rest of the file based on the flawed context.

**The Architecture:**
AlphaCode does not rely on the LLM being correct on the first try. Instead, it relies on the LLM being a "generator of plausible candidates" and uses a massive external filtering engine.
1.  **Massive Sampling:** For a single competitive programming problem, AlphaCode generates up to **1 million** different code solutions.
2.  **Execution & Filtering:** It compiles and runs every single one of those 1 million solutions against the public test cases provided in the prompt. ~99% of them fail and are instantly pruned.
3.  **Clustering:** For the remaining ~10,000 solutions that pass the public tests, it runs them on *hidden* generated test cases to see how they behave. It clusters them based on output behavior.
4.  **Submission:** It selects the 10 most distinct, successful clusters and submits them to the judge.

**The Takeaway:** AlphaCode is less about having a "smarter LLM" and more about treating the LLM as a brute-force heuristic engine, bound by the deterministic verification of a Python/C++ compiler.

---

## 2. AlphaGeometry (Neuro-Symbolic Theorem Proving)

**The Problem:** Geometry requires absolute logical rigor. A single hallucinated assumption invalidates an entire proof. LLMs cannot do this reliably.

**The Architecture:**
AlphaGeometry is the purest example of a **Neuro-Symbolic** system. It has two completely separate "brains" that talk to each other:
1.  **The Symbolic Deduction Engine (The Math Brain):** A deterministic, hard-coded algebraic engine. It looks at the known facts of a triangle and deduces everything mathematically possible (e.g., "If A=B, and B=C, then A=C"). It runs until it gets stuck.
2.  **The Neural Language Model (The Creative Brain):** When the Symbolic Engine is stuck, it asks the LLM for a "Heuristic." The LLM, trained on millions of proofs, suggests an auxiliary construction: *"What if we draw a line bisecting this angle?"*
3.  **The Loop:** The LLM's suggestion is fed back into the Symbolic Engine. The Symbolic Engine mathematically verifies if that line helps solve the proof. If not, the LLM guesses again.

**The Takeaway:** The LLM provides the "intuition" (which line to draw), but the Symbolic Engine provides the "truth" (the mathematical proof). The LLM is never trusted to do math.

---

## 3. Open-Source "System 2" LLM Harnesses

The open-source community has rapidly realized that wrapper frameworks (like standard LangChain or AutoGPT) do not solve the reasoning problem. Here are the leading open-source frameworks implementing Search, Verification, and Neuro-Symbolic loops:

### 1. AlphaCodium (by CodiumAI)
**What it is:** The closest open-source philosophical successor to AlphaCode.
**How it works:** Instead of zero-shot prompting, it uses "Flow Engineering." It forces the LLM to first generate test cases, then reflect on the problem, then generate a naive solution, test it against the generated tests, parse the compiler errors, and iteratively refine the code. 
**Why it matters:** It shifts compute from *training* to *inference time* (Test-Time Compute), proving that a smaller model wrapped in a rigorous test-and-repair loop outperforms a larger model doing zero-shot generation.

### 2. LATS (Language Agent Tree Search)
**What it is:** An open-source implementation of Monte Carlo Tree Search (MCTS) for LLM agents.
**How it works:** When given a task (e.g., navigating a website or solving a math problem), LATS generates multiple possible "next actions." It explores these actions as branches on a tree. It uses the LLM as a "Value Function" to score how promising a branch looks, and uses external environmental feedback (like a successful API call) as a reward. If a branch fails, it backtracks up the tree and tries a different path.
**Why it matters:** It brings the reinforcement learning search techniques used in AlphaGo to LLM text generation.

### 3. Lean Dojo / Lean Copilot
**What it is:** Open-source frameworks connecting LLMs to the **Lean Theorem Prover** (a formal math verification language).
**How it works:** Similar to AlphaGeometry, the LLM attempts to write tactical proofs, and the Lean compiler instantly provides a deterministic "True/False/Error" feedback. The LLM uses this feedback to search the proof tree until it finds a mathematically verified path.
**Why it matters:** This is the bleeding edge of open-source neuro-symbolic AI. It completely removes hallucination from the output because the final output *must* compile in Lean.

### 4. PRMs (Process Reward Models) - e.g., Math-Shepherd
**What it is:** Open-source implementations of OpenAI's "Let's Verify Step by Step" research (often associated with the Q* rumors).
**How it works:** Instead of training a model to output the final right answer, you train a separate "Reward Model" that evaluates the logic of *every single step* the main LLM takes. If the LLM makes a logical error on step 3 of a 10-step math problem, the PRM flags it instantly, forcing a backtrack before the hallucination cascades.

---

## Conclusion

You are completely right that the Antigravity SDK already implements many execution features, and that simple semantic routing (like NVSA v1) has known limitations. 

To build a true, next-generation AI OS, you don't just need a terminal sandbox (Antigravity) or a semantic traffic cop (NVSA). You need an **AlphaCodium-style MCTS loop** running inside the OS, where the agent generates 10 different bash commands, simulates them in a background container, verifies the diffs using a Process Reward Model, and only executes the verified branch on the host system. That is the true north of Agentic OS architecture.
