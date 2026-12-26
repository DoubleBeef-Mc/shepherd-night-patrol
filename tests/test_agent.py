import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import agent


def test_score_strong_free_offer():
    s = agent.score({"title": "某平台免费额度上线，免绑卡领 100 美元 credits"}, "Official")
    assert s and s["total"] >= 20


def test_score_redline_dropped():
    assert agent.score({"title": "批量注册免费额度接码"}, "Community") is None


def test_score_no_keyword_dropped():
    assert agent.score({"title": "今天天气不错"}, "Official") is None


def test_fingerprint_stable_and_dedupes():
    a = {"title": "Free Tier Launch!", "url": "https://x.example/a"}
    b = {"title": "free tier launch", "url": "https://x.example/a"}
    assert agent.fingerprint(a) == agent.fingerprint(b)


def test_deadlines_sorted():
    dl = agent.deadlines()
    assert dl == sorted(dl, key=lambda x: x["days_left"])
    assert all("days_left" in d for d in dl)


def test_brief_no_candidates_no_padding():
    brief = agent.build_brief([], [{"source": "x", "ok": True}], None, [])
    assert "Nothing new" in brief and "No filler" in brief


def test_employees_are_contest_studio():
    names = [e["name"] for e in agent.EMPLOYEES]
    assert names == ["Night Owl", "Gold Sieve", "Verifier", "Morning Brief"]
    # Strictly separate from the owner's private studio crew
    assert not set(names) & {"阿深", "小智", "麦麦", "尼莫", "七哥", "小迪"}


def test_no_keys_in_config():
    # Only gateway URLs in code; no key-shaped strings
    src = Path(agent.__file__).read_text(encoding="utf-8")
    for bad in ["sk-", "Bearer ", "api_key =", "API_KEY ="]:
        assert bad not in src, bad


def test_deadline_alerts_tiers():
    dl = [{"title": "a", "deadline": "2026-12-27", "url": "u", "days_left": 1},
          {"title": "b", "deadline": "2027-01-01", "url": "u", "days_left": 6},
          {"title": "c", "deadline": "2027-02-01", "url": "u", "days_left": 37},
          {"title": "d", "deadline": "2026-12-20", "url": "u", "days_left": -6}]
    levels = {a["title"]: a["level"] for a in agent.deadline_alerts(dl)}
    assert levels == {"a": "urgent", "b": "warning", "d": "overdue"}


def test_source_health_summary():
    health = [{"source": "x", "layer": "Official", "ok": True, "status": 200, "ms": 100},
              {"source": "y", "layer": "Official", "ok": False, "status": 403, "ms": 50},
              {"source": "z", "layer": "Curated", "ok": True, "status": 200, "ms": 300}]
    sh = agent.source_health_summary(health)
    assert sh["uptime_pct"] == 67 and len(sh["down"]) == 1
    assert sh["slowest"][0]["source"] == "z"


def test_workload_stats():
    emps = agent.workload_stats([1, 2], [1] * 26, [1],
                                 [{"candidates": 10, "top": 3}])
    by_id = {e["id"]: e["workload"] for e in emps}
    assert by_id["night-owl"]["handled_this_run"] == 26
    assert by_id["gold-sieve"]["handled_total"] == 12
    assert by_id["verifier"]["runs"] == 2


def test_canonical_url_strips_tracking():
    a = agent.canonical_url("https://x.example/a/?utm_source=hn&ref=1#frag")
    b = agent.canonical_url("https://x.example/a")
    assert a == b


def test_signals_amounts_flags_no_card():
    sig = agent.enrich_signals(
        {"title": "Free 10M tokens and $200 credits, no credit card required"})
    assert "10M tokens" in sig["amounts"]
    assert "no_card" in sig["flags"] and "card_required" not in sig["flags"]


def test_clustering_merges_same_story():
    base = {"dims": {}, "signals": agent.enrich_signals({"title": "x"})}
    cands = [
        {**base, "title": "Cloudflare launches free tier credits for developers",
         "url": "https://a.example/1", "source": "Cloudflare Blog",
         "layer": "Official", "total": 22.0},
        {**base, "title": "Cloudflare free tier credits now available to developers",
         "url": "https://b.example/2", "source": "AIHOT Picks",
         "layer": "Curated", "total": 20.0},
        {**base, "title": "Modal startup credits program opens applications",
         "url": "https://c.example/3", "source": "Modal Blog",
         "layer": "Official", "total": 21.0},
    ]
    clusters = agent.cluster_candidates(cands)
    assert len(clusters) == 2
    merged = [c for c in clusters if c["cluster_size"] == 2][0]
    assert merged["corroboration"] == 1 and merged["total"] > 22.0


def test_demo_state_is_labelled():
    state = agent.demo_state()
    assert state["demo"] is True
    assert state["stats"]["sources"] == len(agent.SOURCES)
    assert "At a glance" in state["brief"]


def test_source_count_expanded_official_first():
    official = [s for s in agent.SOURCES if s[1] == "Official"]
    assert len(agent.SOURCES) >= 70 and len(official) >= 60


# ---- failure retry / reflection (2026-12-26 UX round) ----
import io, json as _json, urllib.error


class _Resp:
    def __init__(self, status=200, body=b"ok"):
        self.status, self._body, self.headers = status, body, {}
    def read(self, n=-1):
        return self._body
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False


def _http_error(code):
    return urllib.error.HTTPError("https://x.example", code, "err", {}, io.BytesIO(b""))


