"""One door to the model, with a replay cache.

Every reply is saved under cache/llm/<hash>.json, keyed by model + prompt + input.
Re-runs cost nothing, give identical results (stable eval, stable demo), and the
repo runs without an API key for anyone who only wants to replay.
"""
import hashlib
import json
import os
import time

from .config import CACHE_DIR, MODEL

# $ per 1M tokens (input, output). Source: Anthropic pricing table, Nov 2026.
PRICES = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.0, 10.0), "claude-opus-5-5": (4.0, 20.0)}


def available():
    return bool(os.getenv("ANTHROPIC_API_KEY"))


def _key(kind, system, user, schema_name):
    raw = json.dumps([MODEL, kind, system, user, schema_name], sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def call(kind, system, user, output_model=None, max_tokens=2000):
    """Returns (result, meta). result is a pydantic object if output_model is given, else text.
    meta = {cached, model, input_tokens, output_tokens, cost_usd, latency_s}."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    key = _key(kind, system, user, output_model.__name__ if output_model else None)
    path = CACHE_DIR / f"{kind}-{key}.json"
    if path.exists():
        rec = json.loads(path.read_text())
        meta = {**rec["meta"], "cached": True, "latency_s": 0.0,
                "live_latency_s": rec["meta"].get("latency_s", 0.0)}
        out = output_model.model_validate(rec["output"]) if output_model else rec["output"]
        return out, meta
    if not available():
        raise RuntimeError("no ANTHROPIC_API_KEY and no cached reply")

    import anthropic
    client = anthropic.Anthropic()
    t0 = time.time()
    kwargs = dict(model=MODEL, max_tokens=max_tokens, system=system,
                  messages=[{"role": "user", "content": user}],
                  output_config={"effort": "low"})
    if output_model:
        resp = client.messages.parse(output_format=output_model, **kwargs)
        if resp.stop_reason == "refusal" or resp.parsed_output is None:
            raise RuntimeError(f"model returned no parsed output (stop_reason={resp.stop_reason})")
        out = resp.parsed_output
        stored = out.model_dump()
    else:
        resp = client.messages.create(**kwargs)
        if resp.stop_reason == "refusal":
            raise RuntimeError("model refused")
        out = next(b.text for b in resp.content if b.type == "text")
        stored = out
    pin, pout = PRICES.get(MODEL, (0, 0))
    u = resp.usage
    meta = {"cached": False, "model": MODEL, "input_tokens": u.input_tokens, "output_tokens": u.output_tokens,
            "cost_usd": round(u.input_tokens / 1e6 * pin + u.output_tokens / 1e6 * pout, 6),
            "latency_s": round(time.time() - t0, 2)}
    path.write_text(json.dumps({"meta": meta, "output": stored}, indent=1))
    return out, meta
