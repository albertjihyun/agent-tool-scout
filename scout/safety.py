"""후보 레포의 위험 신호 검사. 걸린 레포는 리포트에서 빼고 따로 기록한다.

리포트는 설치 명령까지 붙여 추천하므로, 악성 레포 하나가 섞이면 설치를 권하는 셈이 된다.
여기서는 코드로 확인할 수 있는 사실만 본다. 통과했다고 안전하다는 뜻은 아니다.
"""

import re
from datetime import datetime

# 실행 파일. 레포에 커밋할 이유가 드물고, 2026년 TrojanPony 공격이 이 방식으로 악성코드를 실었다.
BINARY_EXTENSIONS = (".exe", ".dll", ".scr", ".msi")

# 화면에 보이지 않는 글자. 유니코드 태그 문자는 에이전트에게만 읽히는 지시를 숨기는 데 쓰이고,
# 양방향 제어 문자는 보이는 순서와 실제 순서를 다르게 만든다. 이모지 결합 문자(U+200D)는 정상이라 뺀다.
HIDDEN_CHAR_PATTERN = re.compile("[\U000e0000-\U000e007f\u202a-\u202e\u2066-\u2069]")

AGENT_DOCS = ("README.md", "CLAUDE.md", "AGENTS.md")

# 사칭 판단 기준: 같은 이름의 다른 레포가 이만큼 더 인기 있고, 먼저 만들어졌고, 설명이 비슷하다.
LOOKALIKE_STAR_RATIO = 5
LOOKALIKE_MIN_SIMILARITY = 0.5


def binary_files(paths: list[str]) -> list[str]:
    return [path for path in paths if path.lower().endswith(BINARY_EXTENSIONS)]


def hidden_chars(text: str) -> list[str]:
    """발견한 숨은 글자의 코드값. 같은 글자는 한 번만, 처음 나온 순서대로."""
    found: list[str] = []
    for match in HIDDEN_CHAR_PATTERN.finditer(text):
        code = f"U+{ord(match.group()):04X}"
        if code not in found:
            found.append(code)
    return found


def auto_run_signals(paths: list[str]) -> dict:
    """설치하면 명령이 자동으로 실행될 수 있는 설정. 정상 플러그인에도 흔해서 빼지 않고 알리기만 한다."""
    return {
        "plugin_hooks": any(path.endswith("hooks/hooks.json") for path in paths),
        "mcp_config": any(path.rsplit("/", 1)[-1] == ".mcp.json" for path in paths),
    }


def files_to_scan(paths: list[str], max_skill_files: int) -> list[str]:
    """에이전트가 읽게 될 문서: 최상위 README·CLAUDE.md·AGENTS.md와 SKILL.md."""
    top = {path.lower(): path for path in paths if "/" not in path}
    picked = [top[name.lower()] for name in AGENT_DOCS if name.lower() in top]
    skills = [path for path in paths if path.rsplit("/", 1)[-1] == "SKILL.md"]
    return picked + skills[:max_skill_files]


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9가-힣]+", text.lower()))


def is_lookalike(repo: dict, other: dict) -> bool:
    """repo가 other를 흉내 낸 사본으로 보이는가."""
    if repo["full_name"].lower() == other["full_name"].lower():
        return False
    if repo["full_name"].split("/")[1].lower() != other["full_name"].split("/")[1].lower():
        return False
    if other["stargazers_count"] < repo["stargazers_count"] * LOOKALIKE_STAR_RATIO:
        return False
    if _created(other) >= _created(repo):
        return False
    mine, theirs = _words(repo.get("description") or ""), _words(other.get("description") or "")
    if not mine or not theirs:
        return False
    return len(mine & theirs) / len(mine | theirs) >= LOOKALIKE_MIN_SIMILARITY


def _created(item: dict) -> datetime:
    return datetime.fromisoformat(item["created_at"].replace("Z", "+00:00"))


def check_repo(item: dict, paths: list[str], client, max_skill_files: int = 10) -> dict | None:
    """처음 걸린 검사 하나를 돌려준다. 호출이 적은 검사부터 한다."""
    name = item["full_name"]
    if item.get("fork"):
        return {"check": "fork", "detail": "포크 레포"}

    binaries = binary_files(paths)
    if binaries:
        return {"check": "binary", "detail": ", ".join(binaries[:3])}

    for path in files_to_scan(paths, max_skill_files):
        text = client.raw_text(name, item["default_branch"], path)
        found = hidden_chars(text or "")
        if found:
            return {"check": "hidden_chars", "detail": f"{path}: {', '.join(found[:5])}"}

    same_name, _ = client.search_repos(f"{name.split('/')[1]} in:name", max_pages=1)
    for other in same_name:
        if is_lookalike(item, other):
            return {
                "check": "lookalike",
                "detail": f"{other['full_name']} ({other['stargazers_count']} stars)",
            }
    return None
