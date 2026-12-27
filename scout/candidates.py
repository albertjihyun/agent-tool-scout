"""후보 풀에서 증가량을 정하고, 에이전트에게 넘길 후보를 고른다."""

import re
from datetime import date

from scout.config import InflationConfig
from scout.github import GitHubClient
from scout.safety import auto_run_signals, check_repo
from scout.stars import gain_from_history, gain_from_snapshots
from scout.trendshift import TrendEntry
from scout.window import Window


def relevant_trend_entries(entries: list[TrendEntry], pattern: str) -> list[TrendEntry]:
    """Trendshift는 전체 GitHub 목록이라 이름이나 설명이 관련 있는 것만 남긴다."""
    matcher = re.compile(pattern, re.IGNORECASE)
    return [e for e in entries if matcher.search(f"{e.full_name} {e.description}")]


def resolve_gains(
    pool: dict[str, dict],
    baseline: dict[str, int] | None,
    interval_days: int | None,
    window: Window,
    client: GitHubClient,
    cap: int,
    trend_gains: dict[str, int],
) -> tuple[dict[str, int], dict]:
    """레포별 7일 증가량. 값을 정할 수 없는 레포는 결과에서 빠진다."""
    baseline = baseline or {}
    gains: dict[str, int] = {}
    need_history: list[dict] = []
    for name, item in pool.items():
        if name in baseline and interval_days:
            gains[name] = gain_from_snapshots(
                item["stargazers_count"], baseline[name], interval_days
            )
        elif date.fromisoformat(item["created_at"][:10]) >= window.start:
            # 기간 중에 생긴 레포는 지금까지의 스타가 모두 이번 기간의 증가량이다.
            gains[name] = item["stargazers_count"]
        else:
            need_history.append(item)

    # 조회 상한이 있으므로 이미 스타가 많은 레포부터 조회한다.
    need_history.sort(key=lambda item: -item["stargazers_count"])
    skipped: list[str] = []
    for item in need_history[:cap]:
        weeks = client.star_history(item["full_name"])
        if weeks is None:
            skipped.append(item["full_name"])
        else:
            gains[item["full_name"]] = gain_from_history(weeks, window)
    for item in need_history[cap:]:
        if item["full_name"] in trend_gains:
            gains[item["full_name"]] = trend_gains[item["full_name"]]

    meta = {
        "history_lookups": min(cap, len(need_history)),
        "cap_hit": len(need_history) > cap,
        "unresolved": max(0, len(need_history) - cap)
        - sum(item["full_name"] in trend_gains for item in need_history[cap:]),
        "skipped_404": skipped,
    }
    return gains, meta


def structure_signals(paths: list[str], topics: list[str]) -> dict:
    """레포 구조에서 확인할 수 있는 사실만 돌려준다. 분류는 에이전트가 README를 읽고 정한다.

    큰 개발 도구도 자체 개발용 SKILL.md를 레포 안에 두는 경우가 많아서, 파일이 있다는
    사실만으로는 그 레포가 스킬인지 알 수 없다.
    """
    return {
        "skill_md_files": sum(path.rsplit("/", 1)[-1] == "SKILL.md" for path in paths),
        "claude_plugin": any(path.startswith(".claude-plugin/") for path in paths),
        "mcp_server_topic": "mcp-server" in topics,
    }


def is_inflation_suspect(
    gain: int, forks: int, open_issues: int, cfg: InflationConfig
) -> bool:
    """스타는 많이 늘었는데 포크와 이슈가 거의 없으면 실제로 쓰는 사람이 적다고 본다."""
    return (
        gain >= cfg.min_weekly_gain
        and forks <= gain * cfg.max_fork_ratio
        and open_issues <= cfg.max_open_issues
    )


def build_candidates(
    pool: dict[str, dict],
    gains: dict[str, int],
    reported: dict,
    client: GitHubClient,
    limit: int,
    inflation: InflationConfig,
) -> tuple[list[dict], list[dict]]:
    """이미 소개한 레포를 빼고 증가량 순으로 위험 검사를 통과한 limit개를 보강해서 돌려준다.

    위험 신호에 걸린 레포는 두 번째 값으로 따로 돌려준다. 검사는 limit의 두 배까지만 한다.
    """
    ranked = sorted(
        (name for name in gains if name not in reported),
        key=lambda name: (-gains[name], name),
    )[: limit * 2]

    candidates: list[dict] = []
    excluded: list[dict] = []
    for name in ranked:
        if len(candidates) >= limit:
            break
        item = pool[name]
        paths = client.tree_paths(name, item["default_branch"])
        if paths is None:
            found = {"check": "no_tree", "detail": "파일 목록을 받지 못해 검사할 수 없음"}
        else:
            found = check_repo(item, paths, client)
        if found:
            excluded.append(
                {
                    "full_name": name,
                    **found,
                    "stars": item["stargazers_count"],
                    "gain_7d": gains[name],
                }
            )
            continue

        topics = item.get("topics") or []
        license_info = item.get("license") or {}
        candidates.append(
            {
                "full_name": name,
                "url": item["html_url"],
                "description": item.get("description") or "",
                "topics": topics,
                "stars": item["stargazers_count"],
                "gain_7d": gains[name],
                "forks": item["forks_count"],
                "open_issues": item["open_issues_count"],
                "pushed_at": item["pushed_at"],
                "created_at": item["created_at"],
                "license": license_info.get("spdx_id"),
                "homepage": item.get("homepage") or "",
                "structure": structure_signals(paths, topics),
                "auto_run": auto_run_signals(paths),
                "inflation_suspect": is_inflation_suspect(
                    gains[name], item["forks_count"], item["open_issues_count"], inflation
                ),
            }
        )
    return candidates, excluded
