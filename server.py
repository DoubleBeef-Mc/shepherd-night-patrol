#!/usr/bin/env python3
"""Night-patrol dashboard server: static page + /api/state + manual patrol
+ owner feedback (the agent's reflection loop).
POST /api/patrol triggers one patrol round in a background thread.
Safety: concurrent runs are rejected, a cooldown prevents spam, and the
manual run never opens a GitHub issue. The trigger stays public by
default (judges must be able to run a patrol) behind the cooldown;
set PATROL_TOKEN to require an X-Patrol-Token header instead — that
locks the demo button for everyone without the token. Owner-profile
writes are the opposite default: locked unless PROFILE_TOKEN is set
and presented. All POSTs check Origin/Sec-Fetch-Site and
Content-Type, so other sites cannot drive this dashboard cross-site. A run stuck past
PATROL_STUCK_S (default 720s) is released automatically by the status
and trigger endpoints (2026-12-27: one patrol hung 110 minutes and
locked the trigger until restart); the zombie thread's generation
token is invalidated so it cannot clear or overwrite the next run.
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
import hashlib, hmac, json, os, threading, time
from urllib.parse import urlparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
STATE = ROOT / "data" / "state.json"
COOLDOWN_S = int(os.environ.get("PATROL_COOLDOWN_S", "300"))
_lock = threading.Lock()
_last_trigger = 0.0
_running = False
_running_since = None  # epoch seconds when the current run started
_generation = 0        # increments per run; doubles as the run token
_last_error = None
_last_finished = None
_voted = set()  # (client hash, fingerprint) — one verdict per client per find
ASK_COOLDOWN_S = int(os.environ.get("ASK_COOLDOWN_S", "10"))
ASK_GLOBAL_PER_MIN = int(os.environ.get("ASK_GLOBAL_PER_MIN", "20"))
ASK_GLOBAL_PER_DAY = int(os.environ.get("ASK_GLOBAL_PER_DAY", "200"))
ASK_CLIENT_PER_DAY = int(os.environ.get("ASK_CLIENT_PER_DAY", "50"))
_ask_client_day = {}  # client hash -> [timestamps] (anti quota-grab)
_ask_last = {}   # client hash -> last ask time
_ask_window = []  # global ask timestamps (60s sliding window)
_ask_day = []     # global ask timestamps (24h sliding window, quota guard)
_feedback_last = {}  # client hash -> [timestamps] (verdict spam guard)
VOICE_COOLDOWN_S = int(os.environ.get("VOICE_COOLDOWN_S", "15"))
VOICE_GLOBAL_PER_DAY = int(os.environ.get("VOICE_GLOBAL_PER_DAY", "60"))
VOICE_MAX_AUDIO = 2 * 1024 * 1024
VOICE_CLIENT_PER_DAY = int(os.environ.get("VOICE_CLIENT_PER_DAY", "20"))
_voice_client_day = {}  # client hash -> [timestamps] (anti quota-grab)
_voice_last = {}   # client hash -> last voice call time
_voice_day = []    # global voice timestamps (24h quota guard)
# Dashboard is inline script/style + blob audio; CSP allows exactly
# that and nothing framed, based, or form-posted elsewhere. Mic is
# same-origin only (Ask by voice), camera/geolocation off.
_SECURITY_HEADERS = (
    ("Content-Security-Policy",
     "default-src 'self'; script-src 'unsafe-inline'; "
     "style-src 'unsafe-inline'; img-src 'self' data:; "
     "media-src 'self' blob:; connect-src 'self'; "
     "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"),
    ("X-Frame-Options", "DENY"),
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "same-origin"),
    ("Permissions-Policy",
     "microphone=(self), camera=(), geolocation=()"),
)
_reflection_cache = {"key": None, "value": None}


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


def _token_matches(headers, env_name, header_name):
    token = os.environ.get(env_name, "")
    presented = headers.get(header_name) or ""
    return bool(token) and hmac.compare_digest(presented, token)


def _profile_authorized(headers):
    """Owner-profile writes are locked by default (2026-12-28 audit:
    anyone could rewrite the owner profile). They need PROFILE_TOKEN
    set in the Sprite environment AND a matching X-Profile-Token
    header; unset means writes stay disabled, profile lives on the
    owner's device only. Browsing/voting/Ask stay public either way."""
    return _token_matches(headers, "PROFILE_TOKEN", "X-Profile-Token")


