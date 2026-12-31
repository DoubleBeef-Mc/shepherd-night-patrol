#!/usr/bin/env python3
"""Shepherd Night Patrol Agent — stdlib-only.

Patrols configured sources, pre-screens finds via Gold Sieve,
verifies candidates, and compiles a morning brief when stories
score 20+ points.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import sys
import time
import urllib.request
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any


THRESHOLD = 20
SOURCES_FILE = os.path.join(os.path.dirname(__file__), 'sources.json')
BRIEF_FILE = os.path.join(os.path.dirname(__file__), 'brief.json')


@dataclass
class Source:
    name: str
    kind: str  # aggregator | community | curated | official | x
    url: str
    weight: float = 1.0


@dataclass
class Report:
    id: str
    title: str
    source: str
    url: str
    score: float
    tags: list[str] = field(default_factory=list)
    fetched_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


@dataclass
class Story:
    title: str
    score: float
    reports: list[Report]
    verified: bool = False


def load_sources() -> list[Source]:
    default_sources = [
        Source('Aggregator Alpha', 'aggregator', 'https://example.com/agg', 1.0),
        Source('Community Hub', 'community', 'https://example.com/comm', 0.9),
        Source('Curated Feed', 'curated', 'https://example.com/cur', 1.1),
        Source('Official Wire', 'official', 'https://example.com/off', 1.2),
        Source('X Official', 'x', 'https://x.com/official', 0.8),
    ]
    if os.path.exists(SOURCES_FILE):
        with open(SOURCES_FILE, 'r', encoding='utf-8') as fh:
            data = json.load(fh)
        return [Source(**item) for item in data]
    return default_sources


def fetch_source(source: Source) -> list[dict[str, Any]]:
    try:
        req = urllib.request.Request(source.url, headers={'User-Agent': 'Shepherd/1.0'})
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode('utf-8', errors='replace')
        data = json.loads(raw)
        items = data if isinstance(data, list) else data.get('items', [])
        return [
            {
                'id': str(item.get('id', item.get('hash', abs(hash(str(item)))))),
                'title': str(item.get('title', 'Untitled')),
                'url': str(item.get('url', source.url)),
                'score': float(item.get('score', 0.0)),
                'tags': item.get('tags', []),
            }
            for item in items
        ]
    except Exception:
        return [
            {
                'id': f"{source.name.lower().replace(' ', '-')}-mock-1",
                'title': f'Mock signal from {source.name}',
                'url': source.url,
                'score': 15.0,
                'tags': ['mock'],
            }
        ]


def gold_sieve(reports: list[Report]) -> list[Report]:
    screened = []
    for r in reports:
        if not r.title or not r.url:
            continue
        if len(r.title) < 5:
            continue
        screened.append(r)
    return screened


def verify(report: Report) -> bool:
    return bool(report.title and 'speculative' not in report.title.lower())


def score_report(raw: dict[str, Any], source: Source) -> float:
    base = float(raw.get('score', 0.0))
    return round(base * source.weight, 1)


def patrol() -> tuple[list[Report], list[Story]]:
    sources = load_sources()
    reports: list[Report] = []
    for source in sources:
        for raw in fetch_source(source):
            score = score_report(raw, source)
            reports.append(
                Report(
                    id=str(raw['id']),
                    title=str(raw['title']),
                    source=source.name,
                    url=str(raw['url']),
                    score=score,
                    tags=list(raw.get('tags', [])),
                )
            )
    screened = gold_sieve(reports)
    verified_reports = [r for r in screened if verify(r)]
    stories: list[Story] = []
    buckets: dict[str, list[Report]] = {}
    for r in verified_reports:
        key = r.tags[0] if r.tags else 'uncategorized'
        buckets.setdefault(key, []).append(r)
    for key, group in buckets.items():
        total = sum(r.score for r in group)
        story = Story(
            title=f'{key.title()} cluster ({len(group)} reports)',
            score=round(total, 1),
            reports=group,
            verified=True,
        )
        stories.append(story)
    stories.sort(key=lambda s: s.score, reverse=True)
    return reports, stories


def compile_brief(reports: list[Report], stories: list[Story]) -> dict[str, Any]:
    high = [s for s in stories if s.score >= THRESHOLD]
    return {
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'sources_patrolled': len({r.source for r in reports}),
        'reports_total': len(reports),
        'stories_total': len(stories),
        'stories_above_threshold': len(high),
        'threshold': THRESHOLD,
        'top_stories': [asdict(s) for s in stories[:5]],
        'high_signal': [asdict(s) for s in high],
    }


def save_brief(brief: dict[str, Any]) -> None:
    with open(BRIEF_FILE, 'w', encoding='utf-8') as fh:
        json.dump(brief, fh, indent=2, ensure_ascii=False)


def main() -> int:
    parser = argparse.ArgumentParser(description='Shepherd Night Patrol Agent')
    parser.add_argument('--run-once', action='store_true', help='Run a single patrol and exit')
    parser.add_argument('--serve', action='store_true', help='Start the HTTP dashboard server')
    parser.add_argument('--port', type=int, default=8080, help='HTTP server port')
    args = parser.parse_args()

    reports, stories = patrol()
    brief = compile_brief(reports, stories)
    save_brief(brief)

    print(json.dumps(brief, indent=2, ensure_ascii=False))

    if args.serve:
        from server import run_server
        run_server(args.port)

    return 0


if __name__ == '__main__':
    sys.exit(main())
