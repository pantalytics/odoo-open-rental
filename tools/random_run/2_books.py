# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
# ruff: noqa: F821
"""The second bookkeeping: what an order is, costs and keeps away, worked out without our modules."""

import calendar
import math
from collections import defaultdict
from datetime import UTC, timedelta
from zoneinfo import ZoneInfo


def wall(moment, tz):
    return moment.replace(tzinfo=UTC).astimezone(ZoneInfo(tz)).replace(tzinfo=None)


def add_months(date, months):
    month = date.month - 1 + months
    year, month = date.year + month // 12, month % 12 + 1
    last = calendar.monthrange(year, month)[1]
    return date.replace(year=year, month=month, day=min(date.day, last))


def count(start, stop, unit, tz):
    if unit in ("hour", "half_day"):
        length = 3600 * (4 if unit == "half_day" else 1)
        return max(1, math.ceil((stop - start).total_seconds() / length))
    first, last = wall(start, tz), wall(stop, tz)
    if unit == "month":
        months = 1
        while add_months(first, months) < last:
            months += 1
        return months
    length = 86400 * (7 if unit == "week" else 1)
    return max(1, math.ceil((last - first).total_seconds() / length))


def get_price(name, order):
    cheapest = min(
        price * count(order.start, order.stop, unit, order.tz)
        for unit, price in GOODS[name][0]
    )
    return cheapest * RATE[order.company]


def get_late(since, now):
    hours = math.ceil(int((now - since).total_seconds() / 60 + 1e-6) / 60)
    return hours // 24 * LATE_DAY + min(hours % 24 * LATE_HOUR, LATE_DAY)


class Line:
    """Numbers are in pieces, except ``quantity``, of which there are ``factor`` pieces in one."""

    def __init__(self, record, name, quantity, factor):
        self.id, self.name, self.quantity, self.factor = (
            record.id,
            name,
            quantity,
            factor,
        )
        self.picked = self.back = self.lost = 0
        self.history = []  # [handover id, kind, pieces, costs, lot, house]
        self.lots, self.lots_out = set(), set()
        self.first = None  # unit price of the first period, once that does not follow the period any more
        self.longer = []  # [unit price, quantity, invoiced]
        # The deposit: pieces and money on invoices, and the pieces it is refunded for.
        self.held, self.held_amount = 0, 0.0
        self.back_for, self.back_amount = 0, 0.0

    @property
    def pieces(self):
        return self.quantity * self.factor

    @property
    def away(self):
        return self.picked - self.back - self.lost

    @property
    def waiting(self):
        return self.pieces - self.picked

    @property
    def kept(self):
        return self.pieces - self.back - self.lost

    def get_total(self, order):
        unit = self.first
        if unit is None:
            unit = get_price(self.name, order) * self.factor
        return round(round(unit, 2) * self.quantity, 2) + sum(
            round(price * quantity, 2) for price, quantity, _invoiced in self.longer
        )

    def get_deposit(self, order):
        return round(DEPOSIT.get(self.name, 0) * RATE[order.company], 2)

    def get_refundable(self, order):
        """Pieces and amount."""
        pieces = self.held - (0 if order.state == "cancel" else self.kept)
        pieces = min(pieces, self.held)
        if pieces <= 0:
            return 0, 0.0
        return pieces, round(self.held_amount * pieces / self.held, 2)

    def is_fixed(self, order):
        return order.invoiced or self.back + self.lost > 0

    def change_period(self, order, before):
        """Another period while an invoice or a return is there: who still has pieces pays the difference."""
        if self.first is None and not self.is_fixed(order):
            return
        if self.first is None:
            self.first = round(before * self.factor, 2)
        # Odoo keeps hundredths of a dozen.
        kept = round(self.kept / self.factor, 2)
        closed = [x for x in self.longer if x[2] or x[1] > kept + 1e-6]
        more = round(
            round(get_price(self.name, order) * self.factor, 2)
            - self.first
            - sum(x[0] for x in closed),
            2,
        )
        self.longer = closed
        if more > 0 and kept > 1e-6:
            self.longer.append([more, kept, False])

    def settle(self, order):
        """Nothing is invoiced and nothing came back any more: one price again."""
        if not self.is_fixed(order):
            self.first, self.longer = None, []