def test_fetch_retries_transient_then_succeeds(monkeypatch):
    calls = {"n": 0}
    def fake(req, timeout=15):
        calls["n"] += 1
        if calls["n"] < 3:
            raise _http_error(503)
        return _Resp(200, b"hello")
    monkeypatch.setattr(agent.urllib.request, "urlopen", fake)
    status, body, ms, attempts = agent.fetch("https://x.example", sleep=lambda s: None)
    assert status == 200 and body == b"hello" and attempts == 3


def test_fetch_never_retries_403(monkeypatch):
    calls = {"n": 0}
    def fake(req, timeout=15):
        calls["n"] += 1
        raise _http_error(403)
    monkeypatch.setattr(agent.urllib.request, "urlopen", fake)
    status, body, ms, attempts = agent.fetch("https://x.example", sleep=lambda s: None)
    assert status == 403 and attempts == 1 and calls["n"] == 1


def test_llm_retries_429(monkeypatch):
    calls = {"n": 0}
    payload = _json.dumps({"choices": [{"message": {"content": "收到"}}]}).encode()
    def fake(req, timeout=120):
        calls["n"] += 1
        if calls["n"] == 1:
            raise _http_error(429)
        return _Resp(200, payload)
    monkeypatch.setattr(agent.urllib.request, "urlopen", fake)
    monkeypatch.setattr(agent, "log", lambda *a, **k: None)
    assert agent.llm([{"role": "user", "content": "hi"}], sleep=lambda s: None) == "收到"
    assert calls["n"] == 2


def test_verify_degrades_when_model_down(monkeypatch):
    def boom(messages, max_tokens=4000):
        raise RuntimeError("gateway down")
    monkeypatch.setattr(agent, "llm", boom)
    monkeypatch.setattr(agent, "log", lambda *a, **k: None)
    cand = {"title": "Free credits launch", "url": "https://x.example",
            "source": "S", "layer": "Official", "total": 24.0,
            "signals": agent.enrich_signals({"title": "Free credits"}),
            "cluster_size": 1, "cluster_sources": ["S"]}
    text, top, error = agent.verify_and_brief([cand])
    assert text is None and len(top) == 1 and "gateway down" in error
    brief = agent.build_brief([cand], [{"source": "S", "ok": True, "layer": "Official"}],
                              None, top, verified_error=error)
    assert "Verifier unavailable" in brief


def test_reflection_learns_bounded_adjustments():
    fb = ([{"vote": "useful", "source": "Good Blog", "layer": "Official"}] * 3
          + [{"vote": "not_useful", "source": "Hype Feed", "layer": "Community"}] * 2
          + [{"vote": "useful", "source": "One Off", "layer": "Curated"}])
    r = agent.reflect(feedback=fb, save=False)
    assert r["adjustments"]["sources"]["Good Blog"] == 2.0
    assert r["adjustments"]["sources"]["Hype Feed"] == -2.0
    assert "One Off" not in r["adjustments"]["sources"]  # needs >=2 verdicts
    assert r["feedback"]["precision"] == 0.67
    assert any("Good Blog" in n for n in r["notes"])


def test_adjustment_ranks_but_never_invents_a_find():
    adj = {"sources": {"Good Blog": 2.0}, "layers": {"Official": 2.0}}
    strong = agent.score({"title": "Free tier credits launch, no credit card"},
                         "Official", source="Good Blog", adjustments=adj)
    plain = agent.score({"title": "Free tier credits launch, no credit card"},
                        "Official", source="Good Blog")
    assert strong["total"] > plain["total"] and strong["adjustment"] == 3.0  # capped
    weak = agent.score({"title": "A free webinar about design systems and tools"},
                       "Official", source="Good Blog", adjustments=adj)
    assert weak is None or weak["total"] <= 19  # weak signal stays capped


def test_feedback_validation_and_pending_queue(tmp_path, monkeypatch):
    monkeypatch.setattr(agent, "FEEDBACK_FILE", tmp_path / "feedback.jsonl")
    monkeypatch.setattr(agent, "PENDING_ISSUE_FILE", tmp_path / "pending.json")
    monkeypatch.setattr(agent, "DATA", tmp_path)
    row = agent.record_feedback({"vote": "useful", "fp": "abc", "title": "x" * 500,
                                 "source": "S", "layer": "Official", "total": 22})
    assert len(row["title"]) == 220
    try:
        agent.record_feedback({"vote": "meh"})
        raise AssertionError("bad vote accepted")
    except ValueError:
        pass
    agent.save_pending_issue("Brief 2026-12-26", "body", "boom")
    assert agent.load_pending_issue()["title"] == "Brief 2026-12-26"
    agent.clear_pending_issue()
    assert agent.load_pending_issue() is None


def test_open_issue_dedupes_existing(monkeypatch):
    posts = {"n": 0}
    def fake(req, timeout=60):
        if req.get_method() == "GET":
            return _Resp(200, _json.dumps(
                [{"title": "Brief X", "html_url": "https://github.com/o/r/issues/9"}]).encode())
        posts["n"] += 1
        return _Resp(201, b"{}")
    monkeypatch.setattr(agent.urllib.request, "urlopen", fake)
    issue = agent.open_issue("Brief X", "body", sleep=lambda s: None)
    assert issue["html_url"].endswith("/issues/9") and posts["n"] == 0


def test_loop_retry_delay_backoff():
    assert agent.loop_retry_delay(0) == 300
    assert agent.loop_retry_delay(1) == 600
    assert agent.loop_retry_delay(99) == 3600
