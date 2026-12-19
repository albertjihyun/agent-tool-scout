from datetime import UTC, date, datetime

from scout.stars import gain_from_history, gain_from_snapshots, pick_baseline
from scout.window import window_for

RUN_DATE = date(2026, 11, 9)
WINDOW = window_for(RUN_DATE)


def week(sunday, days):
    start = datetime(sunday.year, sunday.month, sunday.day, tzinfo=UTC)
    return {"week": int(start.timestamp()), "total": sum(days), "days": days}


def test_gain_from_history_spans_two_weeks():
    weeks = [
        week(date(2026, 11, 8), [10, 0, 0, 0, 0, 0, 0]),
        week(date(2026, 11, 1), [1, 2, 3, 4, 5, 6, 7]),
    ]

    assert gain_from_history(weeks, WINDOW) == 2 + 3 + 4 + 5 + 6 + 7 + 10


def test_gain_from_history_excludes_run_date():
    """실행일은 아직 끝나지 않은 날이라 세지 않는다."""
    weeks = [week(date(2026, 11, 8), [10, 500, 0, 0, 0, 0, 0])]

    assert gain_from_history(weeks, WINDOW) == 10


def test_gain_from_history_new_repo_single_week():
    weeks = [week(date(2026, 11, 1), [0, 0, 0, 0, 5, 6, 7])]

    assert gain_from_history(weeks, WINDOW) == 18


def test_pick_baseline_prefers_closest_to_seven_days():
    dates = [date(2026, 11, 1), date(2026, 11, 2), date(2026, 11, 5)]

    assert pick_baseline(dates, RUN_DATE, skew_days=3) == date(2026, 11, 2)


def test_pick_baseline_none_when_out_of_skew():
    assert pick_baseline([date(2026, 10, 20)], RUN_DATE, skew_days=3) is None


def test_pick_baseline_none_without_snapshots():
    assert pick_baseline([], RUN_DATE, skew_days=3) is None


def test_pick_baseline_ignores_same_week_rerun():
    dates = [date(2026, 11, 2), date(2026, 11, 8)]

    assert pick_baseline(dates, RUN_DATE, skew_days=3) == date(2026, 11, 2)


def test_gain_from_snapshots_scales_interval():
    assert gain_from_snapshots(1100, 1000, interval_days=8) == 88
    assert gain_from_snapshots(1100, 1000, interval_days=7) == 100


def test_gain_from_snapshots_never_negative():
    assert gain_from_snapshots(900, 1000, interval_days=7) == 0