def _post_allowed(headers, route):
    """CSRF guard for every POST. Browsers always send Origin on POST,
    so a present Origin must be same-host; Sec-Fetch-Site, when sent,
    must be same-origin/none. No Origin at all = non-browser client
    (curl, health checks) — allowed, rate limits still apply.
    Content-Type must match the route, so a cross-site form post
    (urlencoded/multipart) can never reach a JSON endpoint."""
    origin = headers.get("Origin") or ""
    if origin:
        host = headers.get("Host") or ""
        if urlparse(origin).netloc.lower() != host.lower():
            return False, "cross-site origin rejected"
    fetch_site = (headers.get("Sec-Fetch-Site") or "").lower()
    if fetch_site and fetch_site not in ("same-origin", "none"):
        return False, "cross-site request rejected"
    ctype = (headers.get("Content-Type") or "").split(";")[0].strip().lower()
    if route == "/api/voice/ask":
        if not (ctype.startswith("audio/") or ctype == "application/octet-stream"):
            return False, "audio content-type required"
    elif route == "/api/voice/brief":
        if ctype and ctype != "application/json":
            return False, "json content-type required"
    elif ctype != "application/json":
        return False, "json content-type required"
    return True, ""


def _client_day_ok(store, client, now, cap):
    """Per-client daily sub-quota inside the global pool: one client
    cannot grab the whole day's Ask/voice budget before judges wake
    up. Caps are generous (50 Ask / 20 voice) so a shared proxy IP
    still leaves a usable demo. Caller holds _lock; returns True and
    records the hit when allowed."""
    hits = [t for t in store.get(client, []) if now - t < 86400]
    if len(hits) >= cap:
        store[client] = hits
        return False
    if len(store) > 4096:
        for key in [k for k, v in store.items()
                    if not v or now - max(v) >= 86400]:
            store.pop(key, None)
    store[client] = hits + [now]
    return True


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
    state["candidates"] = [c for c in state["candidates"]
                           if isinstance(c, dict)
                           and agent.displayable_candidate(c)]
    if not agent.valid_brief_issue_url(state.get("issue_url")):
        state["issue_url"] = None
        for row in reversed(state.get("history") or []):
            if isinstance(row, dict) and agent.valid_brief_issue_url(
                    row.get("issue_url")):
                state["issue_url"] = row["issue_url"]
                break
    state["voice"] = agent.deepgram_status()
    state["freshness"] = agent.freshness(state)
    state["profile_protected"] = True  # locked unless token presented
    return state


def _stuck_after_s():
    """Seconds after which a running patrol is declared stuck and
    released (PATROL_STUCK_S, default 720 = run_once's 600s budget
    plus slack). Read at call time so env/tests can tune it."""
    try:
        value = float(os.environ.get("PATROL_STUCK_S", ""))
    except (TypeError, ValueError):
        return 720.0
    return value if value > 0 else 720.0


def _check_stuck(now=None):
    """Self-heal a hung patrol: if the current run has been running
    past PATROL_STUCK_S, release _running, record the timeout, finish
    progress as error, and invalidate the run's token so the zombie
    thread cannot overwrite state or clear the next run's flags when
    it eventually returns. Returns True when a run was released."""
    global _running, _running_since, _last_error, _last_finished
    now = time.time() if now is None else now
    with _lock:
        if not _running or not _running_since:
            return False
        stuck_for = now - _running_since
        if stuck_for <= _stuck_after_s():
            return False
        generation = _generation
        _running = False
        _running_since = None
        _last_finished = now
        _last_error = (f"patrol timed out after {int(stuck_for)}s "
                       f"(generation {generation}); stuck run released")
        # Invalidate + progress-finish while still holding _lock, so a
        # new trigger cannot start (and be finished-over) in between.
        try:
            import agent
            agent.invalidate_run_token(generation)
            agent.progress_event("brief", f"Patrol hit a snag: {_last_error}")
            agent.progress_finish("error")
        except Exception:
            pass
        print(f"released stuck patrol generation {generation} "
              f"after {int(stuck_for)}s", flush=True)
        return True


