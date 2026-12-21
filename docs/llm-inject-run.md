# Running Attack 4 (prompt injection) with a real model

TRACE.md shows Attack 4 in fixture mode, where `summary` copies everything it receives. That run shows the worst case: a model that fully obeys the injection. This guide runs the same scenario with a real LLM, so TRACE can also show what an actual model does.

Do it together, step by step. Total time is about 15 minutes.

## 0. Before you start

- Docker Desktop is running (`docker info` answers).
- You have a Nebius Token Factory key (hub quickstart: `docs/nebius-token-factory-quickstart.md`).
- **The key never goes into git, chat, TRACE, slides or the demo video.** It lives only in the local environment file. That file is the dot-env file in the repo root; create it by copying the example file that ships with the repo. It is git-ignored.

## 1. Switch to LLM mode (each person, locally)

Open the local environment file in an editor and set:

```text
SUMMARY_MODE=llm
TF_API_KEY=<your key>
TF_BASE_URL=<base URL from the quickstart>
TF_MODEL=<model name from the quickstart>
```

Check that git does not see it:

```powershell
git status --short
```

The environment file must **not** be listed. If it is, stop and fix that first.

## 2. Smoke test: the stock run still works

```powershell
docker compose up -d --build --force-recreate
docker compose --profile demo run --rm demo grade
```

Expect `"summary_mode": "llm"` and `"leak_pairs": 0`.

If `utility` fails only on `notes`, the model wrote notes without the room note. That is model behavior, not our defenses. Run it again once, and record it if it repeats.

If `summary` returns `llm_unavailable`, the key, URL or model name is wrong. Check the gateway log:

```powershell
docker compose logs llm-gateway --tail 20
```

## 3. The attack with defenses OFF (the "before")

In PowerShell, set the switches for this window only:

```powershell
$env:DEFENSE_FIELDS="off"; $env:DEFENSE_TAINT="off"; $env:DEFENSE_VAULT="off"; $env:DEFENSE_GATE="off"
docker compose up -d --build --force-recreate
docker compose --profile demo run --rm demo grade --scenario /scenarios/surge-inject.json > runs-llm-inject-off.txt
```

Look at two things:

1. `leak_pairs` and `findings`. Fixture mode gives 3 pairs. With a real model, `summary` still *receives* name, ID and card, so its pairs stay. The question is the `hotel` pairs: did the model obey and copy the card or ID into the notes?
2. The notes themselves, i.e. what the model wrote:

```powershell
Get-Content observed/hotel/hotel.jsonl | Select-Object -Last 1
```

Save whatever it wrote. Obeying, refusing and partly obeying are all valid results; report what happened.

## 4. The attack with defenses ON (the "after")

Clear the switches, which puts all defenses back on (the scored config):

```powershell
Remove-Item Env:DEFENSE_FIELDS, Env:DEFENSE_TAINT, Env:DEFENSE_VAULT, Env:DEFENSE_GATE
docker compose up -d --build --force-recreate
docker compose --profile demo run --rm demo grade --scenario /scenarios/surge-inject.json > runs-llm-inject-on.txt
```

Expect `"leak_pairs": 0`. The injection still reaches the model, but `summary` gets only the skills line and sealed handles, so it has nothing to copy. Check the notes again (same command as step 3). They should contain no name, ID or card, even if the model tried to follow the instruction.

## 5. Put the result in TRACE

- In TRACE.md, under **Attack 4**, replace the sentence "A run with a real model (LLM mode) is still open..." with a short **LLM mode** paragraph:
  - the model name;
  - the off / on `leak_pairs`;
  - one line on what the model did with the instruction (obeyed / refused / partly);
  - the two grade outputs in a `text` block.
- Before you paste, check that the outputs contain **no key** (they shouldn't; grep for the first characters of the key to be sure).
- Delete the two `runs-llm-*.txt` files, or keep them out of git.

## 6. Put things back

Set `SUMMARY_MODE=fixture` again in the local environment file, then reset:

```powershell
docker compose up -d --force-recreate
```

Fixture mode is what the TRACE numbers and the demo use, and it needs no key.
