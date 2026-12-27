import time

import pytest
import requests
import responses

from scout.github import GitHubClient, RateLimitExhausted

API = "https://api.github.com"
RATE_LIMITED = {"message": "You have exceeded a secondary rate limit."}


@pytest.fixture
def mocked():
    with responses.RequestsMock() as mock:
        yield mock


@pytest.fixture
def sleeps():
    return []


@pytest.fixture
def client(sleeps):
    return GitHubClient("test-token", sleep=sleeps.append)


def repos(start, count):
    return [{"full_name": f"owner/repo{i}"} for i in range(start, start + count)]


def test_search_paginates_until_items_exhausted(mocked, client):
    for page, items in ((1, repos(0, 100)), (2, repos(100, 40))):
        mocked.get(
            f"{API}/search/repositories",
            json={"total_count": 140, "incomplete_results": False, "items": items},
            match=[
                responses.matchers.query_param_matcher(
                    {"q": "mcp", "sort": "stars", "per_page": 100, "page": page}
                )
            ],
        )

    items, total = client.search_repos("mcp")

    assert len(items) == 140
    assert total == 140
    assert client.calls["search"] == 2
    assert client.calls["core"] == 0


def test_search_counts_incomplete_results(mocked, client):
    mocked.get(
        f"{API}/search/repositories",
        json={"total_count": 1, "incomplete_results": True, "items": repos(0, 1)},
    )

    client.search_repos("mcp")

    assert client.incomplete_searches == 1


def test_waits_on_secondary_rate_limit_then_succeeds(mocked, client, sleeps):
    mocked.get(f"{API}/repos/a/b", status=403, headers={"retry-after": "30"})
    mocked.get(f"{API}/repos/a/b", json={"full_name": "a/b"})

    assert client.repo("a/b") == {"full_name": "a/b"}
    assert sleeps == [30]
    assert client.calls["core"] == 2


def test_waits_until_reset_when_remaining_zero(mocked, client, sleeps):
    mocked.get(
        f"{API}/repos/a/b",
        status=403,
        headers={
            "x-ratelimit-remaining": "0",
            "x-ratelimit-reset": str(int(time.time()) + 10),
        },
    )
    mocked.get(f"{API}/repos/a/b", json={"full_name": "a/b"})

    client.repo("a/b")

    assert sleeps == [pytest.approx(10, abs=2)]


def test_raises_after_max_retries(mocked, client, sleeps):
    limited = mocked.get(f"{API}/repos/a/b", status=403, json=RATE_LIMITED)

    with pytest.raises(RateLimitExhausted):
        client.repo("a/b")

    assert limited.call_count == 6
    assert sleeps == [1, 2, 4, 8, 16]


def test_permission_error_is_not_retried(mocked, client, sleeps):
    mocked.get(
        f"{API}/repos/a/b",
        status=403,
        json={"message": "Resource not accessible by integration"},
    )

    with pytest.raises(requests.HTTPError):
        client.repo("a/b")

    assert sleeps == []


def test_retries_get_on_server_error_and_dropped_connection(mocked, client, sleeps):
    mocked.get(f"{API}/repos/a/b", status=502)
    mocked.get(f"{API}/repos/a/b", body=requests.ConnectionError("끊김"))
    mocked.get(f"{API}/repos/a/b", json={"full_name": "a/b"})

    assert client.repo("a/b") == {"full_name": "a/b"}
    assert sleeps == [1, 2]


def test_server_error_raises_after_max_retries(mocked, client):
    mocked.get(f"{API}/repos/a/b", status=502)

    with pytest.raises(requests.HTTPError):
        client.repo("a/b")


def test_create_issue_is_not_retried_on_server_error(mocked, client, sleeps):
    """서버가 이슈를 만든 뒤 오류를 돌려줬을 수 있어 재시도하면 이슈가 중복된다."""
    created = mocked.post(f"{API}/repos/a/b/issues", status=502)

    with pytest.raises(requests.HTTPError):
        client.create_issue("a/b", "제목", "본문", ["weekly-report"])

    assert created.call_count == 1
    assert sleeps == []


def test_create_issue_sends_fields(mocked, client):
    mocked.post(
        f"{API}/repos/a/b/issues",
        status=201,
        json={"number": 1},
        match=[
            responses.matchers.json_params_matcher(
                {"title": "제목", "body": "본문", "labels": ["weekly-report"]}
            )
        ],
    )

    assert client.create_issue("a/b", "제목", "본문", ["weekly-report"]) == {"number": 1}


def test_star_history_sends_version_header_and_returns_none_on_404(mocked, client):
    weeks = [{"week": 1797120000, "total": 1, "days": [1, 0, 0, 0, 0, 0, 0]}]
    mocked.get(
        f"{API}/repos/a/b/stargazers/history",
        json=weeks,
        match=[
            responses.matchers.header_matcher(
                {
                    "X-GitHub-Api-Version": "2026-03-10",
                    "Authorization": "Bearer test-token",
                }
            )
        ],
    )
    mocked.get(f"{API}/repos/gone/repo/stargazers/history", status=404)

    assert client.star_history("a/b") == weeks
    assert client.star_history("gone/repo") is None


def test_repo_returns_none_when_blocked(mocked, client):
    mocked.get(f"{API}/repos/a/b", status=451)

    assert client.repo("a/b") is None


def test_tree_paths_lists_files(mocked, client):
    mocked.get(
        f"{API}/repos/a/b/git/trees/main",
        json={"tree": [{"path": "skills"}, {"path": "skills/x/SKILL.md"}]},
        match=[responses.matchers.query_param_matcher({"recursive": "1"})],
    )

    assert client.tree_paths("a/b", "main") == ["skills", "skills/x/SKILL.md"]


def test_tree_paths_returns_none_for_empty_repo(mocked, client):
    mocked.get(f"{API}/repos/a/b/git/trees/main", status=409)

    assert client.tree_paths("a/b", "main") is None


def test_releases_raises_when_repo_missing(mocked, client):
    """빈 목록을 돌려주면 "이번 주 변경 없음"과 구분할 수 없다."""
    mocked.get(f"{API}/repos/a/b/releases", status=404)

    with pytest.raises(requests.HTTPError):
        client.releases("a/b")


def test_ensure_label_creates_only_when_missing(mocked, client):
    mocked.get(f"{API}/repos/a/b/labels/weekly-report", status=404)
    created = mocked.post(f"{API}/repos/a/b/labels", status=201, json={})
    client.ensure_label("a/b", "weekly-report")
    assert created.call_count == 1

    mocked.replace("GET", f"{API}/repos/a/b/labels/weekly-report", json={})
    client.ensure_label("a/b", "weekly-report")
    assert created.call_count == 1


RAW = "https://raw.githubusercontent.com"


def test_raw_text_returns_utf8_without_token(mocked, client):
    mocked.get(f"{RAW}/a/b/main/skills/x/SKILL.md", body="설명 텍스트".encode("utf-8"))

    assert client.raw_text("a/b", "main", "skills/x/SKILL.md") == "설명 텍스트"
    assert "Authorization" not in mocked.calls[0].request.headers
    assert client.calls["raw"] == 1


def test_raw_text_missing_file_is_none(mocked, client):
    mocked.get(f"{RAW}/a/b/main/README.md", status=404)

    assert client.raw_text("a/b", "main", "README.md") is None


def test_raw_text_quotes_path(mocked, client):
    mocked.get(f"{RAW}/a/b/main/docs/my%20file.md", body="ok")

    assert client.raw_text("a/b", "main", "docs/my file.md") == "ok"
