"""Health checks for LLM services that speak the common chat-completions / embeddings HTTP API.

Levels, cheapest first (each level includes the ones before it):
  tcp       a TCP connection to every endpoint opens
  status    a chat and an embedding request return HTTP 200 within the timeout
  verified  the reported model, one known answer, the latency budget, and the embedding
            (same length as the stored reference, cosine >= threshold)
  extended  per replica: reported model, exact or near match with a stored "fingerprint"
            answer, and a long prompt that only a full context window can answer
"""
import json, math, os, socket, ssl, time, urllib.error, urllib.parse, urllib.request
from dataclasses import dataclass, field

LEVELS = ["tcp", "status", "verified", "extended"]
FINGERPRINT_PROMPT = "Describe a lighthouse in exactly two sentences."
FILLER = "The storm passed over the quiet harbor and the boats came home before dark. "


@dataclass
class Failure:
    level: str
    target: str
    reason: str

    def __str__(self):
        return f"[{self.level}] {self.target}: {self.reason}"


@dataclass
class Result:
    failures: list = field(default_factory=list)
    info: dict = field(default_factory=dict)

    @property
    def ok(self):
        return not self.failures

    def fail(self, level, target, reason):
        self.failures.append(Failure(level, target, reason))


def load_config(path):
    with open(path) as f:
        cfg = json.load(f)
    cfg.setdefault("timeout_s", 7)
    cfg.setdefault("latency_budget_s", 5)
    cfg.setdefault("cosine_threshold", 0.99)
    cfg.setdefault("fingerprint_similarity", 1.0)
    cfg.setdefault("long_context_words", 700)
    cfg.setdefault("known_answer", {"prompt": "What is 17 + 25? Reply with the number only.", "expect": "42"})
    cfg.setdefault("embed_text", "The quick brown fox jumps over the lazy dog.")
    cfg.setdefault("replicas", [])
    cfg.setdefault("references", os.path.splitext(path)[0] + ".refs.json")
    return cfg


