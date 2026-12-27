# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models


class SaleOrderLine(models.Model):
    """What a rented line costs, before and after its invoice."""

    _inherit = "sale.order.line"

    pan_rental_price_id = fields.Many2one(
        "pan.rental.price", compute="_compute_pan_rental_price", compute_sudo=True
    )
    pan_rental_price_text = fields.Char(
        string="Period", compute="_compute_pan_rental_price", compute_sudo=True
    )
    pan_cost_of_id = fields.Many2one(
        "sale.order.line",
        string="Costs Of",
        readonly=True,
        copy=False,
        index="btree_not_null",
        ondelete="cascade",
    )
    pan_cost_ids = fields.One2many("sale.order.line", "pan_cost_of_id")
    pan_cost_kind = fields.Selection(
        [
            ("late", "Late"),
            ("longer", "Longer"),
            ("lost", "Not Coming Back"),
            ("deposit", "Deposit"),
            ("deposit_back", "Deposit Refund"),
            ("kept", "Kept from Deposit"),
        ],
        readonly=True,
        copy=False,
    )
    pan_fixed_price = fields.Float(
        string="Price of the First Period",
        min_display_digits="Product Price",
        readonly=True,
        copy=False,
        help="What our prices made of the period that was invoiced, or that the first pieces came back in. Empty as "
        "long as that period did not change.",
    )

    @api.depends(
        "pan_is_rental",
        "product_id",
        "order_id.pan_rental_start",
        "order_id.pan_rental_stop",
        "order_id.pricelist_id",
    )
    def _compute_pan_rental_price(self):
        for line in self:
            order = line.order_id
            price, count = self.env["pan.rental.price"], 0
            if line.pan_is_rental and line.product_id:
                price, count = line.product_id._pan_get_rental_price(
                    order.pan_rental_start,
                    order.pan_rental_stop,
                    order.pricelist_id,
                    order.company_id._pan_get_rental_tz(),
                )
            line.pan_rental_price_id = price
            line.pan_rental_price_text = (
                f"{count} × {price.period_id.name}"
                if price.period_id.duration
                else price.period_id.name
            )

    @api.depends("pan_is_rental")
    def _compute_pricelist_item_id(self):
        super()._compute_pricelist_item_id()
        for line in self:
            if line.pan_is_rental:
                line.pricelist_item_id = False

    @api.depends(
        "pan_is_rental", "order_id.pan_rental_start", "order_id.pan_rental_stop"
    )
    def _compute_price_unit(self):
        force = self.env.context.get("force_price_recomputation")
        # Our cost lines have the price they were made with. What an invoice is for keeps its price, as in Odoo, also
        # while the credit note is still a draft. So does what came back before the period changed.
        super(
            SaleOrderLine,
            self.filtered(
                lambda line: (
                    not line.pan_cost_of_id
                    and not (
                        line.pan_is_rental
                        and (
                            line._pan_is_invoiced()
                            or (
                                line._pan_is_fixed()
                                and (line.pan_fixed_price or not force)
                            )
                        )
                    )
                )
            ),
        )._compute_price_unit()

    def _reset_price_unit(self):
        """A longer rental that is invoiced apart is paid for: the line itself is for the rest."""
        super()._reset_price_unit()
        apart = self._pan_get_longer().filtered("qty_invoiced")
        if self.pan_is_rental and apart:
            rest = max(self.price_unit - sum(apart.mapped("price_unit")), 0.0)
            self.update({"price_unit": rest, "technical_price_unit": rest})

    def _pan_get_longer(self):
        return self.pan_cost_ids.filtered(lambda line: line.pan_cost_kind == "longer")

    def _pan_is_fixed(self):
        """Whether another period no longer changes the price of the line itself: it is invoiced, or a part is back."""
        self.ensure_one()
        return self._pan_is_invoiced() or (
            self.product_uom_id.compare(self.pan_qty_returned + self.pan_qty_lost, 0)
            > 0
        )

    def _pan_is_invoiced(self):
        """Also while its credit note can still be thrown away."""
        self.ensure_one()
        return bool(self.qty_invoiced) or any(
            line.move_id.state == "draft" for line in self.sudo().invoice_lines
        )

    def _get_display_price(self):
        if not self.pan_is_rental:
            return super()._get_display_price()
        price = self.order_id._pan_get_total(self.product_id)
        # The price is per piece, the line may count in dozens.
        return self.product_id.uom_id._compute_price(price or 0.0, self.product_uom_id)

    def _pan_has_manual_price(self):
        self.ensure_one()
        currency = self.currency_id or self.env.company.currency_id
        return currency.compare_amounts(self.technical_price_unit, self.price_unit) != 0

    def _pan_get_auto_price(self):
        """The unit price Odoo would make of it now, taxes included or not."""
        self.ensure_one()
        line = self.with_company(self.company_id)
        return line.product_id._get_tax_included_unit_price_from_price(
            line._get_display_price(),
            product_taxes=line.product_id.taxes_id._filter_taxes_by_company(
                line.company_id
            ),
            fiscal_position=line.order_id.fiscal_position_id,
        )

    def _pan_has_new_price(self):
        """The line was made when the product had no price, and now it has one."""
        self.ensure_one()
        currency = self.currency_id or self.env.company.currency_id
        return bool(
            self.pan_is_rental
            and not self.price_unit
            and self.pan_rental_price_id
            and not self._pan_has_manual_price()
            and not self._pan_is_fixed()
            and not currency.is_zero(self._pan_get_auto_price())
        )

    def _pan_format_new_price(self):
        return self.env._(
            "%s has a price now. Update the prices.",
            self.product_id.with_context(display_default_code=False).display_name,
        )

    def _pan_refresh_price(self):
        """The server's price on lines without a price typed by hand and without an invoice."""
        self.filtered(lambda line: not line.order_id.locked)._compute_price_unit()

    def _compute_qty_invoiced(self):
        super()._compute_qty_invoiced()
        ours = self.filtered(lambda line: line.pan_is_rental or line.pan_cost_of_id)
        (ours | ours.pan_cost_of_id)._pan_settle_price()

    def _pan_settle_price(self, force=False):
        """The invoice is gone, or the return undone: one price for the whole period again, instead of what was invoiced and a line for the
        rest. A price typed by hand stays, and with it the line for the rest.

        :param force: also over a price typed by hand
        """
        for line in self.filtered(
            lambda line: line.id and line.pan_is_rental and not line.order_id.locked
        ):
            costs = line._pan_get_longer().filtered("price_unit")
            apart = costs.filtered(lambda cost: cost._pan_is_invoiced())
            rest = costs - apart
            if (
                (not line.pan_fixed_price and not rest)
                or line._pan_is_fixed()
                # Paid for some of the pieces only: there is no one price for all of them.
                or any(
                    line.product_uom_id.compare(
                        cost.product_uom_qty, line.product_uom_qty
                    )
                    for cost in apart
                )
                or (line._pan_has_manual_price() and not force)
            ):
                continue
            rest.price_unit = 0.0
            line.pan_fixed_price = 0.0
            line._compute_price_unit()

    def _pan_charge_longer(self, before):
        """Makes, changes or empties the line for a longer rental of this one, for the pieces that are not back.

        :param before: what our prices made of the period before, for a price typed by hand
        """
        self.ensure_one()
        order = self.order_id
        if not self.pan_fixed_price:
            self.pan_fixed_price = (
                before if self._pan_has_manual_price() else self.technical_price_unit
            )
        costs = self._pan_get_longer()
        kept = self._pan_get_kept()
        # What came back since a longer rental was agreed has paid for that one, not for the next.
        fixed = costs.filtered(
            lambda line: (
                line._pan_is_invoiced()
                or (
                    line.price_unit
                    # Two of a dozen are 0.17, also when nothing came back since.
                    and line.product_uom_id.compare(line.product_uom_qty, kept) > 0
                )
            )
        )
        todo = costs - fixed
        more = self.currency_id.round(
            self._pan_get_auto_price()
            - self.pan_fixed_price
            - sum(fixed.mapped("price_unit"))
        )
        todo[1:].price_unit = 0.0
        if more <= 0 or not kept:
            todo[:1].price_unit = 0.0
            if more < 0:
                order.message_post(
                    body=self.env._(
                        "%s is invoiced already, or a part is back. The shorter period did not change its price.",
                        self.product_id.display_name,
                    )
                )
            return
        start, stop = order._pan_format_period()
        name = self.with_context(lang=order._get_lang()).env._(
            "Longer: %(product)s, %(start)s to %(stop)s",
            product=self.product_id.with_context(
                lang=order._get_lang(), display_default_code=False
            ).display_name,
            start=start,
            stop=stop,
        )
        if todo:
            todo[0].write({"price_unit": more, "name": name, "product_uom_qty": kept})
        else:
            vals = order._pan_prepare_cost_line(self, "longer", name, more, kept)
            vals.update(discount=self.discount, tax_ids=[(6, 0, self.tax_ids.ids)])
            self.create([vals])
