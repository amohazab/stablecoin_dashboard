"""Step 11 phase A (P-11.01): the hosted client over recorded provider bodies and a fake
session - routing by criterion, retry and failover, Groq's pacing and daily cap, the keys.
No network."""

from __future__ import annotations

import json
import pathlib

import pytest

from factory.report import hosted, llm

FIX = pathlib.Path(__file__).resolve().parent / "fixtures" / "hosted"


class Resp:
    def __init__(self, code=200, body=None, text="", headers=None):
        self.status_code, self._b, self.text, self.headers = code, body, text, headers or {}

    def json(self):
        return self._b


class Session:
    def __init__(self, *answers):
        self.answers, self.sent = list(answers), []

    def post(self, url, json=None, headers=None, timeout=None):
        self.sent.append({"url": url, "model": json["model"], "payload": json})
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


def rec(name):
    return json.loads((FIX / f"{name}.json").read_text(encoding="utf-8"))


def client(*answers, routes=None):
    sleeps = []
    ticks = iter(range(0, 10**6, 20))        # the clock moves, so Groq's window expires
    c = hosted.HostedClient(pathlib.Path("."), routes=routes, session=Session(*answers),
                            sleep=sleeps.append, clock=lambda: next(ticks))
    c.slept = sleeps
    return c


def body(title="SlotProse", schema=llm.SlotProse, chars=10):
    return {"format": schema.model_json_schema(), "options": {"num_predict": 2000},
            "messages": [{"role": "system", "content": "s"},
                         {"role": "user", "content": "x" * chars}]}


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k-gem")
    monkeypatch.setenv("GROQ_API_KEY", "k-groq")


def test_roles_follow_the_gate_answers():
    assert hosted.ROUTES["writer"] == [("groq", "qwen/qwen3.8-27b"), ("gemini", "gemini-3.5-flash"),
                                       ("gemini", "gemini-3.5-flash-lite")]
    assert hosted.ROUTES["judge"][0] == ("groq", "openai/gpt-oss-120b")
    assert hosted.ROUTES["judge"][1:] == hosted.ROUTES["writer"][1:]
    assert hosted.ROUTES["judge_page"] == [("gemini", "gemini-3.5-flash-lite")]
    assert hosted.role_of(body()) == "writer"
    assert hosted.role_of(body(schema=llm.SlotRevision)) == "writer"
    assert hosted.role_of(body(schema=llm.CRITERION_OUT["LLM-03"])) == "judge_page"
    assert hosted.role_of(body(schema=llm.CRITERION_OUT["LLM-01"])) == "judge"
    assert hosted.role_of(body(schema=llm.Remediation)) == "judge"


def test_a_recorded_groq_body_runs_through_call_as_the_writer():
    c = client(Resp(200, rec("groq")))
    prose, meta = llm._call(c, kind="generate", system="s", user="u", output=llm.SlotProse,
                            phash="p")
    assert prose.text and meta["provider"] == "groq" and meta["done_reason"] == "stop"
    sent = c.http.sent[0]["payload"]
    assert sent["model"] == "qwen/qwen3.8-27b" and sent["temperature"] == 0
    assert sent["response_format"]["json_schema"]["schema"] == llm.SlotProse.model_json_schema()
    assert 1500 <= sent["max_completion_tokens"] <= 2000 * hosted.HEADROOM


def test_a_recorded_groq_body_routes_the_judge_and_records_its_model():
    c = client(Resp(200, rec("groq")))
    r = c.chat(body(schema=llm.CRITERION_OUT["LLM-01"]))
    assert r["provider"] == "groq" and r["model"] == "openai/gpt-oss-120b"
    assert c.http.sent[0]["payload"]["seed"] == 0
    assert "max_completion_tokens" in c.http.sent[0]["payload"]


def test_429_backs_off_then_succeeds_and_exhaustion_fails_over_to_gemini():
    c = client(Resp(429, text="slow"), Resp(200, rec("groq")))
    assert c.chat(body())["provider"] == "groq" and c.slept == [10.0]
    c = client(*[Resp(503, text="busy")] * hosted.ATTEMPTS, Resp(200, rec("gemini")))
    r = c.chat(body())
    assert r["provider"] == "gemini" and c.http.sent[-1]["model"] == "gemini-3.5-flash"


def test_retry_after_is_honoured_and_a_400_falls_through_unretried():
    c = client(Resp(429, text="slow", headers={"retry-after": "7"}), Resp(200, rec("groq")))
    c.chat(body())
    assert c.slept == [7.0]
    c = client(Resp(400, text="bad schema"), Resp(200, rec("gemini")))
    assert c.chat(body())["provider"] == "gemini" and len(c.http.sent) == 2


