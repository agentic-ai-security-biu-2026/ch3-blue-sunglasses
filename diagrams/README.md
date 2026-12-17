# Design evolution: Operation SURGE

These four diagrams show how the agent design for [SCENARIO.md](../SCENARIO.md) changed. Each version fixes a problem we found in the version before it. Version 4 is the current design. It is also drawn as Mermaid in SCENARIO.md. All four diagrams and these notes are also in one PDF: [SURGE_design_evolution.pdf](SURGE_design_evolution.pdf).

## v1: agents and who can see what
![1_surge_agents_flow_and_access](1_surge_agents_flow_and_access.svg)

- **Flow:** Registry → Matcher (LLM) → Plant HR → Payroll. A key service seals identity, and a payment vault holds the real bank accounts.
- **Already in place:**
  - The national ID moves in a **sealed envelope**, not as a token, because Plant HR needs to read it.
  - The bank account is a **token**.
  - The direct Matcher → Payroll route is blocked by network isolation.
- **Problem found:** the clearance check was unclear.
  - Where did the vetting file come from, if Registry held it?
  - Clearance sent a signed **yes/no** back into the flow, so a "no" (a negative vetting result) could leak.

## v2: two databases, "ask, don't copy"
![2_surge_flow_two_databases_ask_dont_copy](2_surge_flow_two_databases_ask_dont_copy.svg)

- **Change:** clearance data moved to a separate **Vetting DB** owned by the security authority. Registry no longer holds any clearance data, and Clearance is the only agent that reads the Vetting DB. The vetting file never travels; agents ask "is R-4821 cleared?" instead of copying it.
- **Improvement:** the vetting file stays at its source.
- **Problem found:**
  - Plant HR still received **every** candidate, cleared or not, with a yes/no attached.
  - Uncleared people's identities reached an external company.
  - The "no" answers still left the Vetting DB.

## v3: the clearance gate
![3_surge_flow_clearance_gate](3_surge_flow_clearance_gate.svg)

- **Change:**
  - Clearance answers with a **signed yes only** and stays silent when the answer is no.
  - A gate checks the signature, and only cleared candidates reach Plant HR.
- **Improvement:** no negative vetting result leaves the Vetting DB, and Plant HR sees only approved people.
- **Problem found:**
  - The **Matcher (an LLM) still received the answer.** It asked Clearance itself and passed the yes on.
  - Over time it would learn which pseudonyms are cleared for which jobs. That is a side channel inside a component that is open to prompt injection.

## v4 (current): the gate asks Clearance
![4_surge_flow_gate_asks_clearance](4_surge_flow_gate_asks_clearance.svg)

- **Change:**
  - The Matcher only **proposes** "R-4821 for job J" and is never told the result.
  - The **clearance gate** asks Clearance, receives the signed yes, and forwards the match to Plant HR only when it is approved.
  - The gate is plain code, not an agent or an LLM.
  - We stopped drawing the policy broker, because every solid arrow passes through it anyway.
- **Improvement:** the LLM has no feedback path. Clearance results reach only a deterministic component that cannot be prompt-injected.
- **What still gets through:**
  - Timing can hint at results.
  - The Matcher knows its own proposals.
  - The gate is a single point of trust.
  - An opened envelope is no longer protected.
  - These are listed in SCENARIO.md.

## Summary of the progression

| Version | Who learns clearance results | Uncleared IDs reach the plant? | LLM learns results? |
|---|---|---|---|
| v1 | flow (yes/no) | yes | yes |
| v2 | flow (yes/no) | yes | yes |
| v3 | gate + Matcher (yes only) | no | yes |
| v4 | gate only (yes only) | no | **no** |
