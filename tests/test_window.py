from datetime import date

from scout.window import Window, window_for


def test_window_for_monday():
    window = window_for(date(2026, 11, 9))

    assert window == Window(date(2026, 11, 2), date(2026, 11, 9))
    assert window.iso_week_label() == "2026-W45"


def test_iso_week_label_uses_iso_year_at_year_boundary():
    """2027-01-03(일)은 ISO 기준으로 2026년 53주에 속한다."""
    assert window_for(date(2027, 1, 4)).iso_week_label() == "2026-W53"


def test_iso_week_label_pads_single_digit_week():
    assert window_for(date(2027, 1, 11)).iso_week_label() == "2027-W01"
