# Shepherd Night Patrol

[![CI](https://github.com/DoubleBeef-Mc/shepherd-night-patrol/actions/workflows/ci.yml/badge.svg)](https://github.com/DoubleBeef-Mc/shepherd-night-patrol/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-gold.svg)](LICENSE)
[![Fly Hack-mas](https://img.shields.io/badge/Fly-Hack--mas%202026-2dd4ee.svg)](https://fly.io/hackmas/)

> Shepherd on a Sprite, guarding free AI resources while you sleep.

![Shepherd Night Patrol live dashboard on its Sprite](docs/dashboard-live.svg)

_Live dashboard, patrolled 2026-12-27. Static demo below uses labelled demo data._

**Try it:** open the [static demo](https://doublebeef-mc.github.io/shepherd-night-patrol/)
(labelled demo data, same dashboard) or run `python3 agent.py serve` and
visit `/?demo=1`. Judges: add `?tour=1` for the 60-second guided tour.

A Fly.io Hack-mas entry: a personal intelligence agent living on a Fly Sprite.
Every day it patrols official vendor announcement sources and curated picks
for free AI resources, pre-screens them with a six-dimension score, verifies
against official terms, compiles a brief and opens a GitHub issue — while
also watching quota deadlines that are about to expire.
Free resources first, paid bounties on the side: a light side-patrol also
scans paid GitHub bounties and flags the few worth a look.
The owner makes the final call; the agent only collects and organizes,
never auto-publishes.

## How it works: its own four-person studio

| Crew | Role | What they do |
|---|---|---|
| Night Owl | Patrol | Patrols 78 sources in parallel (official announcement layer first + official X accounts + curated picks for blind spots + community leads), fingerprint dedupe, only reports what's new |
| Gold Sieve | Pre-screen | Six-dimension scoring (value / timeliness / threshold / credibility / risk / novelty, 0–5 each) behind a relevance hard gate: no real offer signal (free quota / credits / tokens / trial), marketing catalogue copy, or an offer-free blog post caps at 19 no matter how official; at most 2 finds per vendor enter verification; red-line words are dropped outright |
| Verifier | Verify | Fetches each 20+ lead's official page plus its pricing/terms links, quotes evidence sentences verbatim, and only then asks the model to judge from that evidence: English one-line summary, quota, confidence, pitfalls, deadline. No evidence or no model means extractive, clearly-labelled unverified — never invented numbers |
| Morning Brief | Brief | Clusters into new finds / 14–19 pt titles / expiring-soon countdown / source health and opens a GitHub issue; when there's nothing new it says so — no filler. It also reads the owner's `approve` / `dismiss` / `save` commands from brief-issue comments and executes them |

The contest agent's crew is separate from the owner's private studio:
different names, data and quotas, never mixed.

## Architecture: connectors only, zero secrets in the Sprite

![Architecture](docs/architecture.svg)

- **GitHub connector** (Fly's official OAuth): opens the brief issue and
  reads owner commands back.
  Gateway `http://sprite.internal/v1/gateway/github/<connection_id>`
- **Brain connectors** (Custom API): primary Sybil
  (`deepseek-ai/DeepSeek-V4.1-Flash-1214`) with an automatic failover
  chain to the dl.new fallback gateway (Custom API connector, Base URL
  `https://api.dl.new/v1`, model `deepseek/deepseek-v4.1-flash-1214`;
  connected, granted to this Sprite and verified live 2026-12-27 —
  `/models` listed the model and chat/completions answered) so an
  expired free preview never leaves the agent brainless. The fallback
  gateway is the `FALLBACK_GATEWAY` default in `agent.py` (connection-id
  suffix included; re-creating the connector means updating it). The brief and
  dashboard report which brain answered: primary / fallback / degraded.
- **Pinecone connector** (Hack-mas partner connector, connected):
  vector memory on the Documents API. The index
  `shepherd-night-patrol` (Starter plan, serverless AWS us-east-1) has an
  `embedding` dense-vector field (1024-dim, cosine) plus a full-text
  `title` field. The Fly connector does not support hosted embedding
  (verified on the Sprite 2026-12-26: `POST /inference/embed` returns
  403 "endpoint is not supported by the Pinecone connector"), so every
  find is embedded locally with deterministic hashed TF vectors
  (feature hashing, 1024-dim, L2-normalized — a lexical similarity
  approximation, not a neural embedding model) and upserted as a
  document through the connector gateway at
  `/indexes/shepherd-night-patrol/namespaces/__default__/documents/upsert`
  (search likewise under `.../documents/search`; namespace travels in
  the path, per the connector usage snippet). The gateway URL must carry
  the connection-id suffix — the bare `.../gateway/pinecone` 404s
  (verified on the Sprite); the id is not a secret, and re-creating the
  connector means updating the suffix or overriding `PINECONE_GATEWAY`.
  Gateway base `http://sprite.internal/v1/gateway/pinecone/AddRHclFqjULvYBW-5jsMA`
  with header `X-Pinecone-Api-Version: 2026-10`, namespace
  `__default__`. Ask Shepherd
  retrieves past finds with a dense-vector `score_by` search and new
  finds that repeat an earlier story are flagged. The gateway counts as
  configured only when `PINECONE_GATEWAY` is set explicitly (the Sprite
  start command does), so a local run never claims the Pinecone backend;
  unconfigured or unreachable, a local TF-IDF index serves the same
  interface and the dashboard labels the backend (`pinecone` / `local`).
- **Box connector** (Hack-mas partner connector, verified live
  2026-12-27): each patrol archives the brief as `brief-YYYY-MM-DD.md`
  in a `Shepherd Night Patrol` folder in the owner's Box, and the
  brief/dashboard link the file (first live upload:
  `brief-2026-12-27.md`, https://app.box.com/file/2681866026077).
  Uploads go through the gateway at
  `<BOX_GATEWAY>/upload/files/content` — the connector's upload path,
  not `2.0/files/content` — as multipart with the `attributes` part
  before the `file` part (Box rejects `metadata_after_file_contents`
  otherwise). Folder lookup/create uses `<BOX_GATEWAY>/2.0/folders`;
  a same-day re-run first checks the folder for the same-name file and
  uploads a new version of it directly (a 409 conflict response is only
  a fallback), a transient 5xx is retried once, and failures report the
  status code plus a response-body snippet. The
  gateway is the default in `agent.py` (connection-id suffix included,
  not a secret — the Box credential stays in Fly); override with
  `BOX_GATEWAY`, or set it empty to disable, in which case the
  dashboard honestly shows "Box archive · not configured" and the
  patrol is unaffected. A Box failure is reported, never fatal.
- **Deepgram connector** (Hack-mas partner connector, TTS and STT
  verified live 2026-12-27): voice morning brief + voice Ask. "Listen to
  brief" (TTS, `POST <gateway>/v1/speak`, Aura-2) returned real
  audio on the Sprite (`POST /api/voice/brief` → 200 `audio/mpeg`,
  ~115KB) after the owner registered Deepgram ($200 credit, no
  card), filled the key into the Fly connector and granted it to
  this Sprite. "Ask by voice" (prerecorded STT,
  `POST <gateway>/v1/listen`, Nova-3, transcript fed into the same
  Ask Shepherd chain) was human-tested live the same day: the owner
  allowed microphone permission on the dashboard, recorded a voice
  question, and got a transcript plus answer back. The
  gateway is the default in `agent.py` (connection-id suffix
  included, not a secret — the Deepgram key stays in Fly); override
  with `DEEPGRAM_GATEWAY`, or set it empty to disable, in which case
  the freshness strip honestly shows "voice brief · not configured",
  voice endpoints answer 503, and text Ask is unaffected. Voice
  calls are rate-limited (15s per client, 60/day global) so the
  public page cannot burn the Deepgram quota.
- All credentials are stored encrypted on Fly's organization side; the
  Sprite only holds gateway URLs. Calls carry no Authorization header —
  the gateway recognizes the Sprite's identity and attaches the
  credential. There is no key anywhere in the code, the repo, or the
  Sprite filesystem.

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
respected. Demo screenshot: `docs/dashboard-demo.svg` (labelled demo data); full-page PNGs live beside it in `docs/`.

## Intelligence pipeline

- **78 sources, official-first** — 67 official vendor layers (model labs,
  inference clouds, dev platforms, databases, GitHub release feeds for
  Ollama / vLLM / llama.cpp / Transformers / Qwen / DeepSeek, plus Chinese
  vendor pages), 6 official X accounts (@OpenAI, @AnthropicAI,
  @GoogleDeepMind, @xai, @MistralAI, @huggingface), AIHOT curated picks
  for blind spots, HN/V2EX community leads and two aggregators. Page
  sources extract keyword-bearing headline anchors with real links, not
  just page titles.
- **X (Official) leads** — vendors often announce free credits on X first,
  and there is no X API key in the Sprite, so each account is one keyless
  Keenable public-search query per patrol (`site:x.com/<handle>/status
  free credits launch <month year>`, at most 6 queries/round,
  `max_results=3`, request starts spaced out — the shared egress IP stays
  polite). Only status links from an allowlist of official handles at
  most 7 days old survive; fan accounts and years-old posts that search
  returns are dropped. Post text comes from `publish.twitter.com/oembed`
  when it answers (verified live 2026-12-27; the syndication endpoint
  answered 403 and is not used), else the search snippet, labelled as
  such. An X post is a lead, never proof: Verifier follows the post's own
  links back to the vendor's official site for evidence, and without
  official-page evidence the find stays unverified at low confidence.
  Keenable/oembed failures mark that X source down inside the same 90s
  patrol-pool deadline as every other source.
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
  and score breakdown, structured Verifier output (English summary /
  quoted official-page evidence / quota / confidence / pitfalls /
  deadline), and a how-to-read methodology note. Nothing new still
  means no filler.
- **Evidence-first verification** — Verifier fetches the lead's official
  page and up to two same-host pricing/terms links (bounded pages and
  time), extracts sentences mentioning quota / thresholds / deadlines,
  and feeds those quotes to the model, which must judge from evidence
  only and return structured JSON. Chinese titles get an English
  `summary_en` for display. Model down or evidence missing degrades to
  extractive quotes labelled unverified, confidence low.
- **Relevance hard gate** — a 20+ score requires a real offer signal;
  evergreen marketing catalogue copy (homepage cards ending in
  查看详情, solution shelves) and offer-free engineering blogs cap at
  19. Verification takes at most 2 finds per vendor.
- **Bounty side-patrol** — free resources first, paid bounties on the
  side. Each round also scans a free bounty aggregator feed
  (dailybugbounties primary, agent-bounty-feed earn-now as fallback;
  both overridable by env). The aggregator is a lead source only:
  amounts are labelled feed-reported, never official fact, and every
  row links back to the original issue. Bounties get the same
  six-dimension treatment (amount / age / competition / payer
  credibility / pitfall risk / freshness, plus owner-language match);
  KYC, stake/bond and spam-shaped requirements are flagged and scored
  down, red-line content is dropped. The top rows are re-checked
  through the GitHub connector — issue still open? — before they are
  recommended; a closed issue is removed, and no gateway means an
  honest "unverified" badge. First sightings carry a NEW badge via the
  same seen-fingerprint store as finds. The owner profile can switch
  the side-patrol off entirely.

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
  Concurrent runs are rejected, a cooldown prevents spam (300s
  default, 1800s on the public Sprite), manual runs never open an
  issue, and `PATROL_TOKEN` can gate the endpoint.
- **Live patrol theatre** — `GET /api/patrol/status` streams stage,
  on-duty crew member, sources done/total and an event log; the
  dashboard lights the working crew card and story step, lights map
  dots as sources complete, and scrolls the patrol log live.
  Reduced-motion is respected.
- **GitHub two-way loop** — each round first reads recent brief-issue
  comments through the GitHub connector. Only the owner's
  `approve` / `dismiss` / `save <fp or keywords>` lines execute:
  verdicts feed reflection learning, dismissed finds disappear, saved
  finds open an idempotent tracking issue with a claim checklist and
  deadline. Results are reported in the next brief. No gateway or no
  commands is a silent skip.
- **Ask Shepherd** — a question box (`POST /api/ask`) answered only
  from patrol state (finds / deadlines / source health / reflection),
  model first with local-rules fallback, labelled with the data
  timestamp. Rate-limited per client and globally, 500-char cap;
  question and data are treated as untrusted input.
- **Clickable patrol map** — every dot is real data (verified source /
  new find / expiring offer) and opens a detail card with score,
  confidence and the official link.
- **Change detection** — every patrol re-checks each watched offer's
  page and diffs its key signals (stated amounts, dates) against last
  night's snapshot. Deadline Watch rows show alive / changed / gone;
  a single fetch failure never reports gone (consecutive failures do),
  and the brief gains a "What changed" section.
- **Owner profile** — region, card tolerance, interests and minimum
  score, saved on the device and sent to the agent; Gold Sieve ranks
  for the owner (bounded, never lifts a capped lead) and every card
  explains "Why for you".
- **Near misses & Watching** — 14–19 pt finds and the watchlist/source
  health summary keep the dashboard honest and full even on a quiet
  night when only one find clears the bar. No padding, ever.
- **Recent verified finds** — each patrol merges its top candidates
  into a rolling `recent_finds` list in state (canonical-URL dedupe,
  cap 12, `found_date` kept from first sighting). On a quiet night
  with zero new candidates the finds panel shows those dated finds
  from earlier patrols — labelled as such, never as new today — and
  the brief/Ask/voice brief do the same. Before any recent find
  exists (e.g. the first pull of this version), the panel falls back
  to watched offers still claimable from the deadline watchlist,
  linking to the official page. Countdowns are recomputed live in
  `/api/state`, so a yesterday state file never shows a stale
  "days left". Empty panels always offer a next step (run patrol /
  Ask / Deadline Watch).
- **Vector memory (Pinecone, local hashed embeddings)** — see Architecture. Ask Shepherd
  cites remembered finds; possible repeats are chipped on the card.
- **Fallback brain** — primary → fallback failover chain for every
  model call (Verifier and Ask alike), status shown in the footer.
- **Freshness strip** — under the headline: last patrol (relative,
  stale labelled stale past 30h), brain status with fallback readiness,
  memory backend, Box archive status/link, and voice status.
  `/api/state` merges live configuration and live countdowns over the
  state file so old patrol data never misreports the fallback brain,
  Box, voice, or days left; `/healthz` answers `ok` or
  `stale: last patrol …`.
- **Watchdog** — `watchdog.sh` keeps serve + loop alive: every 30s it
  checks both processes and the `/healthz` answer, relaunching whichever
  died (setsid, environment inherited). `run.sh` ends in the watchdog.
- **Public-surface guards** (security audit round, 2026-12-28) —
  SSRF guard on every public fetch: http/https only, internal hosts
  (`sprite.internal`, localhost, private/reserved IPs, mixed DNS
  answers) rejected, every redirect hop re-validated, so a crafted
  lead cannot make the patrol GET its own connector gateways;
  scraped URLs only become links when http/https (`safeUrl`, no
  `javascript:` hrefs); feeds declaring `<!ENTITY` are refused;
  all POSTs check Origin/Sec-Fetch-Site + Content-Type (no cross-site
  driving); CSP/frame/nosniff headers; feedback file rotates and
  reflection reads only the recent tail. Patrol trigger stays public
  behind its cooldown (1800s on the public Sprite) so judges can run
  it — `PATROL_TOKEN` can gate it, at the cost of the demo button.
  Owner-profile writes are locked by default: they need
  `PROFILE_TOKEN` set plus the `X-Profile-Token` header (dashboard
  prompts the owner once, remembers it on the device). Ask/voice
  keep global daily caps plus per-client sub-quotas (50/20 a day),
  so one client cannot grab the whole day's budget.
- **Calendar export** — `GET /api/calendar.ics` downloads watchlist
  deadlines plus saved finds as iCalendar events with day-before alarms.
- **Judge tour** — `?tour=1` or the Judge tour button walks the
  dashboard in nine steps (~60s, skippable, reduced-motion respected).
- **Sweater Mode** — one click re-knits the whole dashboard into a
  gloriously tacky Christmas sweater (red/green stripes, dashed gold
  trim, Comic Sans). For the Ugliest Sweater Award. Default off;
  `?sweater=1` for the demo shot.
- **Static demo for GitHub Pages** — `python3 agent.py export-demo`
  writes `docs/index.html`: the real dashboard with labelled demo
  state embedded, so judges can open it without Sprite auth. Enable
  Pages with Settings → Pages → Deploy from a branch → `main` / `docs`.

## Files

```
agent.py          patrol / pre-screen / evidence verify / brief / owner commands / ask / memory / watch / resident loop (stdlib only, no deps)
server.py         dashboard server (static page + /api/state + feedback/ask/voice/profile/calendar + patrol progress)
web/index.html    dashboard (dark neon cyan & gold, Sweater Mode, judge tour)
docs/             GitHub Pages static demo (index.html), architecture.svg, screenshots
run.sh            one-command Sprite start: first patrol, then watchdog keeps serve + loop alive
watchdog.sh       self-healing serve/loop supervisor (30s process + /healthz checks)
tests/            unit tests (scoring / dedupe / countdown / no-secrets check)
data/             runtime state.json, dedupe seen.json, briefs, patrol log
```

## Deploying to the Sprite

Prerequisites (done by the owner): Sprite `shepherd-night-patrol` created;
six connectors connected and granted to that Sprite (GitHub, Sybil and
dl.new Custom API brains, Pinecone, Box, Deepgram; name prefix
`shepherd-night-patrol`); each verified live inside the Sprite.

1. Get this directory into the Sprite. From a local terminal:
   ```
   fly sprites console -o mental-sa -s shepherd-night-patrol --no-port-forward
   ```
   Inside, git-clone this repo, or upload the files to `~/night-patrol/`.
2. Confirm the connectors work (inside the Sprite):
   ```
   sprite-env connectors find github
   sprite-env connectors find sybil.com
   sprite-env connectors find pinecone
   sprite-env connectors find box
   sprite-env connectors find deepgram
   ```
   All should show `"match":"connected"`. Trust the `gateway_base_url` in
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
5. Resident + dashboard. The fallback brain (dl.new) is the default in
   `agent.py`; set `PINECONE_GATEWAY` explicitly so vector memory uses
   the Pinecone connector, and keep the public patrol cooldown. From a
   local terminal, restart without an interactive console session
   (verified 2026-12-27; `setsid` is required — a plain `nohup` child is
   killed when the `exec` session ends; the bracket in `[a]gent.py` is
   also required — plain `pkill -f "agent.py serve"` matches the
   `exec` shell's own command line, which contains that string, and
   kills the parent shell before the restart runs, while `[a]gent.py`
   as a regex still matches the real `python3 agent.py ...` process
   but not the literal `[a]gent.py` text in the shell's command line):
   ```
   fly sprites exec -o mental-sa -s shepherd-night-patrol --no-port-forward -- sh -lc 'cd ~/shepherd-night-patrol && git pull; pkill -f "[w]atchdog.sh"; pkill -f "[a]gent.py serve"; pkill -f "[a]gent.py loop"; sleep 1; PINECONE_GATEWAY=http://sprite.internal/v1/gateway/pinecone/AddRHclFqjULvYBW-5jsMA PATROL_COOLDOWN_S=1800 setsid nohup bash watchdog.sh > data/watchdog.log 2>&1 < /dev/null & sleep 4; curl -s http://127.0.0.1:8080/healthz; echo'
   ```
   The watchdog relaunches serve/loop if either dies (Box, Deepgram
   and the fallback brain are defaults in `agent.py`, so no gateway
   env is needed for them; add optionally
   `PROFILE_TOKEN=<owner token>` to the same command once Box is
   granted / profile protection is wanted — both are inherited by the
   children). `loop` patrols daily at `RUN_HOUR_CST` (default 9am Beijing time);
   the dashboard serves on the Sprite's URL, `/healthz` for health,
   `/api/state` for state. Use `sprite-env keep-awake --for 30m` as needed
   for long holds.
   Console lesson (2026-12-27): once the prompt reads
   `sprite@shepherd-night-patrol`, you are already inside — never paste
   the `fly sprites console ...` command again there; a queued paste
   replays line by line inside the Sprite and each line tries to open a
   browser, flooding the local desktop with popups. If a console session
   is stuck replaying, list and kill it from a local terminal
   (`fly sprites sessions list -o mental-sa -s shepherd-night-patrol`,
   then `fly sprites sessions kill -o mental-sa -s shepherd-night-patrol <id>`),
   or kill the interactive shell via exec
   (`fly sprites exec -o mental-sa -s shepherd-night-patrol --no-port-forward -- pkill -9 -f "bash -i"`);
   the resident serve/loop processes are unaffected.
6. Make the dashboard public for judges (Sprite URLs are private by
   default and bounce visitors to Fly login):
   ```
   fly sprites config update -s shepherd-night-patrol --url-auth public
   fly sprites url -s shepherd-night-patrol
   ```
   Revert any time with `--url-auth sprite`. Public only removes the
   Fly login layer; it grants no shell or admin access. The static
   GitHub Pages demo (above) is the no-auth fallback either way.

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
| `PATROL_COOLDOWN_S` | `300` (public Sprite runs `1800`) | manual patrol trigger cooldown |
| `OWNER_LOGIN` | `DoubleBeef-Mc` | whose brief-issue comments count as commands |
| `ASK_COOLDOWN_S` / `ASK_GLOBAL_PER_MIN` | `10` / `20` | Ask Shepherd rate limits |
| `FALLBACK_GATEWAY` / `FALLBACK_MODEL` | `http://sprite.internal/v1/gateway/custom_api/Dyyudc3OpZx3pQCkU294Cg` / `deepseek/deepseek-v4.1-flash-1214` | dl.new fallback brain connector gateway + model (failover chain, verified live 2026-12-27) |
| `PINECONE_GATEWAY` | `http://sprite.internal/v1/gateway/pinecone/AddRHclFqjULvYBW-5jsMA` | Pinecone connector gateway base; only counts as configured when set explicitly, otherwise local TF-IDF memory |
| `PINECONE_INDEX` | `shepherd-night-patrol` | Pinecone index name (1024-dim, cosine, aws us-east-1) |
| `PINECONE_INDEX_HOST` | unset | optional data-plane base override |
| `PINECONE_NAMESPACE` | `__default__` | Documents API namespace (embeddings are local hashed TF vectors, 1024-dim) |
| `BOUNTY_FEED_URL` / `BOUNTY_FEED_FALLBACK_URL` | dailybugbounties JSON / earn-now | bounty aggregator feeds (leads only) |
| `BOX_GATEWAY` | `http://sprite.internal/v1/gateway/box/TMANm-llWaQFk3Ks2g3IIg` | Box partner connector gateway; briefs archive to Box (verified live 2026-12-27); set empty to disable |
| `BOX_FOLDER` | `Shepherd Night Patrol` | Box folder the briefs land in |
| `PROFILE_TOKEN` | unset (profile writes locked) | set it and present `X-Profile-Token` to save the owner profile |
| `STALE_AFTER_S` | `108000` (30h) | patrol data older than this is labelled stale |
| `ASK_GLOBAL_PER_DAY` / `ASK_CLIENT_PER_DAY` | `200` / `50` | Ask global + per-client daily caps |
| `WATCHDOG_CHECK_S` | `30` | watchdog check interval |
| `DEEPGRAM_GATEWAY` | `http://sprite.internal/v1/gateway/deepgram/F2IYoCdDsgSalDCUJo2DIg` | Deepgram partner connector gateway; TTS and STT verified live 2026-12-27 (STT human-tested); set empty to disable |
| `DEEPGRAM_STT_MODEL` / `DEEPGRAM_TTS_MODEL` | `nova-3` / `aura-2-thalia-en` | voice models |
| `VOICE_COOLDOWN_S` / `VOICE_GLOBAL_PER_DAY` / `VOICE_CLIENT_PER_DAY` | `15` / `60` / `20` | voice rate limits |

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

## Verification log (2026-12-26 – 27)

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
- Full-upgrade round (2026-12-26): evidence-first verification (official
  page + pricing/terms quotes, structured summary_en/confidence/
  pitfalls/deadline, extractive unverified fallback), relevance hard
  gate + marketing/blog caps + per-vendor verification cap, live patrol
  theatre (stage/events progress), GitHub owner-command loop
  (approve/dismiss/save + tracking issues), Ask Shepherd with rate
  limits, merged deadline watch, clickable data-driven map, realistic
  labelled demo data. Unit tests 41/41; serve smoke (demo, ask +
  cooldown 429 + overlong 413, patrol status, feedback + duplicate 409)
  and a real dry-run pass: 72 sources, 69 up, 123 stories, only the
  Render $15 credits find over 20 (Baidu catalogue cards and the
  Cloudflare Git blog capped at 19; Volcengine daily free tokens
  clears the bar).
- Round 2 (2026-12-26): fallback-brain failover chain (primary /
  fallback / degraded status in brief + dashboard), Pinecone vector
  memory via the partner connector (local hashed TF embeddings;
  hosted embedding unsupported by the connector, verified 2026-12-26) with local TF-IDF fallback
  (repeat flagging, Ask retrieval), watchlist change detection
  (alive / changed / gone, consecutive-failure rule), owner profile
  personalization with why-for-you, near-misses + watching panels,
  .ics deadline export, judge tour, Sweater Mode, OG/Twitter/favicon,
  LICENSE + architecture SVG + CI workflow, GitHub Pages static demo
  export. Unit tests 48/48.
- Bounty side-patrol round (2026-12-26): light paid-bounty layer
  (dailybugbounties feed primary, earn-now fallback; amounts labelled
  aggregator-reported, original-issue links, KYC/stake/spam flags,
  proposal-only and stale caps, per-repo cap, GitHub-connector issue
  re-check with unverified degradation, profile switch + languages),
  dashboard Bounties Worth a Look panel, brief section, Ask support,
  throttled CLI patrol progress. Unit tests 57/57; real dry-run:
  153 bounties scanned, top rows flagged honestly (fresh proposals
  capped below funded work).
- Polish + reliability + Box round (2026-12-27): hero freshness strip
  (last patrol / brain + fallback / memory / Box, stale labelled),
  judge tour re-ordered to the demo script (pitch → crew → verified
  finds → theatre → deadline+Ask → GitHub loop → bounties → two brains
  → Sweater), `watchdog.sh` self-healing serve+loop, `/healthz` stale
  body, Ask daily cap + feedback rate limit, optional `PROFILE_TOKEN`
  profile-write gate, and Box brief archiving through the partner
  connector gateway (`upload/files/content`, attributes before file,
  same-day version upload). Box then verified live the same day:
  owner registered free Box Individual, granted the Fly Box connector
  (prefix shepherd-night-patrol), watchdog restart with the gateway,
  72-source patrol uploaded `brief-2026-12-27.md`
  (https://app.box.com/file/2681866026077); the gateway is now the
  `agent.py` default like the fallback brain. Unit tests 67/67.
- Deepgram voice round (2026-12-27): freshness-strip voice status,
  "Listen to brief" TTS and "Ask by voice" STT into Ask Shepherd,
  strict voice rate limits, honest 503 degradation when disabled.
  Then verified live the same day: owner registered Deepgram ($200
  credit, no card), key filled into the Fly Deepgram connector and
  granted to the Sprite; watchdog restart with the gateway,
  `/api/state` voice configured, `POST /api/voice/brief` returned
  200 `audio/mpeg` (~115KB real audio) — TTS verified; STT then
  human-tested live the same day (owner recorded a voice question on
  the dashboard after allowing microphone permission, transcript and
  answer came back). The gateway is now the
  `agent.py` default like Box and the fallback brain, so the
  restart command no longer needs `DEEPGRAM_GATEWAY`. Six
  connectors total: GitHub, Sybil, dl.new, Pinecone, Box, Deepgram.
  Unit tests 72/72.
- Freeze round (2026-12-27): quiet-night honesty. Public dashboard
  measured candidates=0/top=0 with empty finds/near-miss/saved/learned
  panels, so top candidates now persist as dated `recent_finds`
  across patrols and the finds panel/brief/Ask/voice show them
  labelled "earlier patrols, not today"; with no recent finds yet it
  shows watched offers still claimable instead. Countdown grammar
  fixed everywhere ("1 day left", "today", never "1 days left") and
  `/api/state` recomputes countdowns live. Static demo samples are
  fully English (labelled sample kept, distinct sample URLs, dated
  sample recent finds). Voice buttons were bound inside the vote
  handler — unreachable until the first vote — now bound on page
  load, with disabled reasons in their titles; Ask with an empty
  question now hints instead of doing nothing. Server hardening:
  malformed Content-Length / non-object JSON / non-dict state can no
  longer crash a handler, errors answer labelled JSON, patrol-token
  and cooldown checks run before any profile write, voice rate limit
  runs before buffering audio, per-client rate-limit maps are
  pruned, reflection GET no longer writes. Mobile (≤640px) toolbar,
  KPI and Ask rows wrap without overflow. Unit tests 79/79; local
  serve smoke with a candidates=0 state shows the watched fallback
  and "1 day left"; dashboard JS renders quiet/recent/today states
  in a DOM harness.
- X (Official) round (2026-12-27): six official X accounts
  (@OpenAI, @AnthropicAI, @GoogleDeepMind, @xai, @MistralAI,
  @huggingface) join the patrol — 72 → 78 sources. Keyless Keenable
  public search, at most 6 queries/round at `max_results=3` with spaced
  request starts; only allowlisted official status links ≤7 days old
  survive, full text via oembed (syndication answered 403, unused),
  snippet fallback labelled, Verifier evidence from the post's linked
  official site. Live probe: all 6 queries answered 200 (one transient
  retry), 0 fresh official posts that day — honestly empty, not padded.
  Unit tests 100/100.
