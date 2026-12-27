"""GitHub REST API 클라이언트. 레이트 리밋 대기와 페이지네이션을 맡는다."""

import time
from collections import Counter
from collections.abc import Callable
from typing import Any
from urllib.parse import quote

import requests

API_URL = "https://api.github.com"
# 파일 원문. API 한도에 들어가지 않는다.
RAW_URL = "https://raw.githubusercontent.com"
API_VERSION = "2026-03-10"
TIMEOUT_SECONDS = 30
PER_PAGE = 100
# 삭제·비공개 전환(404)이나 법적 차단(451)은 흔한 일이라 예외로 다루지 않는다.
MISSING_STATUSES = (404, 451)


class RateLimitExhausted(Exception):
    """재시도를 다 써도 레이트 리밋이 풀리지 않았다."""


class GitHubClient:
    def __init__(
        self,
        token: str | None,
        session: requests.Session | None = None,
        sleep: Callable[[float], None] = time.sleep,
        max_retries: int = 5,
    ):
        self._session = session or requests.Session()
        self._sleep = sleep
        self._max_retries = max_retries
        self._headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
        }
        if token:
            self._headers["Authorization"] = f"Bearer {token}"
        self.calls: Counter[str] = Counter()
        self.incomplete_searches = 0

    def get(
        self, path: str, params: dict | None = None, headers: dict | None = None
    ) -> requests.Response:
        """404와 451은 예외 없이 응답을 돌려준다."""
        return self._request("GET", path, params=params, headers=headers)

    def search_repos(
        self, query: str, sort: str = "stars", max_pages: int = 10
    ) -> tuple[list[dict], int]:
        items: list[dict] = []
        total = 0
        for page in range(1, max_pages + 1):
            response = self.get(
                "/search/repositories",
                params={"q": query, "sort": sort, "per_page": PER_PAGE, "page": page},
            )
            response.raise_for_status()
            data = response.json()
            total = data["total_count"]
            items.extend(data["items"])
            if data["incomplete_results"]:
                self.incomplete_searches += 1
            if len(data["items"]) < PER_PAGE or len(items) >= total:
                break
        return items, total

    def star_history(self, full_name: str) -> list[dict] | None:
        return self._get_json_or_none(f"/repos/{full_name}/stargazers/history")

    def repo(self, full_name: str) -> dict | None:
        return self._get_json_or_none(f"/repos/{full_name}")

    def tree_paths(self, full_name: str, ref: str) -> list[str] | None:
        path = f"/repos/{full_name}/git/trees/{quote(ref, safe='')}"
        try:
            data = self._get_json_or_none(path, params={"recursive": "1"})
        except requests.HTTPError as error:
            if error.response.status_code == 409:  # 커밋이 없는 빈 레포
                return None
            raise
        return None if data is None else [entry["path"] for entry in data["tree"]]

    def raw_text(self, full_name: str, ref: str, path: str) -> str | None:
        """공개 레포 파일의 원문. 토큰을 보내지 않는다."""
        url = f"{RAW_URL}/{full_name}/{quote(ref, safe='')}/{quote(path)}"
        response = self._request("GET", url, bucket="raw", authorized=False)
        if response.status_code in MISSING_STATUSES:
            return None
        response.encoding = "utf-8"
        return response.text

    def releases(self, full_name: str, per_page: int = 30) -> list[dict]:
        response = self.get(f"/repos/{full_name}/releases", {"per_page": per_page})
        response.raise_for_status()
        return response.json()

    def create_issue(
        self, repo: str, title: str, body: str, labels: list[str]
    ) -> dict:
        response = self._request(
            "POST",
            f"/repos/{repo}/issues",
            json={"title": title, "body": body, "labels": labels},
        )
        response.raise_for_status()
        return response.json()

    def ensure_label(self, repo: str, name: str) -> None:
        if self.get(f"/repos/{repo}/labels/{quote(name, safe='')}").ok:
            return
        self._request(
            "POST", f"/repos/{repo}/labels", json={"name": name}
        ).raise_for_status()

    def _get_json_or_none(self, path: str, params: dict | None = None) -> Any:
        response = self.get(path, params)
        return None if response.status_code in MISSING_STATUSES else response.json()

    def _request(
        self,
        method: str,
        path: str,
        headers: dict | None = None,
        bucket: str | None = None,
        authorized: bool = True,
        **kwargs: Any,
    ) -> requests.Response:
        """path가 /로 시작하면 API 주소, 아니면 완전한 URL로 본다."""
        url = API_URL + path if path.startswith("/") else path
        bucket = bucket or ("search" if path.startswith("/search/") else "core")
        base_headers = (
            self._headers
            if authorized
            else {k: v for k, v in self._headers.items() if k != "Authorization"}
        )
        # 쓰기 요청은 서버 오류에 재시도하지 않는다. 이미 처리됐다면 중복되기 때문이다.
        can_repeat = method == "GET"

        for attempt in range(self._max_retries + 1):
            last = attempt == self._max_retries
            backoff = 2**attempt
            self.calls[bucket] += 1
            try:
                response = self._session.request(
                    method,
                    url,
                    headers=base_headers | (headers or {}),
                    timeout=TIMEOUT_SECONDS,
                    **kwargs,
                )
            except (requests.ConnectionError, requests.Timeout):
                if last or not can_repeat:
                    raise
                self._sleep(backoff)
                continue

            if _is_rate_limited(response):
                if last:
                    break
                self._sleep(_rate_limit_wait(response, backoff))
                continue
            if response.status_code >= 500 and can_repeat and not last:
                self._sleep(backoff)
                continue
            if response.status_code not in MISSING_STATUSES:
                response.raise_for_status()
            return response

        raise RateLimitExhausted(f"{method} {path}: {self._max_retries}회 재시도 후 포기")


def _is_rate_limited(response: requests.Response) -> bool:
    if response.status_code == 429:
        return True
    # 권한 부족도 403이라, 기다려서 풀리는 경우만 골라낸다.
    return response.status_code == 403 and (
        "retry-after" in response.headers
        or response.headers.get("x-ratelimit-remaining") == "0"
        or "rate limit" in response.text.lower()
    )


def _rate_limit_wait(response: requests.Response, backoff: float) -> float:
    headers = response.headers
    if "retry-after" in headers:
        return int(headers["retry-after"])
    if headers.get("x-ratelimit-remaining") == "0" and "x-ratelimit-reset" in headers:
        # 초 단위로 잘린 시각이라 1초를 더해 초기화 직전에 다시 부르는 일을 막는다.
        return max(0, int(headers["x-ratelimit-reset"]) - time.time()) + 1
    return backoff
