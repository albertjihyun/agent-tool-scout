from datetime import UTC, date, datetime

from scout.candidates import (
    build_candidates,
    is_inflation_suspect,
    relevant_trend_entries,
    resolve_gains,
    structure_signals,
)
from scout.config import InflationConfig
from scout.trendshift import TrendEntry
from scout.window import window_for
from tests.fakes import FakeClient, repo_item

WINDOW = window_for(date(2026, 11, 9))
INFLATION = InflationConfig(min_weekly_gain=1000, max_fork_ratio=0.01, max_open_issues=5)


def history(gain):
    """기간(11/2~11/8) 안에 gain만큼 오른 스타 히스토리."""
    sunday = int(datetime(2026, 11, 1, tzinfo=UTC).timestamp())
    return [{"week": sunday, "total": gain, "days": [0, gain, 0, 0, 0, 0, 0]}]


def resolve(pool, client, baseline=None, interval_days=None, cap=600, trend_gains=None):
    return resolve_gains(
        {item["full_name"]: item for item in pool},
        baseline,
        interval_days,
        WINDOW,
        client,
        cap,
        trend_gains or {},
    )


def test_resolve_uses_snapshot_diff_when_in_baseline():
    client = FakeClient()

    gains, meta = resolve(
        [repo_item("a/b", stars=1500)], client, baseline={"a/b": 1000}, interval_days=7
    )

    assert gains == {"a/b": 500}
    assert client.history_requests == []
    assert meta["history_lookups"] == 0


def test_resolve_new_repo_created_in_window_uses_total_stars():
    client = FakeClient()

    gains, _ = resolve(
        [repo_item("new/repo", stars=800, created_at="2026-11-04T10:00:00Z")], client
    )

    assert gains == {"new/repo": 800}
    assert client.history_requests == []


def test_resolve_looks_up_history_for_repo_missing_from_baseline():
    client = FakeClient(histories={"old/repo": history(300)})

    gains, meta = resolve(
        [repo_item("old/repo")], client, baseline={"other/repo": 1}, interval_days=7
    )

    assert gains == {"old/repo": 300}
    assert meta["history_lookups"] == 1


def test_resolve_caps_history_lookups_and_falls_back_to_trendshift():
    client = FakeClient(histories={"big/repo": history(900)})
    pool = [
        repo_item("small/repo", stars=300),
        repo_item("big/repo", stars=5000),
        repo_item("mid/repo", stars=1000),
    ]

    gains, meta = resolve(pool, client, cap=1, trend_gains={"small/repo": 450})

    assert client.history_requests == ["big/repo"]
    assert gains == {"big/repo": 900, "small/repo": 450}
    assert meta["cap_hit"] is True


def test_resolve_skips_404_repo():
    client = FakeClient(histories={"live/repo": history(10)})

    gains, meta = resolve([repo_item("gone/repo"), repo_item("live/repo")], client)

    assert gains == {"live/repo": 10}
    assert meta["skipped_404"] == ["gone/repo"]


def test_build_excludes_reported_and_ranks_by_gain():
    pool = {f"o/r{i}": repo_item(f"o/r{i}") for i in range(60)}
    gains = {f"o/r{i}": i for i in range(60)}

    tools, excluded = build_candidates(
        pool, gains, reported={"o/r59": {}}, client=FakeClient(), limit=50, inflation=INFLATION
    )

    names = [tool["full_name"] for tool in tools]
    assert len(names) == 50
    assert names[:2] == ["o/r58", "o/r57"]
    assert "o/r59" not in names
    assert excluded == []


def test_build_excludes_risky_repo_and_fills_from_next_rank():
    pool = {f"o/r{i}": repo_item(f"o/r{i}") for i in range(5)}
    pool["o/r4"]["fork"] = True
    gains = {f"o/r{i}": i * 100 for i in range(5)}
    client = FakeClient(trees={"o/r2": ["bin/GUP.exe"]})

    tools, excluded = build_candidates(
        pool, gains, reported={}, client=client, limit=2, inflation=INFLATION
    )

    assert [t["full_name"] for t in tools] == ["o/r3", "o/r1"]
    assert excluded == [
        {"full_name": "o/r4", "check": "fork", "detail": "포크 레포", "stars": 1000, "gain_7d": 400},
        {"full_name": "o/r2", "check": "binary", "detail": "bin/GUP.exe", "stars": 1000, "gain_7d": 200},
    ]


