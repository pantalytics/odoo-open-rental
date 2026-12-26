# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
# ruff: noqa: F821
"""What people do, in any order, each with what should come of it."""

from collections import defaultdict
from datetime import timedelta

from odoo.exceptions import UserError


def make_period():
    start = clock[0].replace(minute=0) + timedelta(
        hours=dice.randint(-3, 24 * 9), minutes=dice.choice([0, 0, 30, 17])
    )
    hours = dice.choice([1, 3, 5, 24, 24, 48, 25, 72, 24 * 7, 24 * 9, 24 * 31])
    return start, start + timedelta(hours=hours, minutes=dice.choice([0, 0, 0, 7]))


def pick(test):
    found = [order for order in orders if test(order)]
    return dice.choice(found) if found else None


def get_rented(record):
    return record.order_line.filtered(lambda row: not row.pan_cost_of_id)


def do_new():
    house = dice.choice([houses[0], *houses])
    start, stop = make_period()
    most = {"chair": 9, "drill": 3, "rope": 20, "paint": 5, "tent": 3}
    wanted = []
    for name in dice.sample(list(GOODS), dice.choice([1, 1, 2, 3])):
        if name == "rope" and dice.random() < 0.6:
            wanted.append((name, dice.randint(1, 2), 12))
        elif name == "paint" and dice.random() < 0.1:
            wanted.append((name, 1, 12))
        else:
            wanted.append((name, dice.randint(1, most[name]), 1))
    if dice.random() < 0.1:
        wanted.append((wanted[0][0], 1, 1))
    made = []
    if attempt(
        lambda: made.append(
            as_user(house.company_id.id)["sale.order"].create(
                {
                    "partner_id": customer.id,
                    "pan_is_rental": True,
                    "pan_rental_start": start,
                    "pan_rental_stop": stop,
                    "warehouse_id": house.id,
                    "order_line": [
                        (
                            0,
                            0,
                            {
                                "product_id": products[name].id,
                                "product_uom_qty": quantity,
                                "product_uom_id": (DOZEN if factor == 12 else UNIT).id,
                            },
                        )
                        for name, quantity, factor in wanted
                    ],
                }
            )
        ),
        True,
    ):
        lines = [Line(row, *w) for row, w in zip(get_rented(made[0]), wanted)]
        orders.append(Order(made[0], house, start, stop, lines))
        return orders[-1]


def do_confirm():
    order = pick(lambda o: o.state == "draft")
    if order:
        wanted = fits(order)
        if attempt(order.screen.action_confirm, wanted, order.id):
            order.state = "sale"
            order.read_lots()
    return order


def do_anyway():
    """An administrator says yes to what is not there."""
    order = pick(lambda o: o.state == "draft" and o.stop > clock[0] and not fits(o))
    if not order:
        return None

    def confirm():
        screen = order.screen.with_context(validate_analytic=True)
        action = screen.action_confirm()
        if order.record.state != "draft":
            raise ValueError("confirmed without a question")
        screen.env[action["res_model"]].browse(action["res_id"]).action_confirm()

    if attempt(confirm, True):
        order.state = "sale"
        order.read_lots()
    return order


def do_period():
    order = pick(lambda o: o.state in ("draft", "sale"))
    if not order:
        return None
    if any(line.picked for line in order.lines) or dice.random() < 0.6:
        more = dice.choice([-24, -3, 5, 24, 48, 24 * 7])
        start, stop = order.start, order.stop + timedelta(hours=more)
    else:
        start, stop = make_period()
    if stop <= start:
        return None
    before = (order.start, order.stop, order.get_needs())
    wanted = order.state == "draft" or fits(order, start, stop, promised=before)
    prices = [get_price(line.name, order) for line in order.lines]
    if attempt(
        lambda: order.screen.write(
            {"pan_rental_start": start, "pan_rental_stop": stop}
        ),
        wanted,
        (order.id, start, stop),
    ):
        order.start, order.stop = start, stop
        order.read_lots()
        for line, price in zip(order.lines, prices):
            line.change_period(order, price)
    return order


def do_quantity():
    order = pick(lambda o: o.state in ("draft", "sale") and not o.invoiced)
    if not order:
        return None
    line = dice.choice(order.lines)
    before = (order.start, order.stop, order.get_needs())
    old = line.quantity
    line.quantity = new = max(1, old + dice.choice([-2, -1, 1, 2]))
    wanted = line.pieces >= line.picked and (
        order.state == "draft" or fits(order, promised=before)
    )
    line.quantity = old
    if attempt(
        lambda: order.screen.write(
            {"order_line": [(1, line.id, {"product_uom_qty": new})]}
        ),
        wanted,
        (order.id, line.name, old, new),
    ):
        line.quantity = new
        for row in line.longer:
            row[1] = max(row[1] + new - old, 0)
        order.read_lots()
    return order


