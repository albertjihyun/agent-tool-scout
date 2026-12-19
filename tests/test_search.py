import re
from datetime import date

import pytest

from scout.config import SearchConfig
from scout.search import build_queries, collect_search_pool, enumerate_query

CONFIG = SearchConfig(
    keyword_queries=["claude OR mcp in:name,description", "agent in:name,description"],
    topics=["claude-code", "mcp"],
    star_floor=200,
    pushed_within_days=7,
    relevance_pattern="claude",
)


class FakeClient:
    """GitHub 검색처럼 스타 구간으로 거르고, 스타순 상위 1,000개까지만 돌려준다."""

    def __init__(self, stars):
        self.repos = [
            {"full_name": f"owner/repo{i}", "stargazers_count": count}
            for i, count in enumerate(stars)
        ]
        self.queries = []

    def search_repos(self, query):
        self.queries.append(query)
        low, high = re.search(r"stars:(?:>=)?(\d+)(?:\.\.(\d+))?", query).groups()
        found = [
            repo
            for repo in self.repos
            if int(low) <= repo["stargazers_count"] <= int(high or 10**9)
        ]
        found.sort(key=lambda repo: -repo["stargazers_count"])
        return found[:1000], len(found)


def test_build_queries_adds_push_filter_without_created():
    queries = build_queries(CONFIG, date(2026, 11, 9))

    assert queries == [
        "claude OR mcp in:name,description pushed:>=2026-11-02",
        "agent in:name,description pushed:>=2026-11-02",
        "topic:claude-code pushed:>=2026-11-02",
        "topic:mcp pushed:>=2026-11-02",
    ]


def test_enumerate_uses_one_search_when_within_limit():
    client = FakeClient(range(200, 1200))

    assert len(enumerate_query(client, "mcp", star_floor=200)) == 1000
    assert client.queries == ["mcp stars:>=200"]


def test_enumerate_continues_below_last_result_when_over_1000():
    client = FakeClient(range(200, 2700))

    found = enumerate_query(client, "mcp", star_floor=200)

    assert {repo["full_name"] for repo in found} == {
        repo["full_name"] for repo in client.repos
    }
    assert client.queries == [
        "mcp stars:>=200",
        "mcp stars:200..1700",
        "mcp stars:200..701",
    ]


def test_enumerate_dedupes_across_ranges():
    """1,000번째 경계에 스타 수가 같은 레포가 걸쳐도 빠지거나 겹치지 않는다."""
    client = FakeClient([900] * 995 + [500] * 10 + [300] * 5)

    names = [
        repo["full_name"] for repo in enumerate_query(client, "mcp", star_floor=200)
    ]

    assert len(names) == len(set(names)) == 1010


def test_enumerate_raises_when_range_cannot_be_narrowed():
    """같은 스타 수가 1,000개를 넘으면 더 나눌 수 없다. 조용히 빠뜨리지 않는다."""
    client = FakeClient([200] * 1001)

    with pytest.raises(RuntimeError, match="stars:200..200"):
        enumerate_query(client, "mcp", star_floor=200)


def test_collect_search_pool_merges_queries():
    client = FakeClient([300, 400])

    pool = collect_search_pool(client, CONFIG, date(2026, 11, 9))

    assert set(pool) == {"owner/repo0", "owner/repo1"}
    assert pool["owner/repo0"]["stargazers_count"] == 300
    assert len(client.queries) == 4
