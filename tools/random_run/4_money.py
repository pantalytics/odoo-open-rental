# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
# ruff: noqa: F821
"""Invoices, credit notes and deposits that go back."""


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
