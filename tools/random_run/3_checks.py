# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
# ruff: noqa: F821
"""Every difference between Odoo and the second bookkeeping is printed and counted."""

import traceback
from collections import defaultdict

from odoo.exceptions import AccessError, UserError, ValidationError

differences, tries = [], defaultdict(lambda: [0, 0])


def differ(what):
    differences.append(what)
    print("DIFFERENCE", SEED, step, act, clock[0], what, flush=True)


def attempt(call, expected=None, why=None):
    """Whether it went; ``expected`` None: either is fine."""
    said = ""
    try:
        with env.cr.savepoint():
            call()
            env.flush_all()
        went = True
    except (UserError, ValidationError, AccessError) as error:
        went, said = False, f"{type(error).__name__}: {error}"
    except Exception:
        went = False
        differ(("crash", traceback.format_exc()[-900:]))
    if not went:
        env.invalidate_all()
    tries[act][0 if went else 1] += 1
    if expected is not None and went != expected:
        differ(("expected", expected, "got", went, said, why))
    return went


def is_near(left, right, margin=0.001):
    return abs(left - right) <= margin


def check_order(order):
    record = order.record
    record.invalidate_recordset()
    for line in order.lines:
        row = su["sale.order.line"].browse(line.id)
        got = [
            row.pan_qty_out * line.factor,
            row.pan_qty_returned * line.factor,
            row.pan_qty_lost * line.factor,
        ]
        wanted = [line.away, line.back, line.lost]
        if not all(map(is_near, got, wanted)):
            differ(("quantities", line.name, got, wanted))
        # Odoo rounds what is delivered in the unit of the line.
        if not is_near(row.qty_delivered * line.factor, line.picked, 0.07):
            differ(("picked up", line.name, row.qty_delivered, line.picked))
    if order.state == "sale":
        status = "returned"
        if not any(line.picked for line in order.lines) or any(
            line.waiting > 0 for line in order.lines
        ):
            status = "pickup"
        elif any(line.away > 0 for line in order.lines):
            status = "return"
        if record.pan_rental_status != status:
            differ(("status", record.pan_rental_status, status))
    wanted = sum(line.get_total(order) for line in order.lines) + order.costs
    margin = 0.01 + 0.02 * sum(line.quantity for line in order.lines)
    if not is_near(record.amount_untaxed, wanted, margin):
        rows = [
            (r.name[:30], r.product_uom_qty, r.price_unit) for r in record.order_line
        ]
        differ(("amount", order.id, record.amount_untaxed, wanted, rows))
        order.costs += record.amount_untaxed - wanted


def check_all():
    env.flush_all()
    # As a new request: nothing remembered from an earlier moment.
    env.invalidate_all()
    quants = su["stock.quant"]
    for (name, house), number in shelf.items():
        found = quants.search(
            [
                ("product_id", "=", products[name].id),
                ("location_id.warehouse_id", "=", house),
                ("location_id.usage", "=", "internal"),
            ]
        )
        if not is_near(sum(found.mapped("quantity")), number):
            differ(("shelf", name, house, sum(found.mapped("quantity")), number))
    for company in (AMS, NYC):
        place = company.pan_rental_location_id
        for name in ("chair", "rope", "paint", "drill"):
            found = quants.search(
                [
                    ("product_id", "=", products[name].id),
                    ("location_id", "=", place.id),
                ]
            )
            wanted = sum(
                line.away
                for order in orders
                if order.company == company.id
                for line in order.lines
                if line.name == name
            )
            if place and not is_near(sum(found.mapped("quantity")), wanted):
                got = sum(found.mapped("quantity"))
                differ(("at customers", name, company.name, got, wanted))
    start, stop = make_period()
    for house in houses:
        for name, product in products.items():
            got = product._pan_get_free(start, stop, house.company_id, house)[product]
            wanted = get_free(name, house.id, start, stop)
            if name == "drill":
                wanted = min(wanted, get_free_drills(house.id, start, stop))
            if not is_near(max(got, 0), max(wanted, 0)):
                differ(("free", name, house.name, start, stop, got, wanted))
    for company in (AMS, NYC):
        mine = [order for order in orders if order.company == company.id]
        got = as_user(company.id)["sale.order"].search([("pan_is_short", "=", True)])
        wanted = {
            order.id
            for order in mine
            if order.state == "sale"
            and any(line.waiting > 0 for line in order.lines)
            and order.stop > clock[0]
            and not fits(order)
        }
        got = set(got.ids) & {order.id for order in mine}
        if got != wanted:
            differ(("short", "only Odoo", got - wanted, "only here", wanted - got))
    check_drills()


def check_drills():
    """No serial number is promised to two orders at one moment, apart from what is late for the next one."""
    uses = defaultdict(list)
    for order in orders:
        if order.state != "sale":
            continue
        for line in order.lines:
            for lot in line.lots - line.lots_out if line.waiting > 0 else ():
                uses[lot].append((order.start, order.stop, order.id))
            for lot in line.lots_out:
                end = order.stop
                uses[lot].append((min(order.start, clock[0]), end, order.id))
    for lot, rows in uses.items():
        rows.sort()
        for left, right in zip(rows, rows[1:]):
            if right[0] < left[1] and left[2] != right[2] and lot not in twice:
                differ(("drill twice", lot, left, right))


# A return that was undone after somebody else was promised the same drill.
twice = set()
