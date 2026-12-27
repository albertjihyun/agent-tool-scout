from scout.safety import (
    auto_run_signals,
    binary_files,
    check_repo,
    files_to_scan,
    hidden_chars,
    is_lookalike,
)
from tests.fakes import FakeClient, repo_item


def test_binary_files_finds_windows_executables_case_insensitive():
    paths = ["README.md", "bin/GUP.exe", "lib/libcurl.DLL", "install.sh", "a/b.msi", "c.scr"]

    assert binary_files(paths) == ["bin/GUP.exe", "lib/libcurl.DLL", "a/b.msi", "c.scr"]


def test_binary_files_ignores_scripts_and_archives():
    assert binary_files(["install.sh", "setup.ps1", "dist.zip", "exe.md"]) == []


def test_hidden_chars_detects_unicode_tag_characters():
    text = "정상 문장" + "".join(chr(0xE0000 + ord(c)) for c in "runn") + " 끝"

    assert hidden_chars(text) == ["U+E0072", "U+E0075", "U+E006E"]


def test_hidden_chars_detects_bidi_controls():
    assert hidden_chars("a\u202eb\u2066c") == ["U+202E", "U+2066"]


def test_hidden_chars_allows_normal_text_and_emoji_joiner():
    assert hidden_chars("한글 English 日本語 👨\u200d💻") == []


def test_auto_run_signals():
    paths = ["plugins/x/hooks/hooks.json", ".mcp.json", "README.md"]

    assert auto_run_signals(paths) == {"plugin_hooks": True, "mcp_config": True}
    assert auto_run_signals(["README.md"]) == {"plugin_hooks": False, "mcp_config": False}


def test_files_to_scan_picks_readme_agent_docs_and_skill_files_with_cap():
    paths = (
        ["README.md", "CLAUDE.md", "AGENTS.md", "docs/README.md", "src/main.py"]
        + [f"skills/s{i}/SKILL.md" for i in range(15)]
    )

    picked = files_to_scan(paths, max_skill_files=10)

    assert picked[:3] == ["README.md", "CLAUDE.md", "AGENTS.md"]
    assert len(picked) == 13
    assert "docs/README.md" not in picked


def test_lookalike_same_name_much_more_popular_older_similar_description():
    original = repo_item(
        "author/ponytail", stars=20000, created_at="2025-03-01T00:00:00Z",
        description="Claude Code skill for writing tests faster",
    )
    copy = repo_item(
        "someone/ponytail", stars=600, created_at="2026-08-01T00:00:00Z",
        description="Improved Claude Code skill for writing tests faster",
    )

    assert is_lookalike(copy, original)


def test_lookalike_ignores_unrelated_repo_with_common_name():
    other = repo_item(
        "big/skills", stars=50000, created_at="2024-01-01T00:00:00Z",
        description="Official collection of agent skills",
    )
    mine = repo_item(
        "me/skills", stars=3000, created_at="2026-01-01T00:00:00Z",
        description="My dotfiles and shell helpers",
    )

    assert not is_lookalike(mine, other)
    assert not is_lookalike(other, mine)


def test_check_repo_excludes_fork_without_calls():
    client = FakeClient()

    found = check_repo(repo_item("x/y", fork=True), [], client)

    assert found == {"check": "fork", "detail": "포크 레포"}
    assert client.calls["core"] == client.calls["raw"] == client.calls["search"] == 0


def test_check_repo_excludes_binaries():
    found = check_repo(repo_item("x/y"), ["tool/GUP.exe", "README.md"], FakeClient())

    assert found == {"check": "binary", "detail": "tool/GUP.exe"}


def test_check_repo_excludes_hidden_chars_in_skill_file():
    client = FakeClient(
        raw={("x/y", "skills/a/SKILL.md"): "설명\U000E0041\U000E0042"}
    )

    found = check_repo(repo_item("x/y"), ["README.md", "skills/a/SKILL.md"], client)

    assert found == {"check": "hidden_chars", "detail": "skills/a/SKILL.md: U+E0041, U+E0042"}


def test_check_repo_excludes_lookalike():
    original = repo_item(
        "author/ponytail", stars=20000, created_at="2025-03-01T00:00:00Z",
        description="Claude Code skill for writing tests",
    )
    copy = repo_item(
        "someone/ponytail", stars=600, created_at="2026-08-01T00:00:00Z",
        description="Claude Code skill for writing tests",
    )
    client = FakeClient(name_search={"ponytail": [original, copy]})

    found = check_repo(copy, ["README.md"], client)

    assert found == {"check": "lookalike", "detail": "author/ponytail (20000 stars)"}


def test_check_repo_passes_clean_repo():
    client = FakeClient(raw={("x/y", "README.md"): "# 정상 README"})

    assert check_repo(repo_item("x/y"), ["README.md"], client) is None
    assert client.calls["raw"] == 1
    assert client.calls["search"] == 1
