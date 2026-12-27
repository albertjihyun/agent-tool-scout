"""테스트용 가짜 GitHub 클라이언트."""

from collections import Counter


def repo_item(name, stars=1000, created_at="2025-01-01T00:00:00Z", **fields):
    """검색 API가 돌려주는 레포 항목과 같은 모양."""
    return {
        "full_name": name,
        "html_url": f"https://github.com/{name}",
        "description": f"{name} 설명",
        "topics": [],
        "stargazers_count": stars,
        "forks_count": 100,
        "open_issues_count": 10,
        "pushed_at": "2026-11-08T00:00:00Z",
        "created_at": created_at,
        "license": {"spdx_id": "MIT"},
        "homepage": "",
        "default_branch": "main",
    } | fields


class FakeClient:
    def __init__(
        self,
        search_items=(),
        histories=None,
        repos=None,
        trees=None,
        releases=(),
        raw=None,
        name_search=None,
    ):
        self.search_items = list(search_items)
        self.raw = raw or {}
        self.name_search = name_search or {}
        self.histories = histories or {}
        self.repos = repos or {}
        self.trees = trees or {}
        self.release_list = list(releases)
        self.history_requests = []
        self.calls = Counter()
        self.incomplete_searches = 0

    def search_repos(self, query, sort="stars", max_pages=10):
        self.calls["search"] += 1
        if query.endswith(" in:name"):
            found = list(self.name_search.get(query.removesuffix(" in:name"), []))
            return found, len(found)
        found = list(self.search_items)
        return found, len(found)

    def star_history(self, full_name):
        self.calls["core"] += 1
        self.history_requests.append(full_name)
        return self.histories.get(full_name)

    def repo(self, full_name):
        self.calls["core"] += 1
        return self.repos.get(full_name)

    def tree_paths(self, full_name, ref):
        self.calls["core"] += 1
        # 따로 정하지 않은 레포는 README만 있는 정상 레포로 본다. None을 넣으면 목록을 못 받은 경우.
        return self.trees.get(full_name, ["README.md"])

    def raw_text(self, full_name, ref, path):
        self.calls["raw"] += 1
        return self.raw.get((full_name, path))

    def releases(self, full_name, per_page=30):
        self.calls["core"] += 1
        return self.release_list[:per_page]


class FakePublishClient:
    def __init__(self):
        self.issues = []
        self.labels = []

    def ensure_label(self, repo, name):
        self.labels.append((repo, name))

    def create_issue(self, repo, title, body, labels):
        self.issues.append({"repo": repo, "title": title, "body": body, "labels": labels})
        return {"number": len(self.issues), "html_url": f"https://github.com/{repo}/issues/1"}
