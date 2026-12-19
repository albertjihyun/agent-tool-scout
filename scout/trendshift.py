"""Trendshift 주간 목록. GitHub 검색이 놓치는 레포를 보완한다.

공식 API가 없어 페이지에 들어 있는 데이터를 읽는다. 언제든 바뀌거나 멈출 수 있으므로
실패해도 예외를 내지 않고 이유만 돌려준다.
"""

import json
import re
from dataclasses import dataclass
from datetime import timedelta

import requests

from scout.window import Window

BASE_URL = "https://trendshift.io"
# requests의 기본 이름은 차단된다. 브라우저로 위장하지 않고 봇임을 밝힌다.
USER_AGENT = "weekly-report-bot/1.0"
TIMEOUT_SECONDS = 30

_CHUNK = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)', re.DOTALL)
_DATA_KEY = '"initialData":'


@dataclass(frozen=True)
class TrendEntry:
    full_name: str
    description: str
    stars: int
    stars_gained: int
    created_at: str


def weekly_url(window: Window) -> str:
    """기간의 마지막 날이 속한 ISO 주의 목록 주소."""
    year, week, _ = (window.end - timedelta(days=1)).isocalendar()
    return f"{BASE_URL}/weekly/{year}/{week}"


def parse_trendshift(html: str) -> list[TrendEntry]:
    """알 수 없는 형식이면 빈 목록을 돌려준다."""
    try:
        text = "".join(json.loads(chunk) for chunk in _CHUNK.findall(html))
        _, found, rest = text.partition(_DATA_KEY)
        if not found:
            return []
        items, _ = json.JSONDecoder().raw_decode(rest.lstrip())
        return [
            TrendEntry(
                full_name=item["full_name"],
                description=item["repository_description"] or "",
                stars=item["repository_stars"],
                stars_gained=item["repository_stars_gained"],
                created_at=item["repository_created_at"],
            )
            for item in items
        ]
    except (ValueError, KeyError, TypeError):
        return []


def fetch_trendshift(
    session: requests.Session, url: str
) -> tuple[list[TrendEntry], str | None]:
    """목록과 실패 이유를 돌려준다. 성공하면 이유는 None."""
    try:
        response = session.get(
            url, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT_SECONDS
        )
    except requests.RequestException as error:
        return [], type(error).__name__
    if not response.ok:
        return [], f"HTTP {response.status_code}"
    entries = parse_trendshift(response.text)
    return entries, None if entries else "목록을 찾지 못함"
