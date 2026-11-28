"""Step 11 phase A (P-11.01, R1/R2): the hosted model path behind `llm.py`'s `chat(body)` seam.

`HostedClient.chat(body)` takes the Ollama-shaped body `llm._call` builds, sends it to an
OpenAI-compatible endpoint and answers an Ollama-shaped response (`message.content`,
`done_reason`, the counters), so `_call`, `generate`, `judge` and the tests are unchanged.

Routes (P-11.01, Amin's gate answers A1/B1/C, then G2 after Gemini's free tier proved to be 20
requests a day per model): the writer is Groq `qwen/qwen3.8-27b`, the judge Groq
`openai/gpt-oss-120b` (a different family), each backed up by Gemini `gemini-3.5-flash`, then
`gemini-3.5-flash-lite`; Groq's caps are per model (response headers, 2026-11-28). LLM-03
(the whole-page criterion, too large for Groq's 8K tokens a minute) runs on
`gemini-3.5-flash-lite` - a named exception, the judge there being a Gemini model. Keys come from
the environment or `.env` (`GEMINI_API_KEY`, `GROQ_API_KEY`) and
are never logged. A Gemini per-day 429 retires that model for the run (no backoff, next route).

Retry: 429 / 5xx / network errors back off (Retry-After honoured, else 2, 4, 8 s) up to
`ATTEMPTS` per route entry, then the next entry is tried. IMPLEMENTER DEFAULTS: Groq calls are
paced to a rolling 60 s token window (prompt estimate + requested completion against
`GROQ_TPM`); a call that cannot fit the window alone skips that provider. A Groq per-day cap
(RPD / TPD) halts the stage: every later call raises `QuotaExhausted` without a request, and
the slots it leaves empty carry the existing A-25 notice.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import time
from typing import Any

from factory.report.llm import CHARS_PER_TOKEN, LLMError

GEMINI = "https://generativelanguage.googleapis.com/v1beta/openai"
ENDPOINTS = {"gemini": (GEMINI, "GEMINI_API_KEY"),
             "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY")}
ROUTES = {"writer": [("groq", "qwen/qwen3.8-27b"), ("gemini", "gemini-3.5-flash"),
                     ("gemini", "gemini-3.5-flash-lite")],
          "judge": [("groq", "openai/gpt-oss-120b"), ("gemini", "gemini-3.5-flash"),
                    ("gemini", "gemini-3.5-flash-lite")],
          "judge_page": [("gemini", "gemini-3.5-flash-lite")]}        # LLM-03, ruling C
GROQ_TPM = 8000                  # free plan, confirmed live 2026-11-28 (response headers)
ATTEMPTS = 4
GROQ_MINUTE_RETRIES = 12         # a per-minute 429 waits and retries on Groq; it never fails over
BACKOFF = (2, 4, 8)
MIN_COMPLETION = 1500             # smallest completion worth a Groq call
HEADROOM = 2                     # thinking tokens count against max_tokens on both providers
REASONING = "low"
TIMEOUT = 300


class QuotaExhausted(LLMError):
    """A provider's per-day cap: the LLM stage stops, no retry (P-11.01 ruling C)."""


def role_of(body: dict) -> str:
    title = (body.get("format") or {}).get("title") or ""
    if title in ("SlotProse", "SlotRevision"):
        return "writer"
    return "judge_page" if title == "OutLLM03" else "judge"


def _key(repo: pathlib.Path, name: str) -> str:
    from factory.logs_pointer import env
    return env(repo, name)


