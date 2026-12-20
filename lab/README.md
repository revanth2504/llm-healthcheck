# Lab: fault-injection study

Harness, pre-registered predictions and raw results for the paper
"Which Checks Catch Which Failures? A Fault-Injection Study of Health Checking for a Self-Hosted LLM Service".

## Contents

| File | Purpose |
|---|---|
| `svc.py` | The service: gateway or model wrapper, chosen with `ROLE`; faults enabled with `FAULT` |
| `probe.py` | The client-side checks: tcp, direct, status, verified, extended |
| `faults.py` | Experiment 1: builds the rig, injects the 20 faults, runs all eight checks |
| `race.py` | Experiment 2: the boot-time address race and the two mitigations |
| `summarize.py` | Rebuilds Table 3 from `results/faults.jsonl` |
| `predictions.csv`, `predictions-extended.csv`, `predictions.timestamp` | Predictions recorded before the main run, with time and SHA-256 |
| `results/pilot.jsonl` | One-trial pilot (before the random-routing fix and the extended check) |
| `results/faults.jsonl`, `results/faults.log` | Main run: 120 trials, 360 check rounds |
| `results/race.csv`, `results/race.log` | Boot-time experiment: 40 configurations |

## Versions used

- Docker Desktop with Docker Engine 28.3.3 on a 16-core Apple-silicon laptop.
- Simulated hosts: `docker:26-dind`, `docker:27-dind`, `docker:28-dind`, `docker:29-dind` (engines 26.1.4, 27.5.1, 28.5.2, 29.10.2); services: `python:3.12-slim`.
- Inference runtime: Ollama 0.40.21 on the machine running Docker, with these models:
  - `llama3.2:3b` (correct chat model)
  - `llama3.1:8b` (the "wrong" model)
  - `nomic-embed-text` (768 dimensions, correct embedding model)
  - `mxbai-embed-large` (1024 dimensions)
- Python 3.9 or later on the machine running the scripts (standard library only).

## Reproduce

```
ollama pull llama3.2:3b llama3.1:8b nomic-embed-text mxbai-embed-large
python3 faults.py 5 2027    # trials per fault, shuffle seed; about 1 hour
python3 race.py             # about 30 minutes
python3 summarize.py        # prints Table 3
```

The scripts create and remove their own containers and networks (`host1`, `client`, `race`, `finet`). The dind containers need `--privileged`.

## Verify the pre-registration

```
shasum -a 256 predictions.csv    # must match the hash in predictions.timestamp
```

## License

MIT. See `LICENSE`.
