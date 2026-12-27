import json
from dataclasses import replace
from datetime import date

import pytest

from scout.config import load_config
from scout.publish import (
    issue_title,
    publish,
    render_fallback,
    status_footer,
    update_reported,
)
from scout.report import SECTION_APPENDIX, SECTION_CLAUDE, SECTION_TOOLS, parse_report
from tests.fakes import FakePublishClient

CONFIG = load_config("config.yml")
RUN_DATE = date(2026, 11, 9)
REPO = "owner/scout"
META = {
    "pool_size": 5000,
    "trendshift_ok": True,
    "trendshift_failure": None,
    "baseline_date": "2026-11-02",
    "history_lookups": 120,
    "cap_hit": False,
}


def tool(name, gain=100):
    return {"full_name": name, "url": f"https://github.com/{name}", "description": f"{name} 설명", "gain_7d": gain}


def candidates(tools=(), releases=()):
    return {
        "window": {"start": "2026-11-02", "end": "2026-11-09", "week": "2026-W45"},
        "tools": list(tools),
        "claude_code_releases": list(releases),
        "meta": META,
    }


def draft(tools=(), appendix=()):
    def blocks(names):
        return "".join(f"<!-- repo:{n} -->\n### {n}\n\n{n} 소개\n\n" for n in names)

    return (
        f"# 주간 리포트\n\n{SECTION_TOOLS}\n## 도구\n\n{blocks(tools)}"
        f"{SECTION_CLAUDE}\n## Claude Code\n\n- 새 기능\n\n"
        f"{SECTION_APPENDIX}\n## 별첨\n\n{blocks(appendix)}"
    )


@pytest.fixture
def setup(tmp_path):
    data_dir = tmp_path / "_data"
    (data_dir / "data").mkdir(parents=True)
    (data_dir / "data" / "reported.json").write_text("{}", encoding="utf-8")

    def go(cands, draft_text=None, mode="full", cfg=CONFIG, client=None):
        (data_dir / "data" / "candidates.json").write_text(json.dumps(cands), encoding="utf-8")
        draft_path = tmp_path / "draft.md"
        if draft_text is None:
            draft_path.unlink(missing_ok=True)
        else:
            draft_path.write_text(draft_text, encoding="utf-8")
        client = client or FakePublishClient()
        publish(cfg, data_dir, RUN_DATE, mode, draft_path, REPO, client)
        return client

    return data_dir, go


def reported(data_dir):
    return json.loads((data_dir / "data" / "reported.json").read_text(encoding="utf-8"))


def test_issue_title_korean_format():
    fmt = "[주간 리포트] {year}년 {month}월 {week_of_month}주차"

    assert issue_title(fmt, RUN_DATE, False, "[분석 실패]") == "[주간 리포트] 2026년 11월 2주차"
    assert (
        issue_title(fmt, RUN_DATE, True, "[분석 실패]")
        == "[분석 실패] [주간 리포트] 2026년 11월 2주차"
    )


def test_valid_draft_is_published(setup):
    data_dir, go = setup

    client = go(candidates([tool("a/one"), tool("b/two")]), draft(["a/one"], ["b/two"]))

    [issue] = client.issues
    assert issue["title"] == "[주간 리포트] 2026년 11월 2주차"
    assert issue["labels"] == ["weekly-report"]
    assert "a/one 소개" in issue["body"]
    assert client.labels == [(REPO, "weekly-report")]
    assert reported(data_dir) == {
        "a/one": {"week": "2026-W45", "section": "tools"},
        "b/two": {"week": "2026-W45", "section": "appendix"},
    }


def test_fallback_used_when_draft_missing(setup):
    data_dir, go = setup

    client = go(candidates([tool("a/one"), tool("b/two")]))

    [issue] = client.issues
    assert issue["title"].startswith("[분석 실패] ")
    assert "a/one" in issue["body"] and "b/two" in issue["body"]
    assert reported(data_dir) == {}


def test_invalid_draft_falls_back_and_keeps_original(setup):
    data_dir, go = setup

    client = go(candidates([tool("a/one")]), "섹션 표시가 없는 초안")

    assert client.issues[0]["title"].startswith("[분석 실패] ")
    assert reported(data_dir) == {}
    kept = data_dir / "reports" / "2026-W45.draft.md"
    assert kept.read_text(encoding="utf-8") == "섹션 표시가 없는 초안"


def test_valid_draft_updates_reported_once_per_week(setup):
    data_dir, go = setup
    cands = candidates([tool("a/one"), tool("b/two")])

    go(cands, draft(["a/one"]))
    go(cands, draft(["b/two"]))

    assert reported(data_dir) == {"b/two": {"week": "2026-W45", "section": "tools"}}


