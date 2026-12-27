import json
from datetime import date

import pytest

from scout.collect import run
from scout.config import load_config
from scout.trendshift import TrendEntry
from tests.fakes import FakeClient, repo_item

CONFIG = load_config("config.yml")
RUN_DATE = date(2026, 11, 9)


def release(tag, published_at):
    return {
        "tag_name": tag,
        "name": tag,
        "published_at": published_at,
        "html_url": f"https://github.com/anthropics/claude-code/releases/tag/{tag}",
        "body": f"{tag} 변경 사항",
        "draft": False,
    }


def trend(entries=(), failure=None):
    return lambda url: (list(entries), failure)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_snapshot(data_dir, day, repos):
    path = data_dir / "data" / "snapshots" / f"{day}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"date": str(day), "repos": repos}), encoding="utf-8")


def test_bootstrap_writes_snapshot_only(tmp_path):
    client = FakeClient(search_items=[repo_item("a/b", stars=1234)])

    run(CONFIG, tmp_path, RUN_DATE, "bootstrap", client, trend())

    snapshot = read(tmp_path / "data" / "snapshots" / "2026-11-09.json")
    assert snapshot == {
        "date": "2026-11-09",
        "repos": {"a/b": {"stars": 1234, "created_at": "2025-01-01T00:00:00Z"}},
    }
    assert not (tmp_path / "data" / "candidates.json").exists()
    assert client.calls["core"] == 0


def test_full_writes_candidates_and_snapshot(tmp_path):
    write_snapshot(tmp_path, date(2026, 11, 2), {"a/b": {"stars": 1000}})
    client = FakeClient(
        search_items=[repo_item("a/b", stars=1700)],
        releases=[release("v2.1.0", "2026-11-05T12:00:00Z")],
    )

    run(CONFIG, tmp_path, RUN_DATE, "full", client, trend())

    data = read(tmp_path / "data" / "candidates.json")
    assert data["window"] == {"start": "2026-11-02", "end": "2026-11-09", "week": "2026-W45"}
    assert [(t["full_name"], t["gain_7d"]) for t in data["tools"]] == [("a/b", 700)]
    assert [r["tag_name"] for r in data["claude_code_releases"]] == ["v2.1.0"]
    assert data["meta"]["trendshift_ok"] is False
    assert data["meta"]["baseline_date"] == "2026-11-02"
    assert data["meta"]["pool_size"] == 1
    assert (tmp_path / "data" / "snapshots" / "2026-11-09.json").exists()


def test_stale_baseline_is_not_used(tmp_path):
    """기준 스냅샷이 너무 오래됐으면 스냅샷 비교 대신 스타 히스토리를 쓴다."""
    write_snapshot(tmp_path, date(2026, 10, 20), {"a/b": {"stars": 1}})
    client = FakeClient(search_items=[repo_item("a/b", stars=1700)])

    run(CONFIG, tmp_path, RUN_DATE, "full", client, trend())

    data = read(tmp_path / "data" / "candidates.json")
    assert data["meta"]["baseline_date"] is None
    assert client.history_requests == ["a/b"]


def test_trendshift_only_repo_is_added_with_repo_details(tmp_path):
    client = FakeClient(repos={"t/agent": repo_item("t/agent", stars=900)})
    entries = [TrendEntry("t/agent", "An agent skill", 900, 600, "2026-01-01T00:00:00Z")] * 15

    run(CONFIG, tmp_path, RUN_DATE, "full", client, trend(entries))

    data = read(tmp_path / "data" / "candidates.json")
    assert data["meta"]["trendshift_ok"] is True
    assert data["meta"]["trendshift_added"] == 1
    assert "t/agent" in read(tmp_path / "data" / "snapshots" / "2026-11-09.json")["repos"]


def test_too_few_trendshift_entries_are_ignored(tmp_path):
    client = FakeClient(repos={"t/agent": repo_item("t/agent")})
    entries = [TrendEntry("t/agent", "An agent skill", 900, 600, "2026-01-01T00:00:00Z")]

    run(CONFIG, tmp_path, RUN_DATE, "full", client, trend(entries))

    meta = read(tmp_path / "data" / "candidates.json")["meta"]
    assert meta["trendshift_ok"] is False
    assert meta["trendshift_failure"] == "목록 1개 (최소 15개)"
    assert meta["trendshift_added"] == 0


def test_empty_week_writes_empty_lists(tmp_path):
    run(CONFIG, tmp_path, RUN_DATE, "full", FakeClient(), trend(failure="HTTP 500"))

    data = read(tmp_path / "data" / "candidates.json")
    assert data["tools"] == []
    assert data["claude_code_releases"] == []
    assert data["meta"]["trendshift_failure"] == "HTTP 500"


def test_releases_filtered_to_window(tmp_path):
    client = FakeClient(
        releases=[
            release("v3", "2026-11-09T01:00:00Z"),
            release("v2", "2026-11-08T23:59:59Z"),
            release("v1", "2026-11-01T23:59:59Z"),
        ]
    )

    run(CONFIG, tmp_path, RUN_DATE, "full", client, trend())

    data = read(tmp_path / "data" / "candidates.json")
    assert [r["tag_name"] for r in data["claude_code_releases"]] == ["v2"]


def test_fails_when_releases_may_be_truncated(tmp_path):
    """한 페이지가 모두 기간 안이면 더 있는지 알 수 없다. 일부만 싣지 않는다."""
    releases = [release(f"v{i}", "2026-11-05T00:00:00Z") for i in range(100)]

    with pytest.raises(RuntimeError, match="릴리스"):
        run(CONFIG, tmp_path, RUN_DATE, "full", FakeClient(releases=releases), trend())


def test_rerun_in_same_week_does_not_exclude_this_weeks_picks(tmp_path):
    """같은 주에 다시 돌리면 이번 주에 고른 레포도 다시 후보가 되어야 같은 리포트가 나온다."""
    write_snapshot(tmp_path, date(2026, 11, 2), {"a/b": {"stars": 1000}, "c/d": {"stars": 1000}})
    (tmp_path / "data" / "reported.json").write_text(
        json.dumps(
            {
                "a/b": {"week": "2026-W45", "section": "tools"},
                "c/d": {"week": "2026-W44", "section": "tools"},
            }
        ),
        encoding="utf-8",
    )
    client = FakeClient(search_items=[repo_item("a/b", stars=1500), repo_item("c/d", stars=1500)])

    run(CONFIG, tmp_path, RUN_DATE, "full", client, trend())

    names = [t["full_name"] for t in read(tmp_path / "data" / "candidates.json")["tools"]]
    assert names == ["a/b"]


def test_risky_repo_is_listed_as_excluded(tmp_path):
    write_snapshot(tmp_path, date(2026, 11, 2), {"a/b": {"stars": 1000}, "f/k": {"stars": 1000}})
    client = FakeClient(
        search_items=[repo_item("a/b", stars=1700), repo_item("f/k", stars=2000, fork=True)]
    )

    run(CONFIG, tmp_path, RUN_DATE, "full", client, trend())

    data = read(tmp_path / "data" / "candidates.json")
    assert [t["full_name"] for t in data["tools"]] == ["a/b"]
    assert data["excluded"] == [
        {"full_name": "f/k", "check": "fork", "detail": "포크 레포", "stars": 2000, "gain_7d": 1000}
    ]
    assert data["meta"]["excluded_count"] == 1