class HostedClient:
    backend = "hosted"
    version = "openai-compat"

    def __init__(self, repo: pathlib.Path, routes: dict | None = None, session: Any = None,
                 sleep=time.sleep, clock=time.monotonic):
        import requests
        self.routes = routes or ROUTES
        self.http = session or requests.Session()
        self._sleep, self._clock = sleep, clock
        self.keys = {p: _key(repo, k) for p, (_u, k) in ENDPOINTS.items()}
        for p in {p for r in self.routes.values() for p, _m in r}:
            if not self.keys.get(p):
                raise LLMError(f"{ENDPOINTS[p][1]} is not set (environment or .env)")
        self.digest = "sha256:" + hashlib.sha256(
            json.dumps(self.routes, sort_keys=True).encode()).hexdigest()[:16]
        self.windows: dict[str, list[tuple[float, int]]] = {}   # Groq's rolling minute, per model
        self.halted: str | None = None
        self.dead: set[str] = set()                    # Gemini models past their daily cap
        self.calls: list[dict] = []                    # one line per HTTP attempt, no secrets

    # -- the header and the models in use ---------------------------------------------------

    def header(self) -> dict:
        return {"backend": self.backend, "version": self.version, "digest": self.digest,
                "model": self.routes["writer"][0][1],
                "routes": {r: [f"{p}:{m}" for p, m in v] for r, v in self.routes.items()}}

    def route_model(self, kind: str) -> str:
        """The model a `_call` of this kind goes to first (recorded when no answer arrives)."""
        return self.routes["writer" if kind == "generate" else "judge"][0][1]

    def judge_model(self) -> str:
        return self.routes["judge"][0][1]

    # -- pacing -----------------------------------------------------------------------------

    def _pace(self, need: int, model: str = "") -> None:
        """Groq's caps are per model (response headers, 2026-11-28): one window each."""
        while True:
            now = self._clock()
            win = self.windows[model] = [(t, n) for t, n in self.windows.get(model, [])
                                         if now - t < 60]
            used = sum(n for _t, n in win)
            if used + need <= GROQ_TPM:
                return
            self._sleep(max(1.0, 60 - (now - win[0][0]) + 0.5))

    # -- one provider call --------------------------------------------------------------------

    def _request(self, provider: str, model: str, body: dict) -> dict:
        base, _k = ENDPOINTS[provider]
        want = int(body["options"]["num_predict"])
        schema = body["format"]
        payload = {"model": model, "messages": body["messages"], "temperature": 0,
                   "max_tokens": want * HEADROOM, "reasoning_effort": REASONING,
                   "response_format": {"type": "json_schema", "json_schema": {
                       "name": schema.get("title", "out"), "schema": schema}}}
        if provider == "groq":
            payload["seed"] = 0
            payload["max_completion_tokens"] = payload.pop("max_tokens")
        prompt = sum(len(m["content"]) for m in body["messages"]) // CHARS_PER_TOKEN
        est = prompt + (payload.get("max_completion_tokens") or payload["max_tokens"])
        if provider == "groq":
            # Groq counts the requested completion against the minute: cap it to what fits
            room = GROQ_TPM - prompt - 200
            if room < MIN_COMPLETION:
                raise LLMError(f"groq: prompt ~{prompt} leaves {room} of {GROQ_TPM} a minute")
            payload["max_completion_tokens"] = min(payload["max_completion_tokens"], room)
            est = prompt + payload["max_completion_tokens"]
            self._pace(est, model)
        last = None
        limit = ATTEMPTS
        attempt = -1
        while attempt + 1 < limit:
            attempt += 1
            t0 = self._clock()
            try:
                r = self.http.post(f"{base}/chat/completions", json=payload, timeout=TIMEOUT,
                                   headers={"Authorization": f"Bearer {self.keys[provider]}"})
            except Exception as exc:                       # network, timeout
                last = f"{type(exc).__name__}"
                code, retry = None, None
            else:
                code, retry = r.status_code, r.headers.get("retry-after")
                self.calls.append({"provider": provider, "model": model, "status": code,
                                   "attempt": attempt, "wall_s": round(self._clock() - t0, 1)})
                if provider == "groq":
                    self.windows.setdefault(model, []).append((t0, est))
                if code == 200:
                    return self._answer(provider, model, r.json(), self._clock() - t0, schema)
                last = f"HTTP {code}: {r.text[:200]}"
                if code == 429 and _daily(r.text):
                    if provider == "groq":
                        self.halted = f"groq daily cap: {r.text[:160]}"
                        raise QuotaExhausted(self.halted)
                    self.dead.add(model)
                    raise LLMError(f"{provider} {model}: daily cap reached")
                if code not in (429, 500, 502, 503, 504):
                    raise LLMError(f"{provider} {model}: {last}")
                if provider == "groq" and code == 429:
                    limit = max(limit, GROQ_MINUTE_RETRIES)       # wait it out, no failover
                    retry = retry or "10"
            if attempt + 1 < limit:
                try:
                    wait = float(retry) if retry else BACKOFF[min(attempt, len(BACKOFF) - 1)]
                except ValueError:
                    wait = BACKOFF[min(attempt, len(BACKOFF) - 1)]
                self._sleep(min(wait, 60))
        raise LLMError(f"{provider} {model}: {last} after {attempt + 1} attempts")

    @staticmethod
    def _answer(provider: str, model: str, j: dict, wall: float, schema: dict | None = None
                ) -> dict:
        ch = (j.get("choices") or [{}])[0]
        u = j.get("usage") or {}
        content = (ch.get("message") or {}).get("content") or ""
        pruned = 0
        if schema and content:
            content, pruned = prune(content, schema)
        return {"model": j.get("model") or model, "provider": provider,
                "message": {"role": "assistant", "content": content},
                **({"pruned": pruned} if pruned else {}),
                "done": True,
                "done_reason": "length" if ch.get("finish_reason") == "length" else "stop",
                "prompt_eval_count": u.get("prompt_tokens"),
                "eval_count": u.get("completion_tokens"),
                "total_duration": int(wall * 1e9)}

    def chat(self, body: dict) -> dict:
        if self.halted:
            raise QuotaExhausted(self.halted)
        errors, cut = [], None
        for provider, model in self.routes[role_of(body)]:
            if model in self.dead:
                errors.append(f"{provider} {model}: daily cap reached")
                continue
            try:
                resp = self._request(provider, model, body)
            except QuotaExhausted:
                raise
            except LLMError as exc:
                errors.append(str(exc))
                continue
            if resp["done_reason"] != "length":
                return resp
            cut = resp                    # an answer cut at the budget is an error: next route
            errors.append(f"{provider} {model}: done_reason length")
        if cut is not None:
            return cut
        raise LLMError("; ".join(errors)[:400])


