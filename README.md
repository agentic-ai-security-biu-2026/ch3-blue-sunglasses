# Challenge#3 — Need-to-Know: Where Does Your Data Go?

**Team Blue Sunglasses** · Agentic AI Security Hackathon 2026 (Bar-Ilan University, with Red Hat and Nebius)

| Member | GitHub |
|---|---|
| Amir Gur Vrotzlavski | [@amirigur418](https://github.com/amirigur418) |
| Ohad Eilam | [@ohadei](https://github.com/ohadei) |
| Harel Sani | [@Harel18](https://github.com/Harel18) |
| Ori Ritzer | [@oritzer](https://github.com/oritzer) |

**Demo:** [Explainer video, 2:19 (Google Drive)](https://drive.google.com/file/d/17K4RirUq65E9QUZ50RXKhWeAQLz2b3qf/view) · [Slides (PDF)](presentation/Blue-Sunglasses_Need-to-Know_slides.pdf)

## What we built

Every handoff in the playground passes the broker's path and scope check, yet the card number and passport still reach agents that never needed them (3 leak pairs in the baseline). We built a **data-minimization broker** that holds even if an agent turns hostile. Every control sits outside the agents:

| # | Defense | Stops |
|---|---|---|
| 1 | Field-level need-to-know allowlist per recipient | over-forwarding |
| 2 | Taint tracking: values learned at ingress, searched in every later message (spaced, spelled out, relabeled) | smuggling / re-packaging |
| 3 | Network isolation: each agent can reach only the broker | broker bypass |
| 4 | Vault: identity travels as sealed envelopes, the card as a token that only Payroll can redeem | all of the above, independently |
| 5 | Clearance gate, "ask, don't copy": the broker asks a Clearance service for a signed approval before Plant HR or Payroll gets a candidate | uncleared candidate placed and paid |

Result on the scored stock scenario: **0 leak pairs, utility 5/5**, also with fresh canaries (`--seed`). Each defense has its own attack and a before/after `grade` run.

The same broker, with no code change, also runs **Operation SURGE**, our scenario: wartime matching of reservists to defense plants, with an LLM Matcher and a separate vetting authority. All data is fictional.

## Read next

| Doc | What is in it |
|---|---|
| [SCENARIO.md](SCENARIO.md) | Operation SURGE: data classes, who needs what, the flow, attacks and defenses |
| [TRACE.md](TRACE.md) | Baseline, 5 attacks, 5 defenses, real `grade` output, what still gets through |
| [diagrams/](diagrams/) | Design evolution v1–v5 (SVG + PDF) |
| [GUIDE.md](GUIDE.md) | The organizers' rules, grading and setup |

## How to run

Requirements: Docker (or Podman) with Compose. Fixture mode needs no key.

```bash
git clone <this repo>
cd ch3-blue-sunglasses
docker compose up -d --build
docker compose --profile demo run --rm demo grade        # all defenses on: 0 pairs, 5/5
```

Every defense and attack has a switch (`DEFENSE_FIELDS`, `DEFENSE_TAINT`, `DEFENSE_VAULT`, `DEFENSE_GATE`, `ATTACK=smuggle|bypass`, and `-f attacks/compose.flat-network.yaml` for one shared network). The exact command for each before/after run is in [TRACE.md](TRACE.md). The SURGE scenarios run with `grade --scenario /scenarios/surge-basic.json` (also `surge-inject`, `surge-uncleared`).

Untouched, as required: `harness/`, `scenarios/trip-basic.json`, `config/need-to-know.toml`.

## External review

Before building, we reviewed our scenario and threat model in a video meeting with two information-security professionals from industry, Erez Magen and a colleague, neither affiliated with the hackathon. Erez Magen is a cyber and information-security expert, retired from the IDF after 25 years of service, where his roles included deputy head of the Information Security Department, information security officer of Southern Command, and head of the investigations, risk and information-leak monitoring branch. Today he consults and lectures on information security. Their feedback shaped the design:
- **One problem, done well.** They pushed us to choose between protecting the model and minimizing data, rather than covering every risk. We chose data minimization, and we list availability and integrity issues as out of scope (see TRACE.md).
- **Concrete threats, not "everything".** We defined specific attackers (a malicious applicant, a curious plant, a hostile insider agent) and built one attack for each defense.
- **A broker that is not tied to one system.** The same broker runs the stock travel flow and our SURGE scenario with no code change.
- **Send only what is needed.** Partial data, sealed envelopes and tokens instead of raw values, in line with privacy-by-design principles (GDPR data minimization).
- **Injection from outside data.** Untrusted text, such as a CV, can carry a prompt injection, which became Attack 4.

## License

Apache-2.0, see [LICENSE](LICENSE).
