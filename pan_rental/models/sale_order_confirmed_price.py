# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, models


class SaleOrderLine(models.Model):
    """The price of a confirmed line is agreed. Another number does not change it, and a longer rental never lowers it,
    also not when the periods were counted in another way at the time."""

    _inherit = "sale.order.line"

    def _pan_get_agreed(self):
        """``{line: (price, what our prices make of its period now)}``, of the lines whose price is ours."""
        return {
            line: (line.price_unit, line._pan_get_auto_price())
            for line in self
            if line._pan_has_agreed_price()
        }

    def _pan_has_agreed_price(self):
        self.ensure_one()
        return (
            self.pan_is_rental
            and self.state == "sale"
            and not self._pan_has_manual_price()
            and not self._pan_is_fixed()
            and not self._pan_get_longer()
        )

    def _pan_keep_agreed(self, agreed):
        """After a change: the agreed price again, or what the other period costs."""
        lines = self.exists()
        # Worked out first: a price that is still to come looks like one typed by hand.
        lines.mapped("price_unit")
        for line in lines.filtered(lambda line: line in agreed):
            if line._pan_has_agreed_price():
                line._pan_set_agreed(*agreed[line])

    def _pan_set_agreed(self, price, before):
        self.ensure_one()
        now = self._pan_get_auto_price()
        change = self.currency_id.compare_amounts(now, before)
        if change:
            price = max(price, now) if change > 0 else now
        if self.currency_id.compare_amounts(price, self.price_unit):
            self.with_context(sale_write_from_compute=True).update(
                {"price_unit": price, "technical_price_unit": price}
            )

    @api.depends(
        "pan_is_rental", "order_id.pan_rental_start", "order_id.pan_rental_stop"
    )
    def _compute_price_unit(self):
        super()._compute_price_unit()
        if self.env.context.get("force_price_recomputation"):
            return
        # On a form, so that it shows what saving makes of it.
        for line in self:
            saved = line._origin
            if (
                saved
                and line.id != saved.id
                and line.product_id._origin == saved.product_id
                and line.product_uom_id._origin == saved.product_uom_id
                and saved._pan_has_agreed_price()
                and line._pan_has_agreed_price()
            ):
                line._pan_set_agreed(saved.price_unit, saved._pan_get_auto_price())
