# Shepherd Night Patrol

Personal night-patrol agent that scans 78+ sources, runs Gold Sieve pre-screens,
verifier checks, and compiles a morning brief for stories scoring 20+ points.

## Files
- `agent.py` — stdlib-only patrol agent
- `server.py` — lightweight HTTP dashboard server
- `web/index.html` — live dashboard frontend
- `tests/test_agent.py` — pytest suite
- `run.sh` — run the agent once
- `watchdog.sh` — restart loop / health watchdog

## Usage
```bash
./run.sh --run-once
./run.sh --serve --port 8080
```

## CI
GitHub Actions runs `pytest` on Python 3.12.

## License
MIT
