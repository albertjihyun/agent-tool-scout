"""리포트가 다루는 7일 기간."""

from dataclasses import dataclass
from datetime import date, timedelta

WINDOW_DAYS = 7


@dataclass(frozen=True)
class Window:
    start: date
    end: date  # 미포함

    def iso_week_label(self) -> str:
        """기간의 마지막 날이 속한 ISO 주. 예: 2026-W45"""
        year, week, _ = (self.end - timedelta(days=1)).isocalendar()
        return f"{year}-W{week:02d}"


def window_for(run_date: date) -> Window:
    """실행일 직전까지의 완료된 7일(UTC)."""
    return Window(run_date - timedelta(days=WINDOW_DAYS), run_date)