def prune(content: str, schema: dict) -> tuple[str, int]:
    """IMPLEMENTER DEFAULT (Step 11): a hosted reply may carry keys its schema forbids (gpt-oss
    added `paragraph_index` to LLM-01 items); each is dropped, never invented, and the count is
    recorded in the call's meta (`pruned`). Only objects whose schema says
    `additionalProperties: false` are pruned."""
    try:
        doc = json.loads(content)
    except ValueError:
        return content, 0
    defs, n = schema.get("$defs", {}), [0]

    def resolve(sch):
        while isinstance(sch, dict) and "$ref" in sch:
            sch = defs.get(sch["$ref"].rsplit("/", 1)[-1], {})
        if isinstance(sch, dict) and "anyOf" in sch:
            sch = resolve(next((o for o in sch["anyOf"] if isinstance(o, dict)
                                and (o.get("type") in ("object", "array") or "$ref" in o)), {}))
        return sch

    def walk(v, sch):
        sch = resolve(sch)
        if isinstance(v, dict) and isinstance(sch, dict) and "properties" in sch:
            props = sch["properties"]
            if sch.get("additionalProperties") is False:
                for k in [k for k in v if k not in props]:
                    del v[k]
                    n[0] += 1
            for k, sub_ in props.items():
                if k in v:
                    v[k] = walk(v[k], sub_)
        elif isinstance(v, list) and isinstance(sch, dict) and "items" in sch:
            v = [walk(x, sch["items"]) for x in v]
        return v

    doc = walk(doc, schema)
    return (json.dumps(doc, ensure_ascii=False), n[0]) if n[0] else (content, 0)


def _daily(text: str) -> bool:
    t = text.lower()
    return ("per day" in t or "(tpd)" in t or "(rpd)" in t or "perday" in t)


def client_for(repo: pathlib.Path):
    """The report stage's client by `LLM_BACKEND` (environment or `.env`): `hosted` (default)
    or `ollama` (the local path, kept, off by default)."""
    backend = _key(repo, "LLM_BACKEND") or "hosted"
    if backend == "ollama":
        from factory.report.llm import OllamaClient
        return OllamaClient()
    if backend != "hosted":
        raise LLMError(f"LLM_BACKEND {backend!r}: expected hosted or ollama")
    return HostedClient(repo)