class Order:
    def __init__(self, record, house, start, stop, lines):
        self.id, self.house, self.company = record.id, house.id, house.company_id.id
        self.tz = house.company_id.pan_rental_tz
        self.start, self.stop, self.state = start, stop, "draft"
        self.invoiced, self.costs, self.lines = False, 0.0, lines
        self.credited, self.refunds, self.paid = set(), {}, False

    @property
    def record(self):
        return su["sale.order"].browse(self.id)

    @property
    def screen(self):
        return as_user(self.company)["sale.order"].browse(self.id)

    def get_needs(self, lines=None):
        needs = defaultdict(float)
        for line in lines or self.lines:
            needs[line.name] += line.kept
        return needs

    def read_lots(self):
        for line in self.lines:
            if line.name != "drill":
                continue
            record = su["sale.order.line"].browse(line.id)
            line.lots = set(record.pan_lot_ids.ids)
            line.lots_out = set()
            for _id, kind, _pieces, _costs, lot, _house in line.history:
                (line.lots_out.add if kind == "pickup" else line.lots_out.discard)(lot)


def as_user(company):
    company = su["res.company"].browse(company)
    return (
        su["sale.order"]
        .with_user(user)
        .with_context(allowed_company_ids=company.ids)
        .env
    )


orders, deliveries = [], []


def get_uses(name, house, skip=None, before=FOREVER):
    """From when until when, how many: what waits for its customer, what a customer has, what is sold."""
    company = su["stock.warehouse"].browse(house).company_id.id
    uses = []
    for order in orders:
        if order is skip or order.state != "sale":
            continue
        if order.company != company or (name != "tent" and order.house != house):
            continue
        begin = order.start - timedelta(hours=GOODS[name][1])
        end = order.stop if order.stop >= clock[0] else clock[0] + DAY
        for line in order.lines:
            if line.name == name and line.waiting > 0 and order.start < before:
                waiting = line.lots - line.lots_out
                uses.append((begin, order.stop, line.waiting, waiting))
            if line.name == name and line.away > 0:
                uses.append((min(begin, clock[0]), end, line.away, line.lots_out))
    for sold in deliveries:
        if sold["name"] == name and sold["house"] == house and sold["open"]:
            uses.append((sold["date"], FOREVER, sold["quantity"], set()))
    return uses


def get_pieces(name, house):
    if name == "tent":
        return tents[su["stock.warehouse"].browse(house).company_id.id]
    return shelf[name, house] + sum(
        line.away
        for order in orders
        if order.house == house and order.state == "sale"
        for line in order.lines
        if line.name == name
    )


def get_free(name, house, start, stop, skip=None):
    preparation = timedelta(hours=GOODS[name][1])
    start -= preparation
    uses = [
        use
        for use in get_uses(name, house, skip, stop + preparation)
        if use[0] < stop and use[1] > start
    ]
    moments = [start, *(use[0] for use in uses if use[0] > start)]
    return get_pieces(name, house) - max(
        sum(use[2] for use in uses if use[0] <= moment < use[1]) for moment in moments
    )


def get_shelf_drills(house):
    quants = su["stock.quant"].search(
        [
            ("product_id", "=", products["drill"].id),
            ("quantity", ">", 0),
            ("location_id.warehouse_id", "=", house),
        ]
    )
    return set(quants.lot_id.ids)


def get_free_drills(house, start, stop, skip=None):
    """How many serial numbers nobody has in the whole period."""
    lots = get_shelf_drills(house)
    for order in orders:
        if order.state == "sale" and order.house == house:
            for line in order.lines:
                lots |= line.lots_out
    return len(lots - get_busy_drills(house, start, stop, skip))


def get_busy_drills(house, start, stop, skip=None):
    busy = set()
    for begin, end, _pieces, taken in get_uses("drill", house, skip, stop):
        if begin < stop and end > start:
            busy |= taken
    return busy


def fits(order, start=None, stop=None, lines=None, promised=None):
    """:param promised: (start, stop, needs) of before; as much as that is never refused"""
    start, stop = start or order.start, stop or order.stop
    for name, need in order.get_needs(lines).items():
        if need <= 0:
            continue
        free = get_free(name, order.house, start, stop, order)
        if name == "drill":
            free = min(free, get_free_drills(order.house, start, stop, order))
        if need <= free + 1e-6:
            continue
        if promised and start >= promised[0] and stop <= promised[1]:
            if need <= promised[2].get(name, 0) + 1e-6:
                continue
        return False
    return True