def do_handover(kind):
    order = pick(
        lambda o: (
            o.state == "sale"
            and any((x.waiting if kind == "pickup" else x.away) > 0 for x in o.lines)
        )
    )
    if not order:
        return None
    by_id = {line.id: line for line in order.lines}
    some, lose = dice.random() < 0.5, kind == "return" and dice.random() < 0.15
    items, lost = [], []

    def apply():
        dialog = as_user(order.company)["pan.rental.handover.wizard"].create(
            {"order_id": order.id, "kind": kind, "date": clock[0]}
        )
        for row in dialog.line_ids:
            if lose and row.there >= 1 and dice.random() < 0.5:
                row.lost = 1
                row.quantity = row.there - 1
                lost.append((by_id[row.order_line_id.id], 1))
            if some and row.is_serial:
                row.quantity = row.quantity if dice.random() < 0.6 else 0
            elif some:
                row.quantity = dice.randint(0, round(row.quantity))
        for row in dialog.line_ids:
            if row._get_quantity():
                items.append((by_id[row.order_line_id.id], round(row._get_quantity())))
        if not any(row.quantity or row.lost for row in dialog.line_ids):
            raise UserError("nothing")
        dialog.action_apply()

    known = su["pan.rental.handover"].search([], order="id desc", limit=1).id or 0
    went = attempt(apply)
    asked = defaultdict(int)
    for line, pieces in items:
        asked[line.name] += pieces
    if kind == "pickup":
        early = clock[0] < order.start and clock[0] < order.stop
        wanted = bool(items)
        for name, pieces in asked.items():
            if name != "tent" and pieces > shelf[name, order.house]:
                wanted = False
            away = sum(x.away for x in order.lines if x.name == name)
            if early and pieces + away > get_free(
                name, order.house, clock[0], order.stop, order
            ):
                wanted = False
        # Which drill or can of paint it is decides too: there may be none to give.
        if went != wanted and (went or not {"drill", "paint"} & asked.keys()):
            differ(("pick-up expected", wanted, dict(asked), "early", early))
    elif not went and (items or lost):
        differ(("return refused", dict(asked), len(lost)))
    if not went:
        return order
    made = su["pan.rental.handover"].search(
        [("id", ">", known), ("order_id", "=", order.id)], order="id"
    )
    margin = su["res.company"].browse(order.company).pan_late_margin_hours
    is_late = kind == "return" and clock[0] - order.stop > timedelta(hours=margin)
    for handover in made:
        line, pieces, costs = by_id[handover.order_line_id.id], handover.quantity, 0
        if handover.kind == "pickup":
            line.picked += pieces
            move_shelf(line.name, order, -pieces)
        elif handover.kind == "return":
            line.back += pieces
            move_shelf(line.name, order, pieces)
            if is_late:
                costs = get_late(order.stop, clock[0]) * RATE[order.company] * pieces
        else:
            line.lost += pieces
            costs = SALES_PRICE * RATE[order.company] * pieces
            if line.name == "tent":
                tents[order.company] -= pieces
        order.costs += costs
        line.history.append(
            [handover.id, handover.kind, pieces, costs, handover.lot_id.id]
        )
    order.read_lots()
    return order


def move_shelf(name, order, pieces):
    if name != "tent":
        shelf[name, order.house] += pieces


def do_undo():
    order = pick(lambda o: o.state == "sale" and any(x.history for x in o.lines))
    if not order:
        return None
    line = dice.choice([line for line in order.lines if line.history])
    row = dice.choice(line.history)
    handover, kind, pieces, costs, lot = row
    wanted = True
    if kind == "pickup":
        wanted = line.away >= pieces
        if lot:
            # This very drill or can has to be there still.
            left = sum(
                r[2] * (1 if r[1] == "pickup" else -1)
                for r in line.history
                if r[4] == lot
            )
            wanted = wanted and left >= pieces
    elif kind == "return" and line.name != "tent":
        # Somebody else may have it by now.
        wanted = None
    if not attempt(
        as_user(order.company)["pan.rental.handover"].browse(handover).action_undo,
        wanted,
        (order.id, line.name, kind, pieces),
    ):
        return order
    line.history.remove(row)
    if kind == "pickup":
        line.picked -= pieces
        move_shelf(line.name, order, pieces)
    elif kind == "return":
        line.back -= pieces
        move_shelf(line.name, order, -pieces)
        if line.name == "drill":
            twice.add(lot)
    else:
        line.lost -= pieces
        if line.name == "tent":
            tents[order.company] += pieces
        if line.name == "drill":
            twice.add(lot)
    order.costs -= costs
    line.settle(order)
    order.read_lots()
    return order


