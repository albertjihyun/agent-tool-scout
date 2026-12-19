from datetime import date
from pathlib import Path

import pytest
import requests
import responses

from scout.trendshift import TrendEntry, fetch_trendshift, parse_trendshift, weekly_url
from scout.window import window_for

URL = "https://trendshift.io/weekly/2026/50"
HTML = (Path(__file__).parent / "fixtures" / "trendshift_weekly.html").read_text(
    encoding="utf-8"
)


def page(data):
    return f'<script>self.__next_f.push([1,"{data}"])</script>'


def test_weekly_url_points_to_completed_week():
    """월요일에 실행하면 막 시작된 주가 아니라 지난주 목록을 읽는다."""
    assert weekly_url(window_for(date(2026, 12, 14))) == URL
    assert (
        weekly_url(window_for(date(2027, 1, 4))) == "https://trendshift.io/weekly/2026/53"
    )


def test_parse_fixture_returns_25_entries():
    entries = parse_trendshift(HTML)

    assert len(entries) == 25
    assert entries[0] == TrendEntry(
        full_name="stablyai/orca",
        description=entries[0].description,
        stars=entries[0].stars,
        stars_gained=19478,
        created_at="2026-03-17T03:28:57Z",
    )
    assert entries[0].description
    assert entries[0].stars > 19478


@pytest.mark.parametrize(
    "html",
    [
        "<html></html>",
        page(r"{\"initialData\":[{\"full_name\":"),
        page(r"{\"initialData\":[{\"name\":\"a/b\"}]}"),
        page(r"{\"initialData\":null}"),
    ],
    ids=["데이터 없음", "잘린 JSON", "필드 이름 변경", "목록이 아님"],
)
def test_parse_returns_empty_on_unknown_markup(html):
    assert parse_trendshift(html) == []


@responses.activate
def test_fetch_returns_entries_and_identifies_itself():
    responses.get(
        URL,
        body=HTML,
        match=[responses.matchers.header_matcher({"User-Agent": "weekly-report-bot/1.0"})],
    )

    entries, failure = fetch_trendshift(requests.Session(), URL)

    assert len(entries) == 25
    assert failure is None


@responses.activate
def test_fetch_reports_failure_reason():
    responses.get(URL, status=500)

    assert fetch_trendshift(requests.Session(), URL) == ([], "HTTP 500")


@responses.activate
def test_fetch_reports_connection_failure():
    responses.get(URL, body=requests.ConnectionError("끊김"))

    assert fetch_trendshift(requests.Session(), URL) == ([], "ConnectionError")


@responses.activate
def test_fetch_reports_unknown_markup():
    responses.get(URL, body="<html></html>")

    assert fetch_trendshift(requests.Session(), URL) == ([], "목록을 찾지 못함")
