"""GitHub 검색으로 후보 풀을 모은다."""

from datetime import date, timedelta

from scout.config import SearchConfig
from scout.github import GitHubClient

# GitHub 검색은 조건에 맞는 레포가 더 많아도 1,000개까지만 돌려준다.
SEARCH_LIMIT = 1000


def build_queries(cfg: SearchConfig, run_date: date) -> list[str]:
    """스타 조건은 enumerate_query가 구간을 나누며 붙인다."""
    pushed_since = run_date - timedelta(days=cfg.pushed_within_days)
    bases = cfg.keyword_queries + [f"topic:{topic}" for topic in cfg.topics]
    return [f"{base} pushed:>={pushed_since}" for base in bases]


def enumerate_query(client: GitHubClient, base: str, star_floor: int) -> list[dict]:
    """스타순으로 1,000개씩 받으며, 마지막 레포의 스타 수부터 이어서 검색한다."""
    found: dict[str, dict] = {}
    ceiling: int | None = None
    while True:
        stars = f">={star_floor}" if ceiling is None else f"{star_floor}..{ceiling}"
        query = f"{base} stars:{stars}"
        items, total = client.search_repos(query)
        found.update((item["full_name"], item) for item in items)
        if total <= SEARCH_LIMIT:
            return list(found.values())

        lowest = items[-1]["stargazers_count"]
        if lowest == ceiling:
            raise RuntimeError(f"스타 구간을 더 나눌 수 없다: {query} ({total}개)")
        ceiling = lowest


def collect_search_pool(
    client: GitHubClient, cfg: SearchConfig, run_date: date
) -> dict[str, dict]:
    pool: dict[str, dict] = {}
    for query in build_queries(cfg, run_date):
        for item in enumerate_query(client, query, cfg.star_floor):
            pool[item["full_name"]] = item
    return pool
