# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import json

from odoo import fields, models
from odoo.exceptions import LockError, UserError
from odoo.tools import format_datetime
from odoo.tools.misc import hash_sign, verify_hash_signed

SCOPE = "pan_rental_undo"
HOURS = 1
# What another period can change on a line, and what somebody else can have done to it since.
PUT_BACK = (
    "name",
    "product_uom_qty",
    "price_unit",
    "technical_price_unit",
    "discount",
    "pan_fixed_price",
)
SAME = (
    "pan_qty_out",
    "pan_qty_returned",
    "pan_qty_lost",
    "qty_delivered",
    "qty_invoiced",
)


class SaleOrder(models.Model):
    """Another period with one move of the hand, and one click to put back exactly what was."""

    _inherit = "sale.order"

    def _pan_get_undo_state(self):
        """The order as it is in the database, in what JSON has."""
        self.ensure_one()
        order = self.sudo()
        # The first writes what waits, the second reads the lines again.
        order.invalidate_recordset()
        order.order_line.invalidate_recordset()
        lines = order.order_line.sorted("id")
        state = {
            "id": order.id,
            "period": [str(order.pan_rental_start), str(order.pan_rental_stop)],
            "state": order.state,
            "locked": order.locked,
            "total": order.amount_total,
            "lines": [[line.id, line._pan_get_undo_values()] for line in lines],
        }
        return json.loads(json.dumps(state))

    def _pan_get_undo_stamp(self):
        """When it was written: what somebody changed that Undo does not look at is a change too."""
        records = self.sudo().order_line.sorted("id")
        return [
            moment.isoformat() if moment else False
            for moment in [
                self.sudo().write_date,
                *(line.write_date for line in records),
            ]
        ]

    def _pan_offer_undo(self, before):
        """What a move of this order did, and the button that puts it back.

        :param before: :meth:`_pan_get_undo_state` from before it
        """
        self.ensure_one()
        after = self._pan_get_undo_state()
        if before["period"] == after["period"]:
            return False
        start, stop = (
            format_datetime(self.env, moment, dt_format="short")
            for moment in (self.pan_rental_start, self.pan_rental_stop)
        )
        values = {
            "order": self.name,
            "start": start,
            "stop": stop,
            "total": self.currency_id.format(after["total"]),
            "before": self.currency_id.format(before["total"]),
        }
        message = (
            self.env._("%(order)s: %(start)s to %(stop)s. Total: %(total)s.", **values)
            if values["total"] == values["before"]
            else self.env._(
                "%(order)s: %(start)s to %(stop)s. Total: %(total)s, was %(before)s.",
                **values,
            )
        )
        # Signed: what comes back from a browser is what we gave it.
        token = hash_sign(
            self.env(su=True),
            SCOPE,
            [self.env.uid, before, after, self._pan_get_undo_stamp()],
            expiration_hours=HOURS,
        )
        return {"message": message, "button": self.env._("Undo"), "token": token}

    def _pan_undo_move(self, token):
        """Puts back exactly what was, or nothing: not when somebody changed the order since, and not when the goods
        are promised to somebody else by now."""
        self.ensure_one()
        self.check_access("write")
        try:
            values = verify_hash_signed(self.env(su=True), SCOPE, str(token))
        except ValueError:
            # Not even a token.
            values = None
        if not values or values[0] != self.env.uid or values[1]["id"] != self.id:
            raise UserError(self.env._("This cannot be undone any more."))
        __, before, after, stamp = values
        try:
            self.lock_for_update(allow_referencing=True)
        except LockError:
            self._pan_refuse_undo()
        if self._pan_get_undo_state() != after or self._pan_get_undo_stamp() != stamp:
            self._pan_refuse_undo()
        start, stop = map(fields.Datetime.to_datetime, before["period"])
        self.write({"pan_rental_start": start, "pan_rental_stop": stop})
        was = dict(before["lines"])
        # The line for a longer rental that came with the move.
        made = self.order_line.filtered(lambda line: line.id not in was)
        made.price_unit = 0.0
        made.unlink()
        for line in self.order_line:
            line._pan_put_back(was[line.id])
        if self._pan_get_undo_state() != before:
            raise UserError(self.env._("This cannot be undone any more."))

    def _pan_refuse_undo(self):
        raise UserError(
            self.env._("Somebody changed %s since. Nothing is undone.", self.name)
        )


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    def _pan_get_undo_values(self):
        self.ensure_one()
        return {
            "product": self.product_id.id,
            **{name: self[name] for name in (*PUT_BACK, *SAME)},
        }

    def _pan_put_back(self, values):
        """After the period is as it was: what our prices, or somebody by hand, made of this line then."""
        self.ensure_one()
        now = self._pan_get_undo_values()
        changed = {name: values[name] for name in PUT_BACK if now[name] != values[name]}
        if changed:
            # Not ours to work out again.
            self.with_context(sale_write_from_compute=True).write(changed)
