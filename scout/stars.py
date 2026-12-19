"""7일 스타 증가량 계산."""

from datetime import UTC, date, datetime, timedelta

from scout.window import WINDOW_DAYS, Window


def gain_from_history(weeks: list[dict], window: Window) -> int:
    """스타 히스토리 API의 주 단위 배열에서 기간에 드는 날만 더한다."""
    total = 0
    for week in weeks:
        sunday = datetime.fromtimestamp(week["week"], UTC).date()
        for offset, count in enumerate(week["days"]):
            if window.start <= sunday + timedelta(days=offset) < window.end:
                total += count
    return total


def pick_baseline(
    snapshot_dates: list[date], run_date: date, skew_days: int
) -> date | None:
    """7일 전에 가장 가까운 스냅샷 날짜. 오차가 skew_days를 넘으면 None."""

    def skew(snapshot_date: date) -> int:
        return abs((run_date - snapshot_date).days - WINDOW_DAYS)

    closest = min(snapshot_dates, key=skew, default=None)
    if closest is None or skew(closest) > skew_days:
        return None
    return closest


def gain_from_snapshots(current: int, previous: int, interval_days: int) -> int:
    """두 스냅샷의 차이를 7일 기준으로 환산한다. 줄었으면 0으로 본다."""
    return max(0, round((current - previous) * WINDOW_DAYS / interval_days))
