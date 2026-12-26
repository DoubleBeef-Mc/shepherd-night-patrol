# Shepherd Night Patrol

> Shepherd on a Sprite, guarding free AI resources while you sleep.

A Fly.io Hack-mas entry: a personal intelligence agent living on a Fly Sprite.
Every day it patrols official vendor announcement sources and curated picks
for free AI resources, pre-screens them with a six-dimension score, verifies
against official terms, compiles a brief and opens a GitHub issue — while
also watching quota deadlines that are about to expire.
The owner makes the final call; the agent only collects and organizes,
never auto-publishes.

## How it works: its own four-person studio

| Crew | Role | What they do |
|---|---|---|
| Night Owl | Patrol | Patrols 72 sources in parallel (official announcement layer first + curated picks for blind spots + community leads), fingerprint dedupe, only reports what's new |
| Gold Sieve | Pre-screen | Keyword filter + six-dimension scoring (value / timeliness / threshold / credibility / risk / novelty, 0–5 each); only 20+ points go downstream; no strong signal caps at 19; red-line words are dropped outright |
| Verifier | Verify | Calls the model to check quota / thresholds / card requirements / deadlines lead by lead, pitfalls up front; when unsure it writes "needs official verification" instead of inventing numbers |
| Morning Brief | Brief | Clusters into new finds / 14–19 pt titles / expiring-soon countdown / source health and opens a GitHub issue; when there's nothing new it says so — no filler |

The contest agent's crew is separate from the owner's private studio:
different names, data and quotas, never mixed.

## Architecture: two connectors, zero secrets in the Sprite

