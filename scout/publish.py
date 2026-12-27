"""3단계 발행: 리포트를 검증해 data 브랜치에 저장하고 이슈로 올린다.

python -m scout.publish --config config.yml --data-dir _data --run-date 2026-11-09 \
    --mode dry-run --draft reports/draft.md --repo owner/name
"""

import argparse
import json
import os
from datetime import date
from pathlib import Path

from scout.config import Config, load_config
from scout.github import GitHubClient
from scout.report import SECTION_APPENDIX, SECTION_CLAUDE, SECTION_TOOLS, parse_report

TEXT = {
    "ko": {
        "title": "주간 AI 에이전트 도구 리포트",
        "failed": "분석 단계가 실패해 후보 목록만 보냅니다. 이유: {reason}",
        "no_draft": "리포트 초안이 없음",
        "invalid": "리포트 형식 검증 실패",
        "tools": "이번 주 스타 증가 상위 후보",
        "claude": "Claude Code 릴리스",
        "appendix": "별첨",
        "none": "이번 주 해당 없음",
        "gain": "7일 +{gain:,}",
        "status": "수집 상태",
        "pool": "후보 풀 {count:,}개",
        "baseline": "기준 스냅샷 {date}",
        "no_baseline": "기준 스냅샷 없음",
        "trend_ok": "Trendshift 정상",
        "trend_failed": "일부 출처 실패: Trendshift ({reason})",
        "history": "스타 히스토리 조회 {count:,}회",
        "cap": "조회 상한 도달, 일부 레포는 증가량을 구하지 못함",
        "removed": "발행 단계에서 정리한 항목",
        "excluded": "위험 신호로 제외 {count:,}개",
    },
    "en": {
        "title": "Weekly AI Agent Tools Report",
        "failed": "The analysis step failed, so this report lists candidates only. Reason: {reason}",
        "no_draft": "no report draft",
        "invalid": "report format check failed",
        "tools": "Top candidates by star growth this week",
        "claude": "Claude Code releases",
        "appendix": "Appendix",
        "none": "No items this week",
        "gain": "+{gain:,} in 7 days",
        "status": "Collection status",
        "pool": "{count:,} repositories in the pool",
        "baseline": "baseline snapshot {date}",
        "no_baseline": "no baseline snapshot",
        "trend_ok": "Trendshift OK",
        "trend_failed": "Some sources failed: Trendshift ({reason})",
        "history": "{count:,} star history lookups",
        "cap": "lookup cap reached; growth unknown for some repositories",
        "removed": "Items removed at publish time",
        "excluded": "{count:,} repositories excluded for risk signals",
    },
}


def _text(language: str) -> dict[str, str]:
    return TEXT.get(language, TEXT["en"])


def issue_title(fmt: str, run_date: date, failed: bool, failed_prefix: str) -> str:
    title = fmt.format(
        year=run_date.year,
        month=run_date.month,
        week_of_month=(run_date.day - 1) // 7 + 1,
    )
    return f"{failed_prefix} {title}" if failed else title


def render_fallback(candidates: dict, language: str, reason: str = "") -> str:
    """분석 없이 후보 목록과 릴리스 제목만 담는다. 검증할 수 있도록 섹션 표시를 둔다."""
    t = _text(language)
    window = candidates["window"]
    tools = []
    for c in candidates["tools"]:
        line = f"- [{c['full_name']}]({c['url']}) ({t['gain'].format(gain=c['gain_7d'])})"
        tools.append(f"{line}: {c['description']}" if c.get("description") else line)
    releases = [
        f"- {r.get('name') or r['tag_name']}" for r in candidates["claude_code_releases"]
    ]
    lines = [
        f"# {t['title']} ({window['start']} ~ {window['end']})",
        "",
        f"> {t['failed'].format(reason=reason)}" if reason else "",
        "",
        SECTION_TOOLS,
        f"## {t['tools']}",
        "",
        *(tools or [t["none"]]),
        "",
        SECTION_CLAUDE,
        f"## {t['claude']}",
        "",
        *(releases or [t["none"]]),
        "",
        SECTION_APPENDIX,
        f"## {t['appendix']}",
        "",
        t["none"],
        "",
    ]
    return "\n".join(lines)