def test_build_stops_checking_after_twice_the_limit():
    pool = {f"o/r{i}": repo_item(f"o/r{i}", fork=True) for i in range(10)}
    gains = {f"o/r{i}": i for i in range(10)}

    tools, excluded = build_candidates(
        pool, gains, reported={}, client=FakeClient(), limit=2, inflation=INFLATION
    )

    assert tools == []
    assert len(excluded) == 4


def test_build_fills_enrichment_fields_and_hints():
    pool = {
        "a/skill": repo_item(
            "a/skill",
            stars=4000,
            topics=["agent-skills"],
            license=None,
            homepage=None,
            forks_count=5,
            open_issues_count=0,
        )
    }
    client = FakeClient(
        trees={"a/skill": ["README.md", "skills/x/SKILL.md", "skills/y/SKILL.md"]}
    )

    [tool], _ = build_candidates(
        pool, {"a/skill": 3000}, reported={}, client=client, limit=50, inflation=INFLATION
    )

    assert tool == {
        "full_name": "a/skill",
        "url": "https://github.com/a/skill",
        "description": "a/skill 설명",
        "topics": ["agent-skills"],
        "stars": 4000,
        "gain_7d": 3000,
        "forks": 5,
        "open_issues": 0,
        "pushed_at": "2026-11-08T00:00:00Z",
        "created_at": "2025-01-01T00:00:00Z",
        "license": None,
        "homepage": "",
        "structure": {"skill_md_files": 2, "claude_plugin": False, "mcp_server_topic": False},
        "auto_run": {"plugin_hooks": False, "mcp_config": False},
        "inflation_suspect": True,
    }


def test_build_excludes_repo_without_tree():
    """파일 목록을 못 받으면(삭제, 빈 레포) 검사할 수 없으므로 뺀다."""
    pool = {"a/b": repo_item("a/b")}

    tools, excluded = build_candidates(
        pool,
        {"a/b": 10},
        reported={},
        client=FakeClient(trees={"a/b": None}),
        limit=50,
        inflation=INFLATION,
    )

    assert tools == []
    assert excluded[0]["check"] == "no_tree"


def test_structure_signals_report_facts_only():
    """큰 개발 도구도 자체 개발용 SKILL.md를 두므로 분류하지 않고 사실만 센다."""
    paths = [
        ".claude-plugin/plugin.json",
        "SKILL.md",
        ".agents/skills/a/SKILL.md",
        "docs/SKILL.md.bak",
    ]

    assert structure_signals(paths, ["mcp-server"]) == {
        "skill_md_files": 2,
        "claude_plugin": True,
        "mcp_server_topic": True,
    }


def test_structure_signals_empty():
    assert structure_signals([], ["mcp"]) == {
        "skill_md_files": 0,
        "claude_plugin": False,
        "mcp_server_topic": False,
    }


def test_inflation_suspect():
    assert is_inflation_suspect(5000, 10, 0, INFLATION) is True
    assert is_inflation_suspect(5000, 400, 30, INFLATION) is False
    assert is_inflation_suspect(500, 0, 0, INFLATION) is False


def entry(name, description, gained=100):
    return TrendEntry(name, description, 1000, gained, "2026-01-01T00:00:00Z")


def test_trendshift_entries_filtered_by_relevance_pattern():
    entries = [
        entry("a/tool", "A Claude Code skill"),
        entry("b/app", "Self-hosted photo gallery"),
        entry("c/claude-thing", ""),
    ]

    kept = relevant_trend_entries(entries, r"claude|\bmcp\b")

    assert [e.full_name for e in kept] == ["a/tool", "c/claude-thing"]
