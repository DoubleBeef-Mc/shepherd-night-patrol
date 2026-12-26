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
