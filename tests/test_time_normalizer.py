from datetime import date

from football_kg.preprocessing.time_normalizer import intervals_overlap, normalize_season


def test_normalizes_season_separators() -> None:
    assert normalize_season("2015–16") == "2015/16"
    assert normalize_season("2015-16") == "2015/16"
    assert normalize_season("2015/2016") == "2015/16"
    assert normalize_season("2015/18") is None


def test_half_open_intervals_do_not_overlap_at_boundary() -> None:
    assert not intervals_overlap(
        date(2020, 1, 1), date(2021, 1, 1), date(2021, 1, 1), date(2022, 1, 1)
    )
    assert intervals_overlap(
        date(2020, 1, 1), date(2021, 2, 1), date(2021, 1, 1), date(2022, 1, 1)
    )

