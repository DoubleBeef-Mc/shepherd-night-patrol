#!/usr/bin/env python3
"""Night-patrol dashboard server: static page + /api/state + manual patrol
+ owner feedback (the agent's reflection loop).
POST /api/patrol triggers one patrol round in a background thread.
Safety: concurrent runs are rejected, a cooldown prevents spam, and the
manual run never opens a GitHub issue. Set PATROL_TOKEN to require an
X-Patrol-Token header on the trigger endpoint.
POST /api/feedback records one Useful / Not useful verdict per find;
fields are validated and clipped in agent.record_feedback, and repeat
votes from the same client for the same find are rejected.
POST /api/ask answers questions from patrol state only (Ask Shepherd),
rate-limited per client and globally so the public box cannot burn the
model quota. GET /api/patrol/status carries live stage/events progress.
POST /api/voice/brief speaks the morning brief and POST /api/voice/ask
transcribes a short recording into Ask Shepherd, both through the
Deepgram connector gateway (default in agent.py; TTS and STT both
verified live 2026-12-27, STT human-tested with a real recording);
disabled
they answer 503 voice_not_configured, never fake audio or transcripts.
Voice calls share a stricter rate limit (public quota guard)."""
import hashlib, json, os, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
STATE = ROOT / "data" / "state.json"
COOLDOWN_S = int(os.environ.get("PATROL_COOLDOWN_S", "300"))
_lock = threading.Lock()
_last_trigger = 0.0
_running = False
_last_error = None
_last_finished = None
_voted = set()  # (client hash, fingerprint) — one verdict per client per find
ASK_COOLDOWN_S = int(os.environ.get("ASK_COOLDOWN_S", "10"))
ASK_GLOBAL_PER_MIN = int(os.environ.get("ASK_GLOBAL_PER_MIN", "20"))
ASK_GLOBAL_PER_DAY = int(os.environ.get("ASK_GLOBAL_PER_DAY", "200"))
_ask_last = {}   # client hash -> last ask time
_ask_window = []  # global ask timestamps (60s sliding window)
_ask_day = []     # global ask timestamps (24h sliding window, quota guard)
_feedback_last = {}  # client hash -> [timestamps] (verdict spam guard)
VOICE_COOLDOWN_S = int(os.environ.get("VOICE_COOLDOWN_S", "15"))
VOICE_GLOBAL_PER_DAY = int(os.environ.get("VOICE_GLOBAL_PER_DAY", "60"))
VOICE_MAX_AUDIO = 2 * 1024 * 1024
_voice_last = {}   # client hash -> last voice call time
_voice_day = []    # global voice timestamps (24h quota guard)


def _parse_content_length(headers):
    """Content-Length as a safe int: missing/invalid/negative -> 0,
    so a malformed header can never crash a handler into a bare 500."""
    try:
        return max(0, int(headers.get("Content-Length") or 0))
    except (TypeError, ValueError):
        return 0


def _prune_client_map(mapping, now, max_age, cap=4096):
    """Bound per-client rate-limit maps on the public surface: drop
    entries older than their window once the map grows large."""
    if len(mapping) <= cap:
        return
    for key in [k for k, v in mapping.items()
                if not isinstance(v, (int, float)) or now - v > max_age]:
        mapping.pop(key, None)


def _profile_authorized(headers):
    """Owner-profile writes: open until PROFILE_TOKEN is set in the
    Sprite environment, then X-Profile-Token must match. The public
    dashboard can still be browsed and voted on either way."""
    token = os.environ.get("PROFILE_TOKEN", "")
    return not token or headers.get("X-Profile-Token") == token