def test_a_gemini_daily_cap_retires_the_model_for_the_run():
    day = Resp(429, text="Generate content requests per day limit exceeded on Free Tier")
    c = client(*[Resp(503, text="x")] * hosted.ATTEMPTS, day, Resp(200, rec("gemini")))
    assert c.chat(body())["model"] == "gemini-3.5-flash-lite" or c.dead == {"gemini-3.5-flash"}
    assert "gemini-3.5-flash" in c.dead
    n = len(c.http.sent)
    c.answers = [Resp(503, text="x")] * hosted.ATTEMPTS + [Resp(200, rec("gemini"))]
    c.http.answers = c.answers
    c.chat(body())
    assert all(x["model"] != "gemini-3.5-flash" for x in c.http.sent[n:])


def test_groq_daily_cap_halts_the_stage_without_further_requests():
    cap = Resp(429, text="Rate limit reached ... tokens per day (TPD): Limit 200000")
    c = client(cap, routes={**hosted.ROUTES, "judge": hosted.ROUTES["judge"]})
    jb = body(schema=llm.CRITERION_OUT["LLM-01"])
    with pytest.raises(hosted.QuotaExhausted):
        c.chat(jb)
    n = len(c.http.sent)
    with pytest.raises(hosted.QuotaExhausted):          # no request, no retry
        c.chat(body())
    assert len(c.http.sent) == n and issubclass(hosted.QuotaExhausted, llm.LLMError)


def test_groq_calls_are_paced_to_the_minute_and_an_oversized_call_skips_groq():
    c = client()
    c.windows = {"m": [(0.0, 7000)]}
    ticks = iter([0.0, 0.0, 61.0])
    c._clock = lambda: next(ticks)
    c._pace(1200, "m")
    assert c.slept and c.slept[0] >= 1
    mid = body(schema=llm.CRITERION_OUT["LLM-01"], chars=3 * 2000)      # a ~2K-token prompt
    mid["options"]["num_predict"] = 4000
    c = client(Resp(200, rec("groq")))
    c.chat(mid)
    assert c.http.sent[0]["payload"]["max_completion_tokens"] == 5800   # 8000 - 2000 - 200
    big = body(schema=llm.CRITERION_OUT["LLM-01"], chars=3 * 7000)
    c = client(Resp(200, rec("gemini")))
    assert c.chat(big)["provider"] == "gemini"          # fell to the judge's Gemini backup
    assert len(c.http.sent) == 1


def test_a_missing_key_stops_the_client_and_no_key_is_recorded(monkeypatch, tmp_path):
    monkeypatch.delenv("GROQ_API_KEY")
    with pytest.raises(llm.LLMError, match="GROQ_API_KEY"):
        hosted.HostedClient(tmp_path)
    monkeypatch.setenv("GROQ_API_KEY", "k-groq")
    c = client(Resp(200, rec("gemini")))
    c.chat(body())
    assert "k-gem" not in json.dumps(c.header()) + json.dumps(c.calls)


def test_the_backend_switch(monkeypatch, tmp_path):
    monkeypatch.setenv("LLM_BACKEND", "nonsense")
    with pytest.raises(llm.LLMError, match="expected hosted or ollama"):
        hosted.client_for(tmp_path)
    monkeypatch.setenv("LLM_BACKEND", "hosted")
    assert hosted.client_for(tmp_path).backend == "hosted"


def test_a_groq_per_minute_429_waits_and_never_fails_over():
    c = client(*[Resp(429, text="Rate limit reached: tokens per minute (TPM)")] * 6,
               Resp(200, rec("groq")))
    r = c.chat(body())
    assert r["provider"] == "groq" and len(c.http.sent) == 7
    assert {x["model"] for x in c.http.sent} == {"qwen/qwen3.8-27b"} and c.slept == [10.0] * 6


def test_an_answer_cut_at_the_budget_is_an_error_that_fails_over():
    cut = json.loads(json.dumps(rec("groq")))
    cut["choices"][0]["finish_reason"] = "length"
    c = client(Resp(200, cut), Resp(200, rec("gemini")))
    assert c.chat(body())["provider"] == "gemini"
    c = client(Resp(200, cut), Resp(200, cut), Resp(200, cut))      # all cut: the cut stays
    assert c.chat(body())["done_reason"] == "length"


def test_keys_the_schema_forbids_are_pruned_and_counted():
    sch = llm.CRITERION_OUT["LLM-01"].model_json_schema()
    item = {"quoted_span": "a", "section_id": "s", "claimed_value": "1", "claimed_object": "o",
            "matched_field_id": None, "table_value": None, "match": "exact", "paragraph_index": 3}
    text, n = hosted.prune(json.dumps({"items": [item], "defects": []}), sch)
    assert n == 1 and "paragraph_index" not in text
    llm.CRITERION_OUT["LLM-01"].model_validate_json(text)
    assert hosted.prune("not json", sch) == ("not json", 0)
    assert hosted.prune('{"text": "x", "references_field_ids": []}',
                        llm.SlotProse.model_json_schema())[1] == 0