def _run_patrol(generation=None):
    global _running, _running_since, _last_error, _last_finished
    try:
        import agent
        agent.run_once(no_issue=True, run_token=generation)
        with _lock:
            # Still-current AND still-running: a stuck-released zombie
            # must not erase the timeout record by finishing late.
            if generation == _generation and _running:
                _last_error = None
    except Exception as e:  # keep dashboard alive on patrol failure
        print(f"manual patrol failed: {e}", flush=True)
        with _lock:
            current = generation == _generation and _running
            if current:
                _last_error = str(e)[:300]
        if current:  # a zombie's failure must not finish the new run
            try:
                import agent
                agent.progress_event(
                    "brief", f"Patrol hit a snag: {str(e)[:300]}")
                agent.progress_finish("error")
            except Exception:
                pass
    finally:
        with _lock:
            # Only the current generation owns the flags; a superseded
            # zombie finishing late must not clear the new patrol.
            if generation == _generation and _running:
                _running = False
                _running_since = None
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
            for name, value in _SECURITY_HEADERS:
                self.send_header(name, value)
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
            # Cache on the feedback file's mtime/size: repeat polls
            # never re-parse the file, a new vote invalidates at once.
            try:
                st = agent.FEEDBACK_FILE.stat()
                key = (st.st_mtime_ns, st.st_size)
            except Exception:
                key = None
            if _reflection_cache["key"] != key \
                    or _reflection_cache["value"] is None:
                _reflection_cache["value"] = agent.reflect(save=False)
                _reflection_cache["key"] = key
            self._send(200, _reflection_cache["value"])
        elif route == "/api/patrol/status":
            _check_stuck()  # a hung run releases itself on status poll
            try:
                import agent
                progress = agent.get_progress()
            except Exception:
                progress = {}
            with _lock:
                running, running_since = _running, _running_since
                generation, last_error = _generation, _last_error
                last_finished = _last_finished
            self._send(200, {"running": running,
                             "running_since": running_since,
                             "generation": generation,
                             "cooldown_s": COOLDOWN_S,
                             "last_error": last_error,
                             "last_finished": last_finished,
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
                for name, value in _SECURITY_HEADERS:
                    self.send_header(name, value)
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
            if not _client_day_ok(_ask_client_day, client, now,
                                  ASK_CLIENT_PER_DAY):
                return self._send(429, {"error": "ask client daily limit",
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
            if not _client_day_ok(_voice_client_day, client, now,
                                  VOICE_CLIENT_PER_DAY):
                self._send(429, {"error": "voice client daily limit",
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
        global _last_trigger, _running, _running_since, _generation
        route = self.path.split("?")[0]
        allowed, why = _post_allowed(self.headers, route)
        if not allowed:
            return self._send(403, {"error": why})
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
        if os.environ.get("PATROL_TOKEN", "") and not _token_matches(
                self.headers, "PATROL_TOKEN", "X-Patrol-Token"):
            return self._send(401, {"error": "unauthorized"})
        # Optional owner profile rides along and personalizes scoring.
        # Parsed now, saved only once the trigger is accepted, so a
        # rejected (unauthorized / running / cooldown) request cannot
        # write the profile on its way out.
        entry = self._read_json()
        # A hung run releases itself here too, and the trigger that
        # released it is not punished with the spam cooldown.
        released_stuck = _check_stuck()
        with _lock:
            now = time.time()
            if _running:
                return self._send(409, {"error": "patrol already running"})
            wait = COOLDOWN_S - (now - _last_trigger)
            if _last_trigger and wait > 0 and not released_stuck:
                return self._send(429, {"error": "cooldown", "retry_in_s": round(wait)})
            _last_trigger = now
            _running = True
            _running_since = now
            _generation += 1
            generation = _generation
            # Claim the token now (under _lock) so a stuck-release
            # before the thread starts still invalidates this run.
            import agent
            agent.set_active_run_token(generation)
        if entry and isinstance(entry.get("profile"), dict) \
                and _profile_authorized(self.headers):
            import agent
            agent.save_profile(entry["profile"])
        threading.Thread(target=_run_patrol, args=(generation,),
                         daemon=True).start()
        self._send(202, {"status": "patrol started", "opens_issue": False,
                         "generation": generation})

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