def do_cancel():
    order = pick(lambda o: o.state in ("draft", "sale"))
    if order:
        wanted = not any(line.picked for line in order.lines)
        if attempt(order.screen._action_cancel, wanted, order.id):
            order.state = "cancel"
    return order


def do_draft():
    order = pick(lambda o: o.state == "cancel" and not o.invoiced)
    if order and attempt(order.screen.action_draft, True):
        order.state = "draft"
    return order


def do_copy():
    order = pick(lambda o: True)
    made = []
    if not order or not attempt(lambda: made.append(order.screen.copy()), True):
        return order
    record = made[0].sudo()
    rented = get_rented(record)
    if len(rented) != len(order.lines):
        differ(("lines of a copy", len(rented), len(order.lines)))
    lines = [
        Line(row, line.name, line.quantity, line.factor)
        for row, line in zip(rented, order.lines)
    ]
    start, stop = record.pan_rental_start, record.pan_rental_stop
    house = su["stock.warehouse"].browse(order.house)
    orders.append(Order(record, house, start, stop, lines))
    if start < clock[0]:
        differ(("a copy in the past", start))
    old = [wall(moment, order.tz) for moment in (order.start, order.stop)]
    new = [wall(moment, order.tz) for moment in (start, stop)]
    if new[1] - new[0] != old[1] - old[0] or new[0].time() != old[0].time():
        differ(("the period of a copy", old, new))
    return orders[-1]


def do_sell():
    house, name = dice.choice(houses), dice.choice(["chair", "rope", "paint"])
    quantity, made = dice.randint(1, 2), []

    def sell():
        order = as_user(house.company_id.id)["sale.order"].create(
            {
                "partner_id": customer.id,
                "warehouse_id": house.id,
                "order_line": [
                    (
                        0,
                        0,
                        {
                            "product_id": products[name].id,
                            "product_uom_qty": quantity,
                        },
                    )
                ],
            }
        )
        order.action_confirm()
        made.append(order.sudo())

    if attempt(sell, True):
        moves = made[0].picking_ids.move_ids
        deliveries.append(
            {
                "name": name,
                "house": house.id,
                "date": moves.date,
                "quantity": quantity,
                "open": True,
                "picking": moves.picking_id,
            }
        )
        wanted = SALES_PRICE * quantity * RATE[house.company_id.id]
        if not is_near(made[0].amount_untaxed, wanted, 0.02):
            differ(("a sale", made[0].amount_untaxed, wanted))


def do_ship():
    waiting = [
        sold
        for sold in deliveries
        if sold["open"] and shelf[sold["name"], sold["house"]] >= sold["quantity"]
    ]
    if not waiting:
        return
    sold = dice.choice(waiting)

    def ship():
        picking = sold["picking"].with_company(sold["picking"].company_id)
        picking.action_assign()
        if picking.move_ids.quantity < sold["quantity"]:
            raise UserError("not there")
        picking.move_ids.picked = True
        picking.with_context(skip_backorder=True)._action_done()

    if attempt(ship):
        sold["open"] = False
        shelf[sold["name"], sold["house"]] -= sold["quantity"]


def do_count():
    house, name = dice.choice(houses), dice.choice(["chair", "rope"])
    number = max(0, shelf[name, house.id] + dice.choice([-2, -1, 1, 2, 3]))

    def tell():
        quants = su["stock.quant"].with_context(inventory_mode=True)
        quants.create(
            {
                "product_id": products[name].id,
                "location_id": house.lot_stock_id.id,
                "inventory_quantity": number,
            }
        ).action_apply_inventory()

    if attempt(tell, True):
        shelf[name, house.id] = number