def _live_state():
    """State file plus live truth the file cannot know: whether the
    fallback brain and Box are configured in THIS process, how stale
    the patrol data is, and whether profile writes are token-gated.
    Old patrol data must never misreport current configuration."""
    import agent
    if STATE.exists():
        try:
            state = json.loads(STATE.read_text(encoding="utf-8"))
        except Exception:
            state = {}
    else:
        state = {"stats": {}, "candidates": [], "deadlines": [],
                 "employees": [], "history": [], "alerts": []}
    if not isinstance(state, dict):
        state = {}
    for key in ("candidates", "recent_finds", "employees", "history",
                "bounties", "saved_finds", "watch_changes", "errors"):
        if not isinstance(state.get(key), list):
            state[key] = []
    if not isinstance(state.get("stats"), dict):
        state["stats"] = {}
    # Countdowns are live truth, not patrol-time truth: recompute
    # deadlines/alerts/watched offers for today (watch status comes
    # from the snapshot file inside agent.deadlines), so a state file
    # from yesterday never shows "2 days left" a day late — and a
    # state file that predates recent_finds still gets the watched
    # fallback on first pull, before any new patrol runs.
    try:
        live_deadlines = agent.deadlines()
        state["deadlines"] = live_deadlines
        state["alerts"] = agent.deadline_alerts(live_deadlines)
        state["watched_offers"] = agent.watched_offers(live_deadlines)
        state["stats"]["expiring_soon"] = sum(
            1 for d in live_deadlines if 0 <= d["days_left"] <= 7)
    except Exception:
        state.setdefault("watched_offers", [])
    brain = dict(state.get("brain") or {})
    brain["fallback_configured"] = bool(agent.FALLBACK_GATEWAY)
    brain.setdefault("status", "primary")
    state["brain"] = brain
    box = dict(state.get("box") or {})
    box.update(agent.box_status())
    if not box["configured"]:
        box.pop("url", None)
        box["uploaded"] = False
    state["box"] = box
    state["voice"] = agent.deepgram_status()
    state["freshness"] = agent.freshness(state)
    state["profile_protected"] = bool(os.environ.get("PROFILE_TOKEN", ""))
    return state


def _run_patrol():
    global _running, _last_error, _last_finished
    try:
        import agent
        agent.run_once(no_issue=True)
        _last_error = None
    except Exception as e:  # keep dashboard alive on patrol failure
        _last_error = str(e)[:300]
        print(f"manual patrol failed: {e}", flush=True)
        try:
            import agent
            agent.progress_event("brief", f"Patrol hit a snag: {_last_error}")
            agent.progress_finish("error")
        except Exception:
            pass
    finally:
        _running = False
        _last_finished = time.time()


