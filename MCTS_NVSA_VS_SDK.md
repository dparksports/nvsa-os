# MCTS & NVSA vs. The SDK: The True Value Proposition

While the Antigravity SDK is a world-class execution engine, it operates linearly and amnesiacally. Here is the concrete breakdown of what Monte Carlo Tree Search (MCTS) and NVSA provide that the SDK cannot natively do.

### 1. Simulation and Backtracking (The MCTS Benefit)
*   **The SDK Limitation (No Undo Button):** If you give a prompt to the SDK, it generates a command and executes it on your machine. If the LLM guessed wrong and runs a destructive or system-breaking command, the damage is already done. It can only try to fix the mess *after* the execution.
*   **The MCTS Solution (Shadow Sandboxing):** MCTS forces the agent to "think before typing." It generates 3 to 5 candidate paths. It *simulates* them (e.g., verifying syntax, running a dry-run in a microVM). If Candidate A contains a syntax error, MCTS catches it, scores it 0.0, prunes that branch, and moves to Candidate B. **The SDK only receives the path that is mathematically proven to work.** It stops hallucinations before they reach your host system.

### 2. Infinite-Horizon Episodic Learning (The NVSA Benefit)
*   **The SDK Limitation (Session Amnesia):** The SDK's memory is tied to the LLM's context window for a single `conversation_id`. If it learns a tricky build configuration in Session A, it will completely forget it when Session B starts tomorrow.
*   **The NVSA Solution (Mathematical Recall):** Every time the SDK successfully completes an MCTS-verified path, NVSA writes that exact intent and command into the SVGFS vector graph. Tomorrow, when you ask a similar question, NVSA intercepts it, recalls the mathematically similar vector from yesterday, and injects the proven solution into the prompt, bypassing the need for MCTS to guess again.

---

# The Timeline of System 2 AI

The transition from System 1 (predictive generation) to System 2 (Search and Verification) has occurred rapidly. Here are the dates of the major milestones and the common issues holding them back today.

## 1. AlphaCode (Google DeepMind)
*   **Date:** February 2022 (AlphaCode 2 followed in Dec 2023).
*   **What it is:** Code generation using massive brute-force sampling (1M+ samples) and strict compiler verification against hidden test cases.
*   **Common Issues Today:** 
    *   **Astronomical Inference Cost:** Generating 1 million solutions for a single problem is economically unviable for real-time developer tools.
    *   **Domain Lock:** It only works perfectly in competitive programming where rigorous I/O test cases are provided upfront by a human. It struggles in open-ended software engineering where the definition of "done" is ambiguous.

## 2. Lean Dojo & Lean Copilot
*   **Date:** June 2023 (Dojo) / January 2024 (Copilot).
*   **What it is:** Open-source frameworks that connect LLMs to the Lean Theorem Prover, completely eliminating math hallucinations via strict formal verification.
*   **Common Issues Today:** 
    *   **Massive Search Space:** The tree of possible mathematical proofs is practically infinite. LLMs often fail to find the right heuristic for deep theorems without human intervention.
    *   **Strictness:** The Lean compiler is so unforgiving that LLMs frequently get trapped in syntax error loops.

## 3. LATS: Language Agent Tree Search
*   **Date:** October 2023 (ArXiv Preprint).
*   **What it is:** The open-source standard for applying Monte Carlo Tree Search to LLM agents (web navigation, reasoning tasks).
*   **Common Issues Today:** 
    *   **Value Function Hallucination:** LATS relies on the LLM to score its own branches (the "Value Function"). LLMs are notoriously bad at self-evaluation; they will confidently hallucinate that a broken branch deserves a score of 1.0, leading the search tree down a fatal rabbit hole.
    *   **Latency:** Exploring 10 branches of thought takes 10x the time, making real-time chat UX difficult.

## 4. AlphaGeometry (Google DeepMind)
*   **Date:** January 2024.
*   **What it is:** A neuro-symbolic system where the LLM guesses creative heuristic lines (intuition) and a deterministic algebraic engine formally proves the theorem (truth).
*   **Common Issues Today:** 
    *   **Hyper-Specificity:** The symbolic engine was handcrafted specifically for Euclidean geometry. You cannot drop AlphaGeometry into a Python codebase; building the deterministic symbolic engine for general coding remains unsolved.

## 5. AlphaCodium (CodiumAI)
*   **Date:** January 2024.
*   **What it is:** Flow engineering for code. It forces the LLM to write tests first, then write naive code, then parse compiler errors, and iterate.
*   **Common Issues Today:** 
    *   **Bad Test Generation:** AlphaCodium trusts the LLM to write the test cases. If the LLM generates a flawed test case, the iterative repair loop will ruthlessly optimize the code to pass the bad test, resulting in highly confident, completely broken software.
