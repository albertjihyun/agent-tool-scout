"""1단계 수집: 후보 풀을 모아 스냅샷과 candidates.json을 쓴다.

python -m scout.collect --config config.yml --data-dir _data --run-date 2026-11-09 --mode dry-run
"""

import argparse
import json
import os
from collections.abc import Callable
from datetime import date
from pathlib import Path

import requests

from scout.candidates import build_candidates, relevant_trend_entries, resolve_gains
from scout.config import Config, load_config
from scout.github import GitHubClient
from scout.search import collect_search_pool
from scout.stars import pick_baseline
from scout.trendshift import TrendEntry, fetch_trendshift, weekly_url
from scout.window import Window, window_for

CLAUDE_CODE_REPO = "anthropics/claude-code"
RELEASES_PER_PAGE = 100

TrendFetcher = Callable[[str], tuple[list[TrendEntry], str | None]]


def run(
    cfg: Config,
    data_dir: Path,
    run_date: date,
    mode: str,
    client: GitHubClient,
    fetch_trend: TrendFetcher,
) -> None:
    window = window_for(run_date)
    data = data_dir / "data"
    snapshots = data / "snapshots"

    pool = collect_search_pool(client, cfg.search, run_date)
    search_pool_size = len(pool)
    trend_entries, trend_failure = _trend_entries(cfg, window, fetch_trend)
    trend_gains = {e.full_name: e.stars_gained for e in trend_entries}
    added = _add_trend_only_repos(pool, trend_entries, client)

    # 이번 실행의 스냅샷을 쓰기 전에 기준 스냅샷을 고른다.
    baseline_date = pick_baseline(
        [date.fromisoformat(p.stem) for p in snapshots.glob("*.json")],
        run_date,
        cfg.limits.baseline_skew_days,
    )
    _write_json(
        snapshots / f"{run_date}.json",
        {
            "date": str(run_date),
            "repos": {
                name: {"stars": item["stargazers_count"], "created_at": item["created_at"]}
                for name, item in sorted(pool.items())
            },
        },
        compact=True,
    )
    if mode == "bootstrap":
        return

    baseline = None
    if baseline_date:
        previous = json.loads((snapshots / f"{baseline_date}.json").read_text("utf-8"))
        baseline = {name: repo["stars"] for name, repo in previous["repos"].items()}
    gains, gain_meta = resolve_gains(
        pool,
        baseline,
        (run_date - baseline_date).days if baseline_date else None,
        window,
        client,
        cfg.limits.star_history_cap,
        trend_gains,
    )
    reported_path = data / "reported.json"
    reported = json.loads(reported_path.read_text("utf-8")) if reported_path.exists() else {}
    # 같은 주에 다시 실행하면 이번 주에 고른 레포도 다시 후보가 되어야 같은 리포트가 나온다.
    week = window.iso_week_label()
    reported = {name: entry for name, entry in reported.items() if entry.get("week") != week}
    tools, excluded = build_candidates(
        pool, gains, reported, client, cfg.limits.candidates_for_agent, cfg.inflation
    )
    releases = _releases_in_window(client, window)

    _write_json(
        data / "candidates.json",
        {
            "window": {
                "start": str(window.start),
                "end": str(window.end),
                "week": window.iso_week_label(),
            },
            "tools": tools,
            "claude_code_releases": releases,
            "excluded": excluded,
            "meta": {
                "run_date": str(run_date),
                "mode": mode,
                "pool_size": len(pool),
                "search_pool_size": search_pool_size,
                "trendshift_ok": trend_failure is None,
                "trendshift_failure": trend_failure,
                "trendshift_added": added,
                "baseline_date": str(baseline_date) if baseline_date else None,
                **gain_meta,
                "excluded_count": len(excluded),
                "calls": dict(client.calls),
                "incomplete_searches": client.incomplete_searches,
            },
        },
    )


def _trend_entries(
    cfg: Config, window: Window, fetch_trend: TrendFetcher
) -> tuple[list[TrendEntry], str | None]:
    """실패하거나 목록이 너무 짧으면 쓰지 않고 이유만 남긴다."""
    entries, failure = fetch_trend(weekly_url(window))
    if failure:
        return [], failure
    minimum = cfg.limits.trendshift_min_entries
    if len(entries) < minimum:
        return [], f"목록 {len(entries)}개 (최소 {minimum}개)"
    return relevant_trend_entries(entries, cfg.search.relevance_pattern), None


def _add_trend_only_repos(
    pool: dict[str, dict], entries: list[TrendEntry], client: GitHubClient
) -> int:
    added = 0
    for entry in entries:
        if entry.full_name in pool:
            continue
        item = client.repo(entry.full_name)
        if item is not None:
            pool[item["full_name"]] = item
            added += 1
    return added


def _releases_in_window(client: GitHubClient, window: Window) -> list[dict]:
    releases = client.releases(CLAUDE_CODE_REPO, per_page=RELEASES_PER_PAGE)
    in_window = [
        {key: release[key] for key in ("tag_name", "name", "published_at", "html_url", "body")}
        for release in releases
        if not release.get("draft")
        and release.get("published_at")
        and window.start <= date.fromisoformat(release["published_at"][:10]) < window.end
    ]
    if len(releases) == RELEASES_PER_PAGE and len(in_window) == len(releases):
        raise RuntimeError(f"릴리스가 {RELEASES_PER_PAGE}개를 넘어 일부가 빠졌을 수 있다")
    return in_window


def _write_json(path: Path, data: dict, compact: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = (
        json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        if compact
        else json.dumps(data, ensure_ascii=False, indent=2)
    )
    path.write_text(text + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="1단계 수집")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--run-date", type=date.fromisoformat, required=True)
    parser.add_argument("--mode", choices=["dry-run", "bootstrap", "full"], required=True)
    args = parser.parse_args(argv)

    session = requests.Session()
    run(
        load_config(args.config),
        args.data_dir,
        args.run_date,
        args.mode,
        GitHubClient(os.environ.get("GITHUB_TOKEN")),
        lambda url: fetch_trendshift(session, url),
    )


if __name__ == "__main__":
    main()
