# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import UserError

from ..tools import format_quantity

FREE_FIELDS = {"product_uom_qty", "product_id", "product_uom_id", "pan_is_rental"}


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    pan_is_rental = fields.Boolean(
        string="Rented",
        compute="_compute_pan_is_rental",
        store=True,
        readonly=False,
        precompute=True,
        help="Rented out for the period of the order. Off: sold.",
    )
    pan_rental_start = fields.Datetime(
        related="order_id.pan_rental_start",
        store=True,
        index="btree_not_null",
        readonly=False,
    )
    pan_rental_stop = fields.Datetime(
        related="order_id.pan_rental_stop", store=True, readonly=False
    )
    pan_rental_status = fields.Selection(related="order_id.pan_rental_status")
    qty_delivered_method = fields.Selection(
        selection_add=[("pan_rental", "Pick-ups")],
        ondelete={"pan_rental": "set null"},
    )
    pan_handover_ids = fields.One2many(
        "pan.rental.handover", "order_line_id", string="Pick-ups and Returns"
    )
    pan_qty_returned = fields.Float(
        string="Returned",
        compute="_compute_pan_qty_returned",
        store=True,
        digits="Product Unit",
    )
    pan_qty_out = fields.Float(
        string="Away",
        compute="_compute_pan_qty_returned",
        store=True,
        digits="Product Unit",
    )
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
        [("late", "Late"), ("longer", "Longer")], readonly=True, copy=False
    )

    # ----------------------------------------------------------------------------------------------- compute

    @api.depends("product_id", "order_id.pan_is_rental")
    def _compute_pan_is_rental(self):
        for line in self:
            line.pan_is_rental = (
                line.order_id.pan_is_rental
                and not line.display_type
                and not line.is_downpayment
                and line.product_id.pan_rent_ok
            )

    @api.depends("pan_is_rental")
    def _compute_qty_delivered_method(self):
        super()._compute_qty_delivered_method()
        for line in self:
            if line.pan_is_rental:
                line.qty_delivered_method = "pan_rental"

    @api.depends(
        "pan_handover_ids.quantity", "pan_handover_ids.kind", "pan_handover_ids.undone"
    )
    def _compute_qty_delivered(self):
        super()._compute_qty_delivered()

    def _prepare_qty_delivered(self):
        quantities = super()._prepare_qty_delivered()
        for line in self:
            if line.qty_delivered_method == "pan_rental":
                quantities[line] = line._pan_sum_handovers("pickup")
        return quantities

    def _pan_sum_handovers(self, kind):
        return sum(
            self.pan_handover_ids.filtered(
                lambda handover: handover.kind == kind and not handover.undone
            ).mapped("quantity")
        )

    @api.depends(
        "pan_handover_ids.quantity", "pan_handover_ids.kind", "pan_handover_ids.undone"
    )
    def _compute_pan_qty_returned(self):
        for line in self:
            line.pan_qty_returned = line._pan_sum_handovers("return")
            line.pan_qty_out = line._pan_sum_handovers("pickup") - line.pan_qty_returned

    def _pan_get_waiting(self):
        """How many still have to be picked up."""
        self.ensure_one()
        return self.product_uom_id.round(self.product_uom_qty - self.qty_delivered)

    def _pan_get_lots(self, kind):
        """The ids of the pieces that can still be picked up or returned, for goods that are followed one by one."""
        return ()

    def _pan_in_product_unit(self, quantity):
        self.ensure_one()
        return self.product_uom_id._compute_quantity(
            quantity, self.product_id.uom_id, round=False
        )

    # ------------------------------------------------------------------------------------------ on a timeline

    @api.model
    def _pan_get_schedule_rows(self, field_name):
        """What there is to rent, also when nobody does: the records for the rows of a timeline, or None."""
        product_fields = self.env["product.product"]
        if self._fields[field_name].comodel_name != product_fields._name:
            return None
        return product_fields.search(
            [
                ("pan_rent_ok", "=", True),
                ("company_id", "in", [*self.env.companies.ids, False]),
            ],
            limit=1000,
        )

    @api.model
    def _pan_get_schedule_notes(self, rows):
        """A few words for a row: ``{id: text}``."""
        if rows._name != "product.product":
            return {}
        pieces = rows._pan_get_pieces(self.env.company)
        return {
            product.id: self.env._(
                "%s pieces",
                format_quantity(self.env, product.uom_id.round(pieces[product])),
            )
            for product in rows
            if pieces[product] is not None
        }

    # ------------------------------------------------------------------------------------------------- price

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
                f"{count} × {price.period_id.name}" if price else False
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
        # Our cost lines have the price they were made with.
        super(
            SaleOrderLine, self.filtered(lambda line: not line.pan_cost_of_id)
        )._compute_price_unit()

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

    def _pan_refresh_price(self):
        """The server's price on lines without a price typed by hand and without an invoice."""
        self.filtered(lambda line: not line.order_id.locked)._compute_price_unit()

    def _pan_charge_longer(self):
        """Makes, changes or empties the line for a longer rental of this invoiced one."""
        self.ensure_one()
        order = self.order_id
        invoiced = self.technical_price_unit
        costs = self.pan_cost_ids.filtered(lambda line: line.pan_cost_kind == "longer")
        fixed = costs.filtered("qty_invoiced")
        todo = costs - fixed
        more = self.currency_id.round(
            self._pan_get_auto_price() - invoiced - sum(fixed.mapped("price_unit"))
        )
        if more <= 0:
            todo.price_unit = 0.0
            if more < 0:
                order.message_post(
                    body=self.env._(
                        "%s is invoiced already. The shorter period did not change its price.",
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
            todo[0].write({"price_unit": more, "name": name})
        else:
            vals = order._pan_prepare_cost_line(
                self, "longer", name, more, self.product_uom_qty
            )
            vals.update(discount=self.discount, tax_ids=[(6, 0, self.tax_ids.ids)])
            self.create([vals])

    # -------------------------------------------------------------------------------------------------- crud

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        rentals = lines.filtered("pan_is_rental")
        for line, vals in zip(lines, vals_list):
            if (
                line.pan_is_rental
                and "price_unit" in vals
                and "technical_price_unit" not in vals
            ):
                # Somebody's own price, which looks like ours to Odoo: a new period would change it.
                line.with_context(
                    sale_write_from_compute=True
                ).technical_price_unit = line._pan_get_auto_price()
        rentals._pan_refresh_price()
        confirmed = rentals.filtered(lambda line: line.state == "sale")
        confirmed.order_id._pan_check_prices()
        confirmed.order_id._pan_take_free()
        rentals.order_id._pan_drop_hold()
        return lines

    def write(self, vals):
        period = {
            name: vals[name]
            for name in ("pan_rental_start", "pan_rental_stop")
            if name in vals
        }
        if period:
            # Both at once, so that they are never checked half changed.
            vals = {name: value for name, value in vals.items() if name not in period}
            self.order_id.write(period)
        if not vals:
            return True
        rentals = self.filtered("pan_is_rental")
        guessed = self.browse()
        if (
            rentals
            and rentals == self
            and not self.env.context.get("sale_write_from_compute")
            and vals.get("price_unit") is not None
            and vals.get("price_unit") == vals.get("technical_price_unit")
        ):
            # What a screen worked out, maybe with a period that changed since. The server does it again.
            guessed = self
            vals = {
                name: value
                for name, value in vals.items()
                if name not in ("price_unit", "technical_price_unit")
            }
        if "pan_is_rental" in vals and any(
            line.pan_is_rental != bool(vals["pan_is_rental"])
            and (line.state != "draft" and line.state != "sent" or line.qty_delivered)
            for line in self
        ):
            raise UserError(
                self.env._("Rented or sold can only change on a quotation.")
            )
        if "product_uom_qty" in vals:
            for line in rentals:
                if (
                    line.product_uom_id.compare(
                        vals["product_uom_qty"], line.qty_delivered
                    )
                    < 0
                ):
                    raise UserError(
                        self.env._(
                            "%(product)s: %(quantity)s are picked up, the order cannot be for less.",
                            product=line.product_id.display_name,
                            quantity=format_quantity(
                                self.env, line.product_uom_id.round(line.qty_delivered)
                            ),
                        )
                    )
        result = super().write(vals)
        guessed._pan_refresh_price()
        if rentals and "product_uom_qty" in vals:
            longer = rentals.pan_cost_ids.filtered(
                lambda line: line.pan_cost_kind == "longer"
            )
            for line in longer:
                line.product_uom_qty = line.pan_cost_of_id.product_uom_qty
        if FREE_FIELDS & vals.keys():
            self.filtered(
                lambda line: line.pan_is_rental and line.state == "sale"
            ).order_id._pan_take_free()
            self.order_id._pan_drop_hold()
        return result

    # ----------------------------------------------------------------------------------------------- invoice

    def _prepare_invoice_line(self, **optional_values):
        values = super()._prepare_invoice_line(**optional_values)
        if self.pan_is_rental and not self.display_type:
            start, stop = self.order_id._pan_format_period()
            values["name"] = f"{values['name']}\n{start} - {stop}"
        return values

    def _pan_get_document_details(self):
        """Lines of text under a product on the pick-up document."""
        self.ensure_one()
        return []