class Handler(BaseHTTPRequestHandler):
    timeout = 60  # a stalled client must not pin a thread forever

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if getattr(self, "_head_only", False):
                return
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass  # visitor closed the tab; nothing to fix server-side

    def do_HEAD(self):
        self._head_only = True
        self.do_GET()

    def do_GET(self):
        try:
            self._get()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:  # labelled JSON, never a bare drop
            print(f"GET {self.path} failed: {e}", flush=True)
            self._send(500, {"error": "dashboard error",
                             "detail": str(e)[:200]})

    def _get(self):
        route = self.path.split("?")[0]
        if route in ("/", "/index.html"):
            self._send(200, (WEB / "index.html").read_bytes(),
                       "text/html; charset=utf-8")
        elif route == "/api/demo":
            import agent
            self._send(200, agent.demo_state())
        elif route == "/api/state":
            self._send(200, _live_state())
        elif route == "/api/reflection":
            import agent
            self._send(200, agent.reflect(save=False))
        elif route == "/api/patrol/status":
            try:
                import agent
                progress = agent.get_progress()
            except Exception:
                progress = {}
            self._send(200, {"running": _running,
                             "cooldown_s": COOLDOWN_S,
                             "last_error": _last_error,
                             "last_finished": _last_finished,
                             "seconds_since_trigger": round(time.time() - _last_trigger) if _last_trigger else None,
                             "stage": progress.get("stage", "idle"),
                             "crew": progress.get("crew"),
                             "sources_done": progress.get("sources_done", 0),
                             "sources_total": progress.get("sources_total", 0),
                             "events": progress.get("events", [])})
        elif route == "/api/calendar.ics":
            import agent
            body = agent.build_ics().encode()
            try:
                self.send_response(200)
                self.send_header("Content-Type",
                                 "text/calendar; charset=utf-8")
                self.send_header(
                    "Content-Disposition",
                    'attachment; filename="shepherd-deadlines.ics"')
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if not getattr(self, "_head_only", False):
                    self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass
        elif route == "/api/profile":
            import agent
            self._send(200, agent.load_profile())
        elif route == "/healthz":
            # Alive either way; the body says whether patrol data is
            # fresh, so a watchdog/monitor never mistakes stale for ok.
            fresh = _live_state()["freshness"]
            self._send(200, b"ok" if not fresh["stale"] else
                       f"stale: {fresh['label']}".encode(), "text/plain")
        else:
            self._send(404, {"error": "not found"})

    def _client_hash(self):
        return hashlib.sha256(
            (self.client_address[0] if self.client_address else "").encode()
        ).hexdigest()[:16]

    def _ask(self):
        length = _parse_content_length(self.headers)
        if length <= 0 or length > 4096:
            return self._send(413, {"error": "body too large"})
        try:
            entry = json.loads(self.rfile.read(length))
            if not isinstance(entry, dict):
                raise ValueError("object expected")
            question = str(entry.get("question") or "").strip()
        except Exception:
            return self._send(400, {"error": "invalid json"})
        if not question:
            return self._send(400, {"error": "question required"})
        if len(question) > 500:
            return self._send(413, {"error": "question too long (500 chars max)"})
        now = time.time()
        client = self._client_hash()
        with _lock:
            wait = ASK_COOLDOWN_S - (now - _ask_last.get(client, 0))
            if wait > 0:
                return self._send(429, {"error": "ask cooldown",
                                        "retry_in_s": round(wait) + 1})
            _ask_window[:] = [t for t in _ask_window if now - t < 60]
            if len(_ask_window) >= ASK_GLOBAL_PER_MIN:
                return self._send(429, {"error": "ask rate limit",
                                        "retry_in_s": 60})
            _ask_day[:] = [t for t in _ask_day if now - t < 86400]
            if len(_ask_day) >= ASK_GLOBAL_PER_DAY:
                return self._send(429, {"error": "ask daily limit",
                                        "retry_in_s": 3600})
            _prune_client_map(_ask_last, now, ASK_COOLDOWN_S)
            _ask_last[client] = now
            _ask_window.append(now)
            _ask_day.append(now)
        import agent
        if entry.get("demo"):
            state = agent.demo_state()
        else:
            # Live state: Ask sees today's countdowns and the watched
            # fallback even when the patrol file predates them.
            state = _live_state()
        # Model first inside ask_shepherd; local rules if the brain is down.
        # The question is untrusted input — the prompt says so explicitly.
        result = agent.ask_shepherd(question, state)
        self._send(200, result)


    def _voice_gate(self):
        """Shared voice rate limit. Returns True when the call may go."""
        now = time.time()
        client = self._client_hash()
        with _lock:
            wait = VOICE_COOLDOWN_S - (now - _voice_last.get(client, 0))
            if wait > 0:
                self._send(429, {"error": "voice cooldown",
                                 "retry_in_s": round(wait) + 1})
                return False
            _voice_day[:] = [t for t in _voice_day if now - t < 86400]
            if len(_voice_day) >= VOICE_GLOBAL_PER_DAY:
                self._send(429, {"error": "voice daily limit",
                                 "retry_in_s": 3600})
                return False
            _prune_client_map(_voice_last, now, VOICE_COOLDOWN_S)
            _voice_last[client] = now
            _voice_day.append(now)
        return True

    def _voice_brief(self):
        import agent
        if not agent.DEEPGRAM_GATEWAY:
            return self._send(503, {"error": "voice_not_configured",
                                    "voice": agent.deepgram_status()})
        if not self._voice_gate():
            return
        state = _live_state()
        text = agent.brief_speech_text(state)
        try:
            audio, ctype = agent.deepgram_speak(text)
        except Exception as e:
            return self._send(502, {"error": "voice_failed",
                                    "detail": str(e)[:200],
                                    "text": text})
        self._send(200, audio, ctype or "audio/mpeg")

    def _voice_ask(self):
        import agent
        if not agent.DEEPGRAM_GATEWAY:
            return self._send(503, {"error": "voice_not_configured",
                                    "voice": agent.deepgram_status()})
        length = _parse_content_length(self.headers)
        if length <= 0 or length > VOICE_MAX_AUDIO:
            return self._send(413, {"error": "audio too large (2 MB max)"})
        # Rate-limit before buffering the upload, not after.
        if not self._voice_gate():
            return
        audio = self.rfile.read(length)
        ctype = (self.headers.get("Content-Type") or "audio/webm")
        ctype = ctype.split(";")[0].strip() or "audio/webm"
        try:
            transcript = agent.deepgram_transcribe(audio, ctype)
        except Exception as e:
            return self._send(502, {"error": "transcription_failed",
                                    "detail": str(e)[:200]})
        if not transcript:
            return self._send(422, {"error": "no_speech_detected",
                                    "transcript": ""})
        state = _live_state()
        result = agent.ask_shepherd(transcript[:500], state)
        result["transcript"] = transcript
        result["voice"] = agent.deepgram_status()
        self._send(200, result)

    def _read_json(self, limit=8192):
        length = _parse_content_length(self.headers)
        if length <= 0:
            return {}
        if length > limit:
            return None
        try:
            entry = json.loads(self.rfile.read(length))
            return entry if isinstance(entry, dict) else None
        except Exception:
            return None

    def do_POST(self):
        try:
            self._post()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:  # labelled JSON, never a bare drop
            print(f"POST {self.path} failed: {e}", flush=True)
            self._send(500, {"error": "dashboard error",
                             "detail": str(e)[:200]})

    def _post(self):
        global _last_trigger, _running
        route = self.path.split("?")[0]
        if route == "/api/feedback":
            return self._feedback()
        if route == "/api/ask":
            return self._ask()
        if route == "/api/voice/brief":
            return self._voice_brief()
        if route == "/api/voice/ask":
            return self._voice_ask()
        if route == "/api/profile":
            if not _profile_authorized(self.headers):
                return self._send(401, {"error": "profile token required"})
            entry = self._read_json()
            if entry is None:
                return self._send(400, {"error": "invalid json"})
            import agent
            return self._send(200, {"profile": agent.save_profile(entry)})
        if route != "/api/patrol":
            return self._send(404, {"error": "not found"})
        token = os.environ.get("PATROL_TOKEN", "")
        if token and self.headers.get("X-Patrol-Token") != token:
            return self._send(401, {"error": "unauthorized"})
        # Optional owner profile rides along and personalizes scoring.
        # Parsed now, saved only once the trigger is accepted, so a
        # rejected (unauthorized / running / cooldown) request cannot
        # write the profile on its way out.
        entry = self._read_json()
        with _lock:
            now = time.time()
            if _running:
                return self._send(409, {"error": "patrol already running"})
            wait = COOLDOWN_S - (now - _last_trigger)
            if _last_trigger and wait > 0:
                return self._send(429, {"error": "cooldown", "retry_in_s": round(wait)})
            _last_trigger = now
            _running = True
        if entry and isinstance(entry.get("profile"), dict) \
                and _profile_authorized(self.headers):
            import agent
            agent.save_profile(entry["profile"])
        threading.Thread(target=_run_patrol, daemon=True).start()
        self._send(202, {"status": "patrol started", "opens_issue": False})

    def _feedback(self):
        length = _parse_content_length(self.headers)
        if length <= 0 or length > 8192:
            return self._send(413, {"error": "body too large"})
        try:
            entry = json.loads(self.rfile.read(length))
            if not isinstance(entry, dict):
                raise ValueError("object expected")
        except Exception:
            return self._send(400, {"error": "invalid json"})
        fp = str(entry.get("fp") or entry.get("url") or entry.get("title") or "")[:200]
        if not fp:
            return self._send(400, {"error": "fp required"})
        client = hashlib.sha256(
            (self.client_address[0] if self.client_address else "").encode()
        ).hexdigest()[:16]
        with _lock:
            now = time.time()
            recent = [t for t in _feedback_last.get(client, [])
                      if now - t < 60]
            if len(recent) >= 20:
                return self._send(429, {"error": "feedback rate limit",
                                        "retry_in_s": 60})
            if len(_feedback_last) > 4096:
                for key in [k for k, v in _feedback_last.items()
                            if not v or now - max(v) >= 60]:
                    _feedback_last.pop(key, None)
            _feedback_last[client] = recent + [now]
            if len(_voted) > 20000:
                _voted.clear()  # bound memory; reflection keeps the record
            if (client, fp) in _voted:
                return self._send(409, {"error": "already voted on this find"})
            _voted.add((client, fp))
        try:
            import agent
            if isinstance(entry.get("profile"), dict) \
                    and _profile_authorized(self.headers):
                agent.save_profile(entry["profile"])
            agent.record_feedback(entry)
            reflection = agent.reflect()
        except ValueError as e:
            with _lock:
                _voted.discard((client, fp))
            return self._send(400, {"error": str(e)})
        except Exception as e:
            with _lock:
                _voted.discard((client, fp))
            return self._send(500, {"error": str(e)[:200]})
        self._send(200, {"status": "recorded", "reflection": reflection})


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def serve(port=8080):
    print(f"Night Patrol dashboard http://0.0.0.0:{port}", flush=True)
    _Server(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    serve(int(os.environ.get("PORT", "8080")))