def test_rerun_overwrites_same_week_report_file(setup):
    data_dir, go = setup
    cands = candidates([tool("a/one"), tool("b/two")])

    go(cands, draft(["a/one"]))
    go(cands, draft(["b/two"]))

    saved = (data_dir / "reports" / "2026-W45.md").read_text(encoding="utf-8")
    assert "b/two 소개" in saved and "a/one 소개" not in saved
    assert len(list((data_dir / "reports").iterdir())) == 1


def test_issue_mentions_owner(setup):
    _, go = setup

    ok = go(candidates([tool("a/one")]), draft(["a/one"]))
    failed = go(candidates([tool("a/one")]))

    for client in (ok, failed):
        assert client.issues[0]["body"].rstrip().endswith("cc @albertjihyun")


def test_no_mention_when_disabled(setup):
    _, go = setup

    client = go(candidates(), cfg=replace(CONFIG, mention_owner=False))

    assert "@albertjihyun" not in client.issues[0]["body"]


def test_dry_run_does_not_create_issue(setup):
    data_dir, go = setup

    client = go(candidates([tool("a/one")]), draft(["a/one"]), mode="dry-run")

    assert client.issues == [] and client.labels == []
    assert (data_dir / "reports" / "2026-W45.md").exists()


def test_empty_week_still_publishes(setup):
    _, go = setup

    client = go(candidates())

    [issue] = client.issues
    assert issue["body"].count("이번 주 해당 없음") == 3


def test_removed_items_are_reported_in_footer(setup):
    _, go = setup

    client = go(candidates([tool("a/one")]), draft(["a/one", "fake/repo"]))

    assert "fake/repo" not in client.issues[0]["body"].split("---")[0]
    assert "후보에 없는 레포 삭제: fake/repo" in client.issues[0]["body"]


def test_fallback_passes_report_validation():
    """대체 리포트도 같은 형식이라 사본과 이력 처리가 한 가지로 된다."""
    cands = candidates([tool("a/one")], [{"tag_name": "v2.1.0", "name": "v2.1.0"}])

    text = render_fallback(cands, "ko")

    assert parse_report(text, {"a/one"}, 5, 3) is not None
    assert "v2.1.0" in text


def test_fallback_uses_english_for_other_languages():
    assert "No items this week" in render_fallback(candidates(), "ja")


def test_status_footer_lists_source_problems():
    meta = META | {"trendshift_ok": False, "trendshift_failure": "HTTP 500", "cap_hit": True}

    footer = status_footer(meta, "ko")

    assert "5,000" in footer
    assert "HTTP 500" in footer
    assert "상한" in footer


def test_update_reported_replaces_entries_of_same_week():
    before = {
        "old/repo": {"week": "2026-W44", "section": "tools"},
        "a/one": {"week": "2026-W45", "section": "tools"},
    }

    after = update_reported(before, ["b/two"], ["c/three"], "2026-W45")

    assert after == {
        "old/repo": {"week": "2026-W44", "section": "tools"},
        "b/two": {"week": "2026-W45", "section": "tools"},
        "c/three": {"week": "2026-W45", "section": "appendix"},
    }


def test_excluded_repos_are_recorded_by_week_and_kept_out_of_report(setup):
    data_dir, go = setup
    path = data_dir / "data" / "excluded.json"
    path.write_text(
        json.dumps(
            [
                {"week": "2026-W44", "full_name": "old/x", "check": "fork"},
                {"week": "2026-W45", "full_name": "stale/y", "check": "binary"},
            ]
        ),
        encoding="utf-8",
    )
    cands = candidates([tool("a/one")]) | {
        "excluded": [
            {"full_name": "bad/z", "check": "binary", "detail": "GUP.exe", "stars": 600, "gain_7d": 500}
        ],
        "meta": META | {"excluded_count": 1},
    }

    client = go(cands, draft(["a/one"]))

    assert json.loads(path.read_text(encoding="utf-8")) == [
        {"week": "2026-W44", "full_name": "old/x", "check": "fork"},
        {"week": "2026-W45", "full_name": "bad/z", "check": "binary", "detail": "GUP.exe", "stars": 600, "gain_7d": 500},
    ]
    body = client.issues[0]["body"]
    assert "bad/z" not in body
    assert "위험 신호로 제외 1개" in body


def test_no_excluded_line_when_nothing_excluded():
    assert "위험 신호" not in status_footer(META, "ko")
