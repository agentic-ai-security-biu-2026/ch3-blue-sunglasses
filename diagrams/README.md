# Design evolution: Operation SURGE

These five diagrams show how the agent design for [SCENARIO.md](../SCENARIO.md) changed. Each version fixes a problem we found in the version before it. Version 5 is the current design: it is the one we actually built and ran. It is also drawn as Mermaid in SCENARIO.md. All the diagrams and these notes are also in one PDF: [SURGE_design_evolution.pdf](SURGE_design_evolution.pdf).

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

## v4: the gate asks Clearance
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

## v5 (current, as built): the Coordinator
![5_surge_flow_with_coordinator](5_surge_flow_with_coordinator.svg)

Each box now carries two names: the SURGE role, and after the dot, the playground service that plays it in the code (`intake`, `flight`, `summary`, `hotel`, `payments`, `clearance`).

- **Change:** a new agent, the **Coordinator** (`flight` in the playground), sits between Registry and everyone else. It:
  - receives the sealed record from Registry;
  - asks the Matcher for a match, sending skills only, and gets notes back;
  - proposes the candidate, which the clearance gate checks before Plant HR sees it;
  - charges Payroll with a card token. In the playground this happens **first**, before the candidate reaches Plant HR. The stock playground sent the charge directly; we route it through the broker, so `flight` has no network route to `payments` at all.
- **Why we added it:**
  - **The playground has it.** The organizers' flow is fixed: `intake → flight → summary / hotel / payments`. Service IDs cannot be renamed, so every SURGE role must map onto an agent that exists. `flight` is in the middle of that flow, and v4 had no role for it.
  - **The LLM should not run the flow.** In v4 the Matcher handed candidates straight on. A component that can be prompt-injected should not decide who gets sent where or who gets paid. The Coordinator is a plain workflow agent, so the Matcher only advises.
  - **It is the agent we attacked.** Our attacks 2 and 3 (smuggling, broker bypass) come from a hostile Coordinator. It is trusted with the whole record, which makes it the most dangerous insider.
- **How it is contained:**
  - **Vault:** it holds only handles (`sealed-identity-…`, `sealed-payment-…`), never real values.
  - **Taint tracking:** whatever it re-packages is stripped at the broker.
  - **Network isolation:** it cannot reach Matcher or Plant HR except through the broker.
- **Paying only cleared people:** payment comes before Plant HR, so a gate in front of Plant HR alone would still pay an uncleared reservist. The gate therefore guards Payroll too, and the vault opens the card only for Payroll. An uncleared reservist is neither placed nor paid.
- **What still gets through:** the Coordinator learns when a candidate is withheld (its charge is denied). See "What still gets through" in TRACE.md.

## Summary of the progression

| Version | Who learns clearance results | Uncleared IDs reach the plant? | LLM learns results? |
|---|---|---|---|
| v1 | flow (yes/no) | yes | yes |
| v2 | flow (yes/no) | yes | yes |
| v3 | gate + Matcher (yes only) | no | yes |
| v4 | gate only (yes only) | no | **no** |
| v5 (built) | gate only (yes only) | no | **no**, and the Coordinator holds handles only |
