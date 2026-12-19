"""config.yml 로딩과 검증."""

import re
from dataclasses import dataclass, fields, is_dataclass
from pathlib import Path
from typing import Any, get_args, get_origin

import yaml


class ConfigError(Exception):
    """설정 파일에 누락되거나 잘못된 값이 있다."""


@dataclass(frozen=True)
class ReportConfig:
    language: str
    issue_title_format: str
    analysis_failed_prefix: str
    label: str


@dataclass(frozen=True)
class SearchConfig:
    keyword_queries: list[str]
    topics: list[str]
    star_floor: int
    created_within_days: int
    pushed_within_days: int
    relevance_pattern: str


@dataclass(frozen=True)
class LimitsConfig:
    star_history_cap: int
    candidates_for_agent: int
    trendshift_min_entries: int
    baseline_skew_days: int
    max_tools: int
    max_appendix: int


@dataclass(frozen=True)
class InflationConfig:
    min_weekly_gain: int
    max_fork_ratio: float
    max_open_issues: int


@dataclass(frozen=True)
class Config:
    owner_login: str
    mention_owner: bool
    report: ReportConfig
    search: SearchConfig
    limits: LimitsConfig
    inflation: InflationConfig


def load_config(path: str | Path) -> Config:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise ConfigError(f"설정 파일을 읽을 수 없다: {error}") from error

    config = _build(Config, data, "")
    try:
        re.compile(config.search.relevance_pattern)
    except re.error as error:
        raise ConfigError(
            f"search.relevance_pattern: 잘못된 정규식이다: {error}"
        ) from error
    return config


def _build(cls: type, data: Any, prefix: str) -> Any:
    if not isinstance(data, dict):
        raise ConfigError(f"{prefix.rstrip('.') or '설정 파일'}: 키-값 형식이어야 한다")

    values = {}
    for field in fields(cls):
        name = prefix + field.name
        if field.name not in data:
            raise ConfigError(f"{name}: 값이 없다")
        values[field.name] = _convert(field.type, data[field.name], name)
    return cls(**values)


def _convert(expected: Any, value: Any, name: str) -> Any:
    if is_dataclass(expected):
        return _build(expected, value, name + ".")
    if get_origin(expected) is list:
        if not isinstance(value, list):
            raise ConfigError(f"{name}: 목록이어야 한다")
        item_type = get_args(expected)[0]
        return [_convert(item_type, item, f"{name}[{i}]") for i, item in enumerate(value)]

    # bool은 int의 하위 타입이라 숫자 자리에 true가 들어오는 것을 따로 막는다.
    accepted = (int, float) if expected is float else expected
    if not isinstance(value, accepted) or (
        isinstance(value, bool) and expected is not bool
    ):
        raise ConfigError(f"{name}: {expected.__name__} 값이어야 한다")
    if isinstance(value, str) and not value.strip():
        raise ConfigError(f"{name}: 빈 값일 수 없다")
    return value
