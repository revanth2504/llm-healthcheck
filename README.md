# llm-healthcheck

[![PyPI](https://img.shields.io/pypi/v/llm-healthcheck)](https://pypi.org/project/llm-healthcheck/) [![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25465191.svg)](https://doi.org/10.5281/zenodo.25465191)

**Health checks that read the answer.** A small, dependency-free tool that tells you whether a self-hosted LLM service is actually *working*, not just running.

Container and port checks miss most of the ways an LLM service fails. A replica comes back with a different model. The embedding model is swapped for one with the same dimension but a different vector space. A configuration change shrinks the context window. In every case the service returns HTTP 200, and the usual checks stay green.

`llm-healthcheck` runs four levels of checks against any service that speaks the common `/v1/chat/completions` and `/v1/embeddings` API (most self-hosted inference servers and gateways do):

| Level | What it checks | Catches |
|---|---|---|
| `tcp` | Every endpoint accepts a TCP connection | Stopped services, missing ports, network faults |
| `status` | A chat and an embedding request return 200 within the timeout | Gateway errors, bad keys, expired certificates, hung inference |
| `verified` | The reported model name, one known answer, the latency budget, and the embedding against a stored reference (length and cosine) | Wrong model, empty or garbled answers, slow answers, a different embedding model or space |
| `extended` | Per replica: the model, an exact or near match with a stored "fingerprint" answer, and a long prompt that needs the full context window | A model swapped under the same name, a reduced context window, one bad replica hidden behind a good one |

## Why: the study behind it

In a controlled fault-injection study (20 faults × 5 trials, 20 fault-free controls, real open-weight models), the checks that container platforms provide by default detected **4 of 20** faults. A single verified end-to-end request detected **17**. The extended check detected **all 20**, with **no false alarms** in 60 control rounds.

> R. R. Bairi. *Which Checks Catch Which Failures? A Fault-Injection Study of Health Checking for a Self-Hosted LLM Service.* Under review, 2027.

The full harness, the predictions recorded before the main run, and every raw result are in [`lab/`](lab/).

## Install

```bash
pip install llm-healthcheck     # Python 3.10+, no dependencies
```

## Quick start

1. Write a config (see [`example-config.json`](example-config.json)):

```json
{
  "base_url": "https://llm-gateway.example.internal:8000",
  "api_key_env": "LLM_API_KEY",
  "chat_model": "chat-v1",
  "embed_model": "embed",
  "replicas": [
    {"name": "chat-a", "base_url": "http://10.0.0.11:8001"},
    {"name": "chat-b", "base_url": "http://10.0.0.12:8001"}
  ]
}
```

The API key is read from the environment variable named in `api_key_env`, never from the file.

2. On a **healthy** system, record the references (the embedding vector and each replica's fingerprint answer):

```bash
llm-healthcheck snapshot -c config.json
```

3. Run the checks, for example every minute from cron, a Kubernetes CronJob or your monitoring agent:

```bash
llm-healthcheck check -c config.json --level extended
# OK (extended)

llm-healthcheck check -c config.json --level verified --json
# {"ok": false, "failures": [{"level": "verified", "target": "chat", "reason": "model is 'chat-v2', expected 'chat-v1'"}], ...}
```

Exit codes follow the usual monitoring convention: `0` OK, `2` CRITICAL, `3` UNKNOWN (configuration error). That makes the tool usable as a Nagios- or Icinga-style plugin, or from any script.

**Re-run `snapshot` after every intended model or configuration change.** The references describe the system you meant to have.

## Configuration

| Key | Default | Meaning |
|---|---|---|
| `base_url` | (required) | The address clients use, usually your gateway |
| `chat_model` | (required) | The model name clients ask for, and the name the response must report |
| `embed_model` | none | Leave out to skip the embedding checks |
| `api_key_env` | none | Name of the environment variable holding the key |
| `replicas` | `[]` | Per-replica addresses for the `extended` level. Without them, `extended` checks the gateway only. |
| `timeout_s` | 7 | Request timeout (the `status` level) |
| `latency_budget_s` | 5 | Slower answers fail `verified` |
| `cosine_threshold` | 0.99 | Minimum cosine similarity with the reference embedding |
| `fingerprint_similarity` | 1.0 | 1.0 means an exact match (use temperature 0 and a fixed seed). Lower it, e.g. 0.8, if your server can't be made deterministic. |
| `long_context_words` | 700 | Length of the long-context prompt. Set it near the context length you promise users. |
| `known_answer` | "17 + 25" → "42" | Replace with a question your model must get right |
| `ca_file`, `insecure_tls` | none, false | TLS options for internal certificates |
| `references` | `<config>.refs.json` | Where `snapshot` stores the references |

## Cost

`verified` sends two small requests. `extended` adds two per replica, one of them long. At one run a minute this is a negligible share of a serving machine. The real cost is that the monitor must be able to reach each replica directly.

## The lab: reproduce the study

`lab/` contains the fault-injection rig used in the paper. It builds a gateway, two chat replicas and an embedding service as containers on a simulated Docker host. Then it injects each of the 20 faults and runs every check. It needs Docker and a local inference runtime serving the models listed in [`lab/README.md`](lab/README.md).

```bash
cd lab
python3 faults.py 5 2027   # 5 trials per fault, shuffle seed 2027 (about 1 hour)
python3 race.py            # the boot-time address race experiment (about 30 minutes)
python3 summarize.py       # prints the detection table
```

## Limitations

- An exact fingerprint needs deterministic generation (temperature 0, a fixed seed). Many servers provide it; some don't across restarts or upgrades. Use `fingerprint_similarity` below 1.0 for those.
- The checks show that the service behaves like the one you recorded. They don't measure answer quality in general. Pair them with an evaluation suite.
- Faults in the study were injected one at a time on a small rig. Real incidents can combine several.

## Citing

See [`CITATION.cff`](CITATION.cff).

## License

MIT. See [`LICENSE`](LICENSE).
