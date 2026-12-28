"""Schedules in words, and their next run."""

from datetime import UTC, datetime

import pytest

from notion_mirror.runners.schedule import Schedule

NOW = datetime(2026, 12, 27, 12, 0, 30, tzinfo=UTC)


@pytest.mark.parametrize(
    ("schedule", "text"),
    [
        (Schedule("17 3 * * *"), "daily at 03:17 UTC"),
        (Schedule("17 3 * * *", "Europe/Brussels"), "daily at 03:17 Europe/Brussels"),
        (Schedule("5 13 1 * *"), "monthly on day 1 at 13:05 UTC"),
        (Schedule("17 3 * * 1-5"), "Day: *, Month: *, Weekday: 1-5 at 03:17 UTC"),
        (Schedule("*/5 4,5 * * *"), "Day: *, Month: *, Weekday: *, Hours: 4,5, Minutes: */5 (UTC)"),
        (Schedule("@daily"), "@daily"),
    ],
)
def test_words(schedule, text):
    """Simple schedules are easy to read. The others stay as they are."""
    assert str(schedule) == text


@pytest.mark.parametrize(
    ("schedule", "expected"),
    [
        (Schedule("17 3 * * *"), "2026-12-28T03:17:00+00:00"),
        (Schedule("0 12 * * *"), "2026-12-28T12:00:00+00:00"),
        (Schedule("1 12 * * *"), "2026-12-27T12:01:00+00:00"),
        (Schedule("30 13 * * *", "Europe/Brussels"), "2026-12-27T13:30:00+01:00"),
        (Schedule("17 3 1 * *"), "2027-01-01T03:17:00+00:00"),
        (Schedule("17 3 30 * *"), "2026-12-30T03:17:00+00:00"),
    ],
)
def test_next_run(schedule, expected):
    """The next run comes after now, in the time zone of the schedule."""
    assert schedule.next_run(NOW).isoformat() == expected


def test_day_that_not_all_months_have():
    """A month without this day has no run."""
    now = datetime(2027, 1, 31, 12, tzinfo=UTC)
    assert Schedule("0 3 31 * *").next_run(now).isoformat() == "2027-03-31T03:00:00+00:00"


@pytest.mark.parametrize(
    "schedule",
    [
        Schedule("17 3 * * 1-5"),
        Schedule("*/5 * * * *"),
        Schedule("@daily"),
        Schedule("99 3 * * *"),
        Schedule("17 3 * * *", "Mars/Base"),
    ],
)
def test_unknown_next_run(schedule):
    """The next run of other schedules isn't computed."""
    assert schedule.next_run(NOW) is None
