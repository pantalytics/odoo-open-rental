# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
"""Time and counting, without a database."""

import math
from datetime import UTC, datetime, timedelta
from typing import NamedTuple

from dateutil.relativedelta import relativedelta
from pytz import timezone

from odoo.tools import formatLang

SECOND = 1 / 3600


class Use(NamedTuple):
    """Pieces that are away: from when until when, how many, for which order, and which pieces when known."""

    start: datetime
    stop: datetime
    quantity: float
    order: object
    lots: tuple = ()


def to_wall(moment, tz):
    """A moment of the database (UTC) as the clock on the wall shows it, without a time zone."""
    return (
        moment.replace(tzinfo=UTC)
        .astimezone(timezone(tz or "UTC"))
        .replace(tzinfo=None)
    )


def to_utc(wall, tz):
    """The other way. A time the clock skips or shows twice is taken as winter time."""
    zone = timezone(tz or "UTC")
    return (
        zone.normalize(zone.localize(wall, is_dst=False))
        .astimezone(UTC)
        .replace(tzinfo=None)
    )


def as_time(hours):
    """8.5 is 8:30."""
    minutes = round((hours or 0.0) * 60)
    return timedelta(minutes=min(minutes, 24 * 60 - 1))


def count_periods(start, stop, period, tz):
    """How many times ``period`` it takes to get from ``start`` to ``stop`` (UTC): whole ones, at least one.

    An hour is an hour. The others go by the clock on the wall: a day ends at the same time the next day.
    A period of 0 is a fixed price: always once.
    """
    if not period.duration:
        return 1
    length = period.duration
    if period.unit == "hour":
        return max(
            1, math.ceil((stop - start).total_seconds() / 3600 / length - SECOND)
        )
    first, last = to_wall(start, tz), to_wall(stop, tz)
    if period.overnight and period.unit == "day":
        nights = (last.date() - first.date()).days
        # Coming before the pick-up time, or staying after the return time, takes a night more.
        nights += first < first.replace(hour=0, minute=0, second=0) + as_time(
            period.pickup_time
        )
        nights += last > last.replace(hour=0, minute=0, second=0) + as_time(
            period.return_time
        )
        return max(1, math.ceil(nights / length))
    days = (last - first).total_seconds() / 86400
    if period.unit in ("day", "week"):
        length *= 7 if period.unit == "week" else 1
        return max(1, math.ceil(days / length - SECOND / 24))
    months = length * (12 if period.unit == "year" else 1)
    count = max(1, int(days / 31 / months))
    while first + relativedelta(months=count * months) < last:
        count += 1
    return count


def most_at_once(uses, start, stop):
    """The most that is away at one moment between ``start`` and ``stop``, of ``uses``: (start, stop, quantity)."""
    steps = []
    for begin, end, quantity in uses:
        if begin < stop and end > start:
            steps.append((max(begin, start), 1, quantity))
            steps.append((end, 0, -quantity))
    now = most = 0.0
    # What ends at the moment something else starts makes room for it.
    for __, __, quantity in sorted(steps):
        now += quantity
        most = max(most, now)
    return most


def late_costs(hours, per_day, per_hour):
    """What being ``hours`` late costs: whole days at the day price, the hours of the last day never above a day."""
    # By the minute, as the clock on the wall and the text beside the costs.
    hours = math.ceil(math.floor(hours * 60 + SECOND) / 60)
    if hours <= 0:
        return 0.0
    if not per_day:
        return hours * per_hour
    days, rest = divmod(hours, 24)
    return days * per_day + min(rest * per_hour, per_day)


def format_quantity(env, quantity):
    """A quantity in a sentence: 2 and not 2.0, 1.5 as the reader writes it."""
    if quantity == int(quantity):
        return str(int(quantity))
    return formatLang(env, quantity, dp="Product Unit")