def do_invoice():
    order = pick(lambda o: o.state == "sale" and not o.invoiced)
    if not order:
        return None
    pay = dice.random() < 0.6

    def invoice():
        move = order.screen._create_invoices().sudo()
        move.action_post()
        if pay and move.amount_residual:
            move.env["account.payment.register"].with_context(
                active_model="account.move", active_ids=move.ids
            ).create({})._create_payments()

    if attempt(invoice, True):
        order.invoiced = True
        # Of an order that was credited before nobody says which payment is for what.
        order.paid = pay and not order.credited
        for line in order.lines:
            if line.name in DEPOSIT:
                more = line.kept + line.back_for - line.held - line.back_for
                line.held += more
                line.held_amount += round(more * line.get_deposit(order), 2)
            for row in line.longer:
                row[2] = True
    return order


def do_credit():
    order = pick(lambda o: o.invoiced and o.state == "sale")

    made = []

    def credit():
        invoices = order.record.invoice_ids.filtered(
            lambda move: (
                move.state == "posted"
                and move.move_type == "out_invoice"
                and move.id not in order.credited
            )
        )
        invoices._reverse_moves(cancel=True)
        made.extend(invoices.ids)

    if order and attempt(credit, True):
        order.invoiced, order.paid = False, False
        order.credited.update(made)
        for line in order.lines:
            line.held, line.held_amount = -line.back_for, -line.back_amount
        # Where the customer had to pay after all, the refund is credited too.
        for move in made:
            for line, pieces, amount in order.refunds.pop(move, ()):
                line.held += pieces
                line.held_amount += amount
                line.back_for -= pieces
                line.back_amount -= amount
        for line in order.lines:
            for row in line.longer:
                row[2] = False
            line.settle(order)
    return order


def do_refund():
    order = pick(lambda o: any(x.get_refundable(o)[0] for x in o.lines))
    if not order:
        # Nothing to give back is a refusal.
        order = pick(lambda o: o.state == "sale")
        if order:
            attempt(lambda: order.screen._pan_refund_deposit(), False, order.id)
        return order
    parts = [(line, *line.get_refundable(order)) for line in order.lines]
    parts = [part for part in parts if part[1]]
    total = round(sum(part[2] for part in parts), 2)
    share = dice.choice([0, 0, 0, 0.3, 1, 1.2])
    keep = round(total * share, 2)
    away = dice.random() < 0.2
    made = []

    def refund():
        dialog = as_user(order.company)["pan.rental.deposit.wizard"].create(
            {"order_id": order.id, "keep": keep}
        )
        if not is_near(dialog.deposit, total, 0.011 * len(parts)):
            differ(("deposit in the dialog", dialog.deposit, total))
        dialog.action_apply()
        made.append(order.record.invoice_ids.sorted("id")[-1])
        if away:
            made[0].unlink()
        else:
            made[0].action_post()

    wanted = keep <= total + 0.001
    if not attempt(refund, wanted, (order.id, keep, total)) or away:
        return order
    move = made[0]
    kinds = move.invoice_line_ids.grouped(lambda x: x.sale_line_ids.pan_cost_kind)
    sign = 1 if move.move_type == "out_refund" else -1
    for kind, amount in (("deposit_back", total), ("kept", -keep)):
        got = sign * sum(kinds[kind].mapped("price_total")) if kind in kinds else 0
        if not is_near(got, amount, 0.011 * len(parts)):
            differ(("refund", kind, got, amount))
    for line, pieces, amount in parts:
        line.held -= pieces
        line.held_amount = round(line.held_amount - amount, 2)
        line.back_for += pieces
        line.back_amount += amount
    order.refunds[move.id] = parts
    for line in order.lines:
        for row in line.longer:
            row[2] = True
    return order


ACTS = {
    "new": (18, do_new),
    "confirm": (16, do_confirm),
    "anyway": (3, do_anyway),
    "period": (10, do_period),
    "quantity": (8, do_quantity),
    "pickup": (18, lambda: do_handover("pickup")),
    "return": (18, lambda: do_handover("return")),
    "undo": (7, do_undo),
    "cancel": (3, do_cancel),
    "copy": (3, do_copy),
    "sell": (3, do_sell),
    "ship": (2, do_ship),
    "count": (3, do_count),
    "invoice": (8, do_invoice),
    "credit": (3, do_credit),
    "refund": (12, do_refund),
    "draft": (1, do_draft),
}
for step in range(STEPS):
    clock[0] += timedelta(minutes=dice.choice([0, 5, 37, 60, 240, 600]))
    act = dice.choices(list(ACTS), [weight for weight, _do in ACTS.values()])[0]
    order = ACTS[act][1]()
    if order:
        check_order(order)
    if step % 3 == 0:
        check_all()
env.cr.rollback()
print("went, refused:", dict(tries))
print(f"RANDOM RUN: seed {SEED}, {STEPS} steps, {len(differences)} differences")
