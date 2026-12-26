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
