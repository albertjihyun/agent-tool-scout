from scout.report import SECTION_APPENDIX, SECTION_CLAUDE, SECTION_TOOLS, parse_report

ALLOWED = {"a/one", "b/two", "c/three", "d/four", "e/five", "f/six", "g/seven"}


def block(name, body=None):
    return f"<!-- repo:{name} -->\n### {name}\n\n{body or name + ' 설명'}\n"


def report(tools=(), appendix=(), claude="- 새 기능\n"):
    return "\n".join(
        [
            "# 주간 리포트\n",
            SECTION_TOOLS,
            "## 이번 주 뜬 AI 에이전트 도구\n",
            *(block(name) for name in tools),
            SECTION_CLAUDE,
            "## Claude Code 공식 업데이트\n",
            claude,
            SECTION_APPENDIX,
            "## 별첨: 범위 밖이지만 주목할 것\n",
            *(block(name) for name in appendix),
        ]
    )


def parse(text, max_tools=5, max_appendix=3):
    return parse_report(text, ALLOWED, max_tools, max_appendix)


def test_parse_valid_report():
    text = report(tools=["b/two", "a/one"], appendix=["c/three"])

    parsed = parse(text)

    assert parsed.tools == ["b/two", "a/one"]
    assert parsed.appendix == ["c/three"]
    assert parsed.problems == []
    assert parsed.text == text


def test_missing_section_returns_none():
    text = report(tools=["a/one"]).replace(SECTION_APPENDIX, "")

    assert parse(text) is None


def test_sections_out_of_order_returns_none():
    text = report().replace(SECTION_TOOLS, "@@").replace(SECTION_CLAUDE, SECTION_TOOLS)

    assert parse(text.replace("@@", SECTION_CLAUDE)) is None


def test_repeated_section_returns_none():
    assert parse(report() + "\n" + SECTION_TOOLS) is None


def test_drops_repo_not_in_candidates():
    parsed = parse(report(tools=["a/one", "fake/repo", "b/two"]))

    assert parsed.tools == ["a/one", "b/two"]
    assert "fake/repo" not in parsed.text
    assert parsed.problems == ["후보에 없는 레포 삭제: fake/repo"]


def test_truncates_tools_over_max():
    names = ["a/one", "b/two", "c/three", "d/four", "e/five", "f/six"]

    parsed = parse(report(tools=names))

    assert parsed.tools == names[:5]
    assert "f/six 설명" not in parsed.text
    assert parsed.problems == ["섹션 1이 5개를 넘어 삭제: f/six"]


def test_removes_appendix_duplicate_of_tools():
    parsed = parse(report(tools=["a/one"], appendix=["a/one", "b/two"]))

    assert parsed.appendix == ["b/two"]
    assert parsed.text.count("<!-- repo:a/one -->") == 1
    assert parsed.problems == ["섹션 1과 겹치는 별첨 삭제: a/one"]


def test_truncates_appendix_over_max():
    parsed = parse(report(appendix=["a/one", "b/two", "c/three", "d/four"]))

    assert parsed.appendix == ["a/one", "b/two", "c/three"]
    assert parsed.problems == ["별첨이 3개를 넘어 삭제: d/four"]


def test_drops_repeated_repo_in_same_section():
    parsed = parse(report(tools=["a/one", "a/one"]))

    assert parsed.tools == ["a/one"]
    assert parsed.problems == ["같은 레포가 반복되어 삭제: a/one"]


def test_repo_name_case_is_normalized_to_candidate():
    """GitHub 레포 이름은 대소문자를 구분하지 않아 에이전트가 바꿔 쓸 수 있다."""
    parsed = parse(report(tools=["A/One"]))

    assert parsed.tools == ["a/one"]
    assert parsed.problems == []


def test_empty_sections_are_valid():
    """빈 주에도 리포트는 나간다. 항목이 없는 섹션은 문제가 아니다."""
    parsed = parse(report(claude="이번 주 주요 변경 없음\n"))

    assert parsed.tools == []
    assert parsed.appendix == []
    assert parsed.problems == []


def test_markers_tolerate_extra_spaces():
    text = report(tools=["a/one"]).replace("<!-- repo:a/one -->", "<!--repo: a/one  -->")

    assert parse(text).tools == ["a/one"]


def test_template_has_markers_in_order():
    """에이전트가 따를 템플릿이 검증 규칙과 어긋나지 않는다."""
    from pathlib import Path

    template = Path("prompts/report-template.md").read_text(encoding="utf-8")

    assert parse_report(template, {"{owner}/{repo}"}, 5, 3) is not None