def status_footer(meta: dict, language: str, problems: list[str] = ()) -> str:
    t = _text(language)
    baseline = meta.get("baseline_date")
    items = [
        t["pool"].format(count=meta["pool_size"]),
        t["baseline"].format(date=baseline) if baseline else t["no_baseline"],
        t["trend_ok"]
        if meta.get("trendshift_ok")
        else t["trend_failed"].format(reason=meta.get("trendshift_failure")),
        t["history"].format(count=meta.get("history_lookups", 0)),
    ]
    if meta.get("cap_hit"):
        items.append(t["cap"])
    if meta.get("excluded_count"):
        # 어떤 레포인지는 리포트에 쓰지 않는다. data 브랜치의 excluded.json에 남긴다.
        items.append(t["excluded"].format(count=meta["excluded_count"]))
    lines = ["---", "", f"**{t['status']}**: " + " · ".join(items)]
    if problems:
        lines += ["", f"**{t['removed']}**:", *(f"- {p}" for p in problems)]
    return "\n".join(lines)


def update_reported(reported: dict, tools: list[str], appendix: list[str], week: str) -> dict:
    """같은 주에 다시 발행하면 그 주의 기록을 새 리포트 내용으로 바꾼다."""
    updated = {name: entry for name, entry in reported.items() if entry.get("week") != week}
    for section, names in (("tools", tools), ("appendix", appendix)):
        for name in names:
            updated[name] = {"week": week, "section": section}
    return updated


def update_excluded(excluded: list[dict], new: list[dict], week: str) -> list[dict]:
    """같은 주에 다시 발행하면 그 주의 기록을 이번 결과로 바꾼다."""
    kept = [entry for entry in excluded if entry.get("week") != week]
    return kept + [{"week": week, **entry} for entry in new]


def publish(
    cfg: Config,
    data_dir: Path,
    run_date: date,
    mode: str,
    draft_path: Path,
    repo: str,
    client: GitHubClient,
) -> None:
    language = cfg.report.language
    candidates = json.loads((data_dir / "data" / "candidates.json").read_text("utf-8"))
    week = candidates["window"]["week"]
    reports = data_dir / "reports"
    reports.mkdir(parents=True, exist_ok=True)

    excluded_path = data_dir / "data" / "excluded.json"
    excluded = json.loads(excluded_path.read_text("utf-8")) if excluded_path.exists() else []
    excluded_path.write_text(
        json.dumps(
            update_excluded(excluded, candidates.get("excluded", []), week),
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    parsed = None
    draft = draft_path.read_text("utf-8") if draft_path.exists() else None
    if draft is not None:
        allowed = {c["full_name"] for c in candidates["tools"]}
        parsed = parse_report(draft, allowed, cfg.limits.max_tools, cfg.limits.max_appendix)
        if parsed is None:
            # 왜 실패했는지 볼 수 있게 원본을 남긴다.
            (reports / f"{week}.draft.md").write_text(draft, encoding="utf-8")

    if parsed is not None:
        body, problems = parsed.text.rstrip(), parsed.problems
        reported_path = data_dir / "data" / "reported.json"
        reported = json.loads(reported_path.read_text("utf-8")) if reported_path.exists() else {}
        reported_path.write_text(
            json.dumps(
                update_reported(reported, parsed.tools, parsed.appendix, week),
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    else:
        reason = _text(language)["no_draft" if draft is None else "invalid"]
        body, problems = render_fallback(candidates, language, reason).rstrip(), []

    body = f"{body}\n\n{status_footer(candidates['meta'], language, problems)}\n"
    (reports / f"{week}.md").write_text(body, encoding="utf-8")

    if mode != "full":
        return
    if cfg.mention_owner:
        # 멘션이 없으면 봇이 올린 이슈의 알림 메일이 오지 않는다.
        body += f"\ncc @{cfg.owner_login}\n"
    title = issue_title(
        cfg.report.issue_title_format,
        run_date,
        parsed is None,
        cfg.report.analysis_failed_prefix,
    )
    client.ensure_label(repo, cfg.report.label)
    issue = client.create_issue(repo, title, body, [cfg.report.label])
    print(f"이슈 생성: {issue['html_url']}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="3단계 발행")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--run-date", type=date.fromisoformat, required=True)
    parser.add_argument("--mode", choices=["dry-run", "full"], required=True)
    parser.add_argument("--draft", type=Path, required=True)
    parser.add_argument("--repo", required=True)
    args = parser.parse_args(argv)

    publish(
        load_config(args.config),
        args.data_dir,
        args.run_date,
        args.mode,
        args.draft,
        args.repo,
        GitHubClient(os.environ.get("GITHUB_TOKEN")),
    )


if __name__ == "__main__":
    main()