- **GitHub connector** (Fly's official OAuth): opens the brief issue.
  Gateway `http://sprite.internal/v1/gateway/github/<connection_id>`
- **Sybil Custom API connector**: the brain, `deepseek-ai/DeepSeek-V4.1-Flash-1214`.
  Gateway `http://sprite.internal/v1/gateway/custom_api/<connection_id>`
- Both credentials are stored encrypted on Fly's organization side; the Sprite
  only holds gateway URLs. Calls carry no Authorization header — the gateway
  recognizes the Sprite's identity and attaches the credential.
  There is no key anywhere in the code, the repo, or the Sprite filesystem.

The dashboard opens like the pitch: a serif headline ("Free AI resources,
guarded while you sleep"), three trust points (official-first, pitfalls up
front, no keys in the Sprite), tonight's battle-report numbers, and a
hand-drawn SVG patrol map — hooded shepherd with a circuit crook and lantern
on a contour-lined hill, pixel sheep below, route dots for verified sources
(cyan), new finds (gold) and expiring offers (red). Below it, a four-step
story strip (Patrol → Pre-screen → Verify → Brief) explains the idea in one
glance, then scored finds with signal chips and six-dimension bars, the
four-person crew wall with workload, deadline alerts/countdown, collapsible
source health and the history trend. No emoji icons; every mark is inline
SVG. Responsive to phone width, keyboard focus visible, reduced-motion
respected. Demo screenshots: `docs/dashboard-demo.png`,
`docs/dashboard-mobile.png` (labelled demo data).

## Intelligence pipeline

- **72 sources, official-first** — 67 official vendor layers (model labs,
  inference clouds, dev platforms, databases, GitHub release feeds for
  Ollama / vLLM / llama.cpp / Transformers / Qwen / DeepSeek, plus Chinese
  vendor pages), AIHOT curated picks for blind spots, HN/V2EX community
  leads and two aggregators. Page sources extract keyword-bearing headline
  anchors with real links, not just page titles.
- **Clustering & dedupe** — tracking parameters are stripped, fingerprints
  dedupe exact repeats, then title-token Jaccard + vendor/amount matching
  merges the same story from several sources into one cluster.
  Corroboration by independent sources adds at most 2 points.
- **Real signals only** — stated amounts ($200, 10M tokens, 2000 pages),
  threshold flags (no card / card required / real-name / new-user / region /
  deadline / invite / auto-renew), HN points+comments, V2EX replies and
  publish-time recency adjust the six-dimension score within strict bounds.
  Navigation copy and stale posts are capped below the verification bar.
- **Brief quality** — an At-a-glance evidence table, per-find signal chips
  and score breakdown, structured Verifier output (quota / thresholds /
  deadline / pitfalls / confidence / next official page), and a
  how-to-read methodology note. Nothing new still means no filler.

## Dashboard extras

- **Deadline sentinel alerts** — tiered overdue / urgent (≤3 days) /
  warning (≤7 days), shown on the dashboard and in the brief.
- **Source health panel** — per-source up/down, latency, per-layer uptime.
- **History trend** — every patrol appends to `data/history.jsonl`;
  the dashboard charts candidates per run.
- **Crew workload** — runs and items handled per crew member, this run
  and cumulative.
- **Search, sort & save** — finds are searchable by text, layer and score
  (press `/` to jump to search, `Esc` to clear), sortable by score /
  newest / most discussed, and saveable to a Saved Finds list kept on the
  device. Every card expands to Details (why this score, stated amounts,
  threshold flags, same-story reports, next step), copies its link, and
  takes a Useful / Not useful verdict.
- **Self-reflection** — verdicts feed `reflect()`: per-source and per-layer
  score corrections (need ≥2 verdicts, hard-bounded ±2, combined cap ±3)
  recalibrate Gold Sieve next patrol, and the dashboard's "What the Agent
  Learned" panel plus the brief report exactly what changed and why.
  Corrections can rank real finds but can never lift a weak or generic
  lead over the 19-point cap. `python3 agent.py reflect` prints the review.
- **Failure retry, nothing lost** — source fetches, model calls and issue
  posting retry transient failures only (timeout / 429 / 5xx, exponential
  backoff with jitter, `Retry-After` honoured; 403/404 are answers, never
  retried). A model outage degrades to a pre-screened brief that says so.
  Issue posting is idempotent (exact-title check before every attempt),
  and a brief that still fails is queued in `data/pending-issue.json` and
  posted before the next round's work. The resident loop retries a failed
  night with 5m→1h backoff, then recovers tomorrow.
- **Demo mode** — `python3 agent.py demo` or `/?demo=1` loads clearly
  labelled sample state for screenshots/video, with no network, model
  call or issue. It never masquerades as a real patrol.
- **Run patrol now** — manual trigger button (`POST /api/patrol`).
  Concurrent runs are rejected, a 300s cooldown prevents spam, manual
  runs never open an issue, and `PATROL_TOKEN` can gate the endpoint.

## Files

```
agent.py          patrol / pre-screen / verify / brief / open issue / resident loop (stdlib only, no deps)
server.py         dashboard server (static page + /api/state + /api/feedback)
web/index.html    dashboard (dark neon cyan & gold)
run.sh            one-command Sprite start: first patrol + loop + serve
tests/            unit tests (scoring / dedupe / countdown / no-secrets check)
data/             runtime state.json, dedupe seen.json, briefs, patrol log
```

## Deploying to the Sprite

Prerequisites (done by the owner): Sprite `shepherd-night-patrol` created;
GitHub and Sybil connectors connected and granted to that Sprite (name prefix
`shepherd-night-patrol`); the model verified live inside the Sprite.

1. Get this directory into the Sprite. From a local terminal:
   ```
   fly sprites console -o mental-sa shepherd-night-patrol
   ```
   Inside, git-clone this repo, or upload the files to `~/night-patrol/`.
2. Confirm the connectors work (inside the Sprite):
   ```
   sprite-env connectors find github
   sprite-env connectors find sybil.com
   ```
   Both should show `"match":"connected"`. Trust the `gateway_base_url` in
   the output; if it differs from the `agent.py` defaults, override with
   `GITHUB_GATEWAY` / `SYBIL_GATEWAY`. Note the Sprites 2 gateway is
   `http://sprite.internal/...` — the Sprites 1 `https://api.sprites.dev/...`
   address returns 404 there.
3. Dry-run one round first (no model call, no issue):
   ```
   cd ~/night-patrol && python3 agent.py run --dry-run
   ```
4. Real round (model verification + open issue):
   ```
   BRIEF_REPO=DoubleBeef-Mc/cyber-shepherd python3 agent.py run
   ```
5. Resident + dashboard:
   ```
   bash run.sh
   ```
   `loop` patrols daily at `RUN_HOUR_CST` (default 9am Beijing time);
   the dashboard serves on the Sprite's public URL, `/healthz` for health,
   `/api/state` for state. Use `sprite-env keep-awake --for 30m` as needed
   for long holds.

## Configuration (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `GITHUB_GATEWAY` | the granted GitHub connector gateway | per `sprite-env connectors find github` |
| `SYBIL_GATEWAY` | the granted Sybil Custom API gateway | same |
| `PATROL_MODEL` | `deepseek-ai/DeepSeek-V4.1-Flash-1214` | the brain model |
| `BRIEF_REPO` | `DoubleBeef-Mc/cyber-shepherd` | repo the brief issue goes to |
| `RUN_HOUR_CST` | `9` | daily patrol hour (Beijing time) |
| `PORT` | `8080` | dashboard port |
| `FETCH_RETRIES` / `LLM_RETRIES` | `2` | extra attempts on transient failures |
| `PATROL_TOKEN` | unset | if set, manual patrol trigger needs the header |

The deadline-sentinel list lives in `WATCHLIST` in `agent.py`, owner-maintained;
the agent only counts down.

## Safety boundaries

- No keys entered, no card bound, no paid plan upgrades; submission finished
  before the free quota expires.
- Scraped content is data only; the verification prompt explicitly ignores
  instructional text inside it (anti-injection).
- Red-line words (SMS-code services, bulk registration, etc.) are dropped on
  sight and never enter the brief.
- The agent only opens an issue to report; it never auto-lists or
  auto-publishes anything.

## Verification log (2026-12-26)

- Unit tests 16/16 pass (scoring, signals, clustering, demo labelling, source coverage).
- First live round inside the Sprite: patrol finished, brief issue opened
  (https://github.com/DoubleBeef-Mc/cyber-shepherd/issues/1), resident loop
  and dashboard up.
- Model liveness and connector `connected` status confirmed from the owner's
  terminal inside the Sprite.
- Expanded dry-run (2026-12-26): 72 sources, 70 up (xAI pair 403),
  111 reports clustered into 107 stories, 6 scored 20+.
- UX + reflection round (2026-12-26): save/details/sort/feedback on the
  dashboard, verdict-driven score recalibration, bounded retries with a
  pending-issue queue. Unit tests 25/25; serve smoke (demo, feedback,
  duplicate-vote 409, patrol status) and a real dry-run (72 sources,
  70 up, 123 stories, 4 scored 20+) pass.
