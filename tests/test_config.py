from pathlib import Path

import pytest
import yaml

from scout.config import ConfigError, load_config

CONFIG_PATH = Path(__file__).parent.parent / "config.yml"


def write_config(tmp_path, change):
    """실제 config.yml을 읽어 change로 고친 임시 설정 파일을 만든다."""
    data = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    change(data)
    path = tmp_path / "config.yml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return path


def test_load_config_reads_defaults():
    cfg = load_config(CONFIG_PATH)

    assert cfg.limits.star_history_cap == 600
    assert cfg.report.language == "ko"
    assert len(cfg.search.keyword_queries) == 2


def test_missing_key_raises(tmp_path):
    path = write_config(tmp_path, lambda data: data.pop("limits"))

    with pytest.raises(ConfigError, match="limits"):
        load_config(path)


def test_invalid_language_raises(tmp_path):
    path = write_config(tmp_path, lambda data: data["report"].update(language=""))

    with pytest.raises(ConfigError, match="report.language"):
        load_config(path)


def test_wrong_type_raises(tmp_path):
    path = write_config(
        tmp_path, lambda data: data["limits"].update(star_history_cap="600")
    )

    with pytest.raises(ConfigError, match="limits.star_history_cap"):
        load_config(path)


def test_invalid_relevance_pattern_raises(tmp_path):
    path = write_config(
        tmp_path, lambda data: data["search"].update(relevance_pattern="(")
    )

    with pytest.raises(ConfigError, match="search.relevance_pattern"):
        load_config(path)


def test_empty_file_raises(tmp_path):
    path = tmp_path / "config.yml"
    path.write_text("", encoding="utf-8")

    with pytest.raises(ConfigError):
        load_config(path)