class Client:
    def __init__(self, base_url, api_key=None, timeout=7, ca_file=None, insecure=False):
        self.base = base_url.rstrip("/")
        self.key, self.timeout = api_key, timeout
        self.ctx = ssl.create_default_context(cafile=ca_file) if self.base.startswith("https") else None
        if self.ctx and insecure:
            self.ctx.check_hostname, self.ctx.verify_mode = False, ssl.CERT_NONE

    def post(self, path, body):
        req = urllib.request.Request(self.base + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
        if self.key:
            req.add_header("Authorization", "Bearer " + self.key)
        t = time.monotonic()
        with urllib.request.urlopen(req, timeout=self.timeout, context=self.ctx) as r:
            data = json.loads(r.read())
        return data, time.monotonic() - t

    def chat(self, model, prompt, max_tokens=60):
        d, s = self.post("/v1/chat/completions", {"model": model, "max_tokens": max_tokens, "temperature": 0,
                                                  "messages": [{"role": "user", "content": prompt}]})
        return d.get("model", ""), (d["choices"][0]["message"].get("content") or ""), s

    def embed(self, model, text):
        d, s = self.post("/v1/embeddings", {"model": model, "input": text})
        return d["data"][0]["embedding"], s


def cosine(a, b):
    num = sum(x * y for x, y in zip(a, b))
    den = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return num / den if den else 0.0


def similarity(a, b):
    """Word-level Jaccard similarity, used when an exact fingerprint match is too strict."""
    x, y = set(a.lower().split()), set(b.lower().split())
    return len(x & y) / len(x | y) if x | y else 1.0


def long_prompt(words):
    filler = (FILLER * (words // len(FILLER.split()) + 1)).split()[:words]
    return "Remember this code word: MAPLE. " + " ".join(filler) + " What was the code word? Reply with that word only."


def _client(cfg, base_url):
    return Client(base_url, os.environ.get(cfg.get("api_key_env", ""), None) if cfg.get("api_key_env") else None,
                  cfg["timeout_s"], cfg.get("ca_file"), cfg.get("insecure_tls", False))


def _err(e):
    if isinstance(e, urllib.error.HTTPError):
        return f"HTTP {e.code}"
    return type(e).__name__ + (f": {e.reason}" if isinstance(e, urllib.error.URLError) else "")


def snapshot(cfg):
    """Record references from a healthy system: embedding vector and each replica's fingerprint answer."""
    refs = {"embedding": None, "fingerprints": {}}
    gw = _client(cfg, cfg["base_url"])
    if cfg.get("embed_model"):
        refs["embedding"], _ = gw.embed(cfg["embed_model"], cfg["embed_text"])
    for rep in cfg["replicas"] or [{"name": "gateway", "base_url": cfg["base_url"]}]:
        _, answer, _ = _client(cfg, rep["base_url"]).chat(rep.get("model", cfg["chat_model"]), FINGERPRINT_PROMPT)
        refs["fingerprints"][rep["name"]] = answer
    with open(cfg["references"], "w") as f:
        json.dump(refs, f)
    return refs


def run(cfg, level="verified"):
    upto = LEVELS.index(level)
    res = Result()
    targets = [("gateway", cfg["base_url"])] + [(r["name"], r["base_url"]) for r in cfg["replicas"]]

    for name, url in targets:  # tcp
        u = urllib.parse.urlparse(url)
        try:
            socket.create_connection((u.hostname, u.port or (443 if u.scheme == "https" else 80)), cfg["timeout_s"]).close()
        except OSError as e:
            res.fail("tcp", name, type(e).__name__)
    if upto < 1:
        return res

    gw = _client(cfg, cfg["base_url"])
    refs = {}
    if upto >= 2 and os.path.exists(cfg["references"]):
        with open(cfg["references"]) as f:
            refs = json.load(f)

    try:  # status + verified: chat
        model, answer, secs = gw.chat(cfg["chat_model"], cfg["known_answer"]["prompt"])
        res.info.update(chat_model=model, chat_answer=answer[:80], chat_s=round(secs, 2))
        if upto >= 2:
            if model != cfg["chat_model"]:
                res.fail("verified", "chat", f"model is '{model}', expected '{cfg['chat_model']}'")
            if cfg["known_answer"]["expect"] not in answer:
                res.fail("verified", "chat", f"known answer missing (got '{answer[:40]}')")
            if secs > cfg["latency_budget_s"]:
                res.fail("verified", "chat", f"took {secs:.1f}s, budget {cfg['latency_budget_s']}s")
    except Exception as e:
        res.fail("status", "chat", _err(e))

    if cfg.get("embed_model"):  # status + verified: embeddings
        try:
            vec, secs = gw.embed(cfg["embed_model"], cfg["embed_text"])
            res.info.update(embed_dim=len(vec), embed_s=round(secs, 2))
            ref = refs.get("embedding")
            if upto >= 2 and ref:
                if len(vec) != len(ref):
                    res.fail("verified", "embed", f"dimension {len(vec)}, reference {len(ref)}")
                else:
                    c = cosine(vec, ref)
                    res.info["embed_cosine"] = round(c, 4)
                    if c < cfg["cosine_threshold"]:
                        res.fail("verified", "embed", f"cosine {c:.3f} with reference (different model or space?)")
            elif upto >= 2:
                res.fail("verified", "embed", "no reference saved; run 'snapshot' on a healthy system")
            if upto >= 2 and secs > cfg["latency_budget_s"]:
                res.fail("verified", "embed", f"took {secs:.1f}s, budget {cfg['latency_budget_s']}s")
        except Exception as e:
            res.fail("status", "embed", _err(e))
    if upto < 3:
        return res

    for rep in cfg["replicas"] or [{"name": "gateway", "base_url": cfg["base_url"]}]:  # extended
        c, want = _client(cfg, rep["base_url"]), rep.get("model", cfg["chat_model"])
        try:
            model, answer, _ = c.chat(want, FINGERPRINT_PROMPT)
            if model != cfg["chat_model"]:
                res.fail("extended", rep["name"], f"model is '{model}'")
            ref = refs.get("fingerprints", {}).get(rep["name"])
            if ref is None:
                res.fail("extended", rep["name"], "no fingerprint saved; run 'snapshot'")
            elif similarity(answer, ref) < cfg["fingerprint_similarity"] or (cfg["fingerprint_similarity"] >= 1 and answer != ref):
                res.fail("extended", rep["name"], "answer differs from stored fingerprint (model or settings changed?)")
            _, answer, _ = c.chat(want, long_prompt(cfg["long_context_words"]), max_tokens=10)
            if "MAPLE" not in answer.upper():
                res.fail("extended", rep["name"], "long prompt failed (context window reduced?)")
        except Exception as e:
            res.fail("extended", rep["name"], _err(e))
    return res
