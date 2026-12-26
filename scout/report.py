"""에이전트가 쓴 리포트를 고정된 표시(마커)로 나누어 검증하고 정리한다.

섹션 제목은 리포트 언어에 따라 달라지므로, 번역되지 않는 HTML 주석 표시로 구조를 알아본다.
"""

import re
from dataclasses import dataclass

SECTION_TOOLS = "<!-- section:tools -->"
SECTION_CLAUDE = "<!-- section:claude-code -->"
SECTION_APPENDIX = "<!-- section:appendix -->"
SECTION_ORDER = ["tools", "claude-code", "appendix"]

_SECTION = re.compile(r"<!--\s*section:\s*([\w-]+)\s*-->")
_REPO = re.compile(r"<!--\s*repo:\s*([\w.-]+/[\w.-]+)\s*-->")


@dataclass
class ParsedReport:
    text: str
    tools: list[str]
    appendix: list[str]
    problems: list[str]


def parse_report(
    text: str, allowed: set[str], max_tools: int, max_appendix: int
) -> ParsedReport | None:
    """섹션 표시가 빠졌거나 순서가 다르면 None. 어긋난 항목은 지우고 이유를 남긴다."""
    found = list(_SECTION.finditer(text))
    if [m.group(1) for m in found] != SECTION_ORDER:
        return None

    canonical = {name.lower(): name for name in allowed}
    problems: list[str] = []
    pieces = [text[: found[0].start()]]
    kept: dict[str, list[str]] = {}
    for index, marker in enumerate(found):
        name = marker.group(1)
        end = found[index + 1].start() if index + 1 < len(found) else len(text)
        section = text[marker.start() : end]
        if name == "claude-code":
            pieces.append(section)
            continue

        limit, label = (max_tools, "섹션 1") if name == "tools" else (max_appendix, "별첨")
        exclude = set(kept.get("tools", []))
        head, blocks = _split_blocks(section)
        pieces.append(head)
        kept[name] = []
        for repo, block in blocks:
            full_name = canonical.get(repo.lower())
            if full_name is None:
                problems.append(f"후보에 없는 레포 삭제: {repo}")
            elif full_name in kept[name]:
                problems.append(f"같은 레포가 반복되어 삭제: {full_name}")
            elif full_name in exclude:
                problems.append(f"섹션 1과 겹치는 별첨 삭제: {full_name}")
            elif len(kept[name]) >= limit:
                problems.append(f"{label}이 {limit}개를 넘어 삭제: {full_name}")
            else:
                kept[name].append(full_name)
                pieces.append(block)

    return ParsedReport("".join(pieces), kept["tools"], kept["appendix"], problems)


def _split_blocks(section: str) -> tuple[str, list[tuple[str, str]]]:
    """섹션을 첫 항목 앞부분과 항목 블록들로 나눈다. 블록은 다음 항목 표시 직전까지다."""
    markers = list(_REPO.finditer(section))
    if not markers:
        return section, []
    blocks = []
    for index, marker in enumerate(markers):
        end = markers[index + 1].start() if index + 1 < len(markers) else len(section)
        blocks.append((marker.group(1), section[marker.start() : end]))
    return section[: markers[0].start()], blocks
