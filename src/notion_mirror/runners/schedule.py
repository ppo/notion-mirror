"""Schedules in the format of cron."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


@dataclass(frozen=True)
class Schedule:
    """A cron line and its time zone. Only “daily” and “monthly” lines are fully understood."""

    cron: str
    timezone: str = "UTC"

    def __str__(self) -> str:
        """Return the schedule in words. What's not simple stays as it is, field by field."""
        fields = self.cron.split()
        if len(fields) != 5:
            return self.cron
        minute, hour, day, month, weekday = fields
        has_time = minute.isdecimal() and hour.isdecimal()
        time = f"{int(hour):02}:{int(minute):02} {self.timezone}" if has_time else ""
        if has_time and self._is_simple():
            return f"daily at {time}" if day == "*" else f"monthly on day {day} at {time}"
        text = f"Day: {day}, Month: {month}, Weekday: {weekday}"
        if has_time:
            return f"{text} at {time}"
        return f"{text}, Hours: {hour}, Minutes: {minute} ({self.timezone})"

    def next_run(self, now: datetime) -> datetime | None:
        """Return when the next run is planned, or None if the line isn't simple."""
        if not self._is_simple():
            return None
        minute, hour, day, *_ = self.cron.split()
        try:
            start = now.astimezone(ZoneInfo(self.timezone))
            start = start.replace(hour=int(hour), minute=int(minute), second=0, microsecond=0)
        except (ValueError, ZoneInfoNotFoundError):
            return None
        # From one 31st to the next, there are at most 62 days.
        for days in range(63):
            time = start + timedelta(days=days)
            if time > now and (day == "*" or int(day) == time.day):
                return time
        return None

    def _is_simple(self) -> bool:
        """Say if the line means “every day” or “every month on a day”, at a fixed time."""
        fields = self.cron.split()
        if len(fields) != 5:
            return False
        minute, hour, day, month, weekday = fields
        return (
            minute.isdecimal()
            and hour.isdecimal()
            and (day == "*" or day.isdecimal())
            and month == weekday == "*"
        )
