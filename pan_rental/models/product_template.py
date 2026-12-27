# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models


class ProductTemplate(models.Model):
    _inherit = "product.template"

    pan_rent_ok = fields.Boolean(string="Rental", help="Can be rented out.")
    pan_rental_price_ids = fields.One2many(
        "pan.rental.price", "product_tmpl_id", string="Rental Prices", copy=True
    )
    pan_rental_price_text = fields.Char(
        string="Rental Price",
        compute="_compute_pan_rental_price_text",
        compute_sudo=True,
    )
    pan_rental_pieces = fields.Float(
        string="Pieces for Rent",
        compute="_compute_pan_rental_pieces",
        inverse="_inverse_pan_rental_pieces",
        digits="Product Unit",
        help="How many there are, also those that are away. 0: not counted.",
    )
    pan_none_left = fields.Boolean(
        related="product_variant_ids.pan_none_left", readonly=False
    )
    pan_preparation_hours = fields.Float(
        string="Preparation Time",
        default=lambda self: self.env.company.pan_preparation_hours,
        help="Hours needed between a return and the next pick-up.",
    )
    pan_late_price_hour = fields.Monetary(
        string="Late Price per Hour",
        default=lambda self: self.env.company.pan_late_price_hour,
    )
    pan_late_price_day = fields.Monetary(
        string="Late Price per Day",
        default=lambda self: self.env.company.pan_late_price_day,
    )

    pan_deposit = fields.Monetary(
        string="Deposit",
        help="What a customer pays for each piece and gets back at the return.",
    )

    pan_service_pickup = fields.Boolean(
        string="Pick-up and Return",
        help="Somebody records when it starts and ends. Off: it goes by the clock of the order.",
    )

    _check_pan_deposit = models.Constraint(
        "CHECK(pan_deposit >= 0)", "The deposit is 0 or more."
    )
    _check_pan_preparation = models.Constraint(
        "CHECK(pan_preparation_hours >= 0)", "The preparation time is 0 or more."
    )

    @api.onchange("pan_rent_ok", "type")
    def _onchange_unit_of_rental(self):
        for template in self:
            template.uom_id = template._pan_get_rental_unit()

    def _pan_get_rental_unit(self):
        """Timesheets makes the unit of a service Hours. Two rooms are not two hours."""
        self.ensure_one()
        hour = self.env.ref("uom.product_uom_hour")
        if (
            not self.pan_rent_ok
            or self.type != "service"
            or not self.uom_id._has_common_reference(hour)
            # Somebody chose it, or 10 hours that are sold would become 10 units.
            or (self._origin.pan_rent_ok and self._origin.uom_id == self.uom_id._origin)
            or self._pan_is_on_orders()
        ):
            return self.uom_id
        return self.env.ref("uom.product_uom_unit")

    def _pan_is_on_orders(self):
        self.ensure_one()
        products = self._origin.with_context(active_test=False).product_variant_ids
        return bool(
            products
            and self.env["sale.order.line"]
            .sudo()
            .search_count([("product_id", "in", products.ids)], limit=1)
        )

    def _pan_has_pickup(self):
        """Whether somebody hands it over. A room or an insurance starts and ends by the clock, unless there is a
        deposit: that goes back at the return."""
        self.ensure_one()
        return self.type != "service" or self.pan_service_pickup or self.pan_deposit > 0

    @api.depends("pan_rental_price_ids.price", "pan_rental_price_ids.period_id")
    def _compute_pan_rental_price_text(self):
        for template in self:
            prices = template.pan_rental_price_ids.filtered(
                lambda price: not price.pricelist_id and price.period_id
            ).sorted(
                lambda price: (price.period_id.unit_order, price.period_id.duration)
            )
            template.pan_rental_price_text = " · ".join(
                price.display_name for price in prices[:3]
            )

    @api.depends("product_variant_ids.pan_rental_pieces")
    @api.depends_context("company")
    def _compute_pan_rental_pieces(self):
        for template in self:
            template.pan_rental_pieces = sum(
                template.product_variant_ids.mapped("pan_rental_pieces")
            )

    def _inverse_pan_rental_pieces(self):
        for template in self:
            if len(template.product_variant_ids) == 1:
                template.product_variant_ids.pan_rental_pieces = (
                    template.pan_rental_pieces
                )

    @api.model
    def _get_configurator_price(
        self, product_or_template, quantity, date, currency, pricelist, **kwargs
    ):
        """In the dialog for variants and optional products: for the period of the order it was opened from."""
        start = fields.Datetime.to_datetime(kwargs.pop("pan_rental_start", None))
        stop = fields.Datetime.to_datetime(kwargs.pop("pan_rental_stop", None))
        product = product_or_template
        if start and stop and product.pan_rent_ok:
            if not product.is_product_variant:
                product = product.product_variant_id
            company = self.env.company
            price = product and product._pan_get_rental_total(
                start,
                stop,
                pricelist,
                company._pan_get_rental_tz(),
                currency,
                company,
                date,
            )
            if product:
                uom = kwargs.get("uom") or product.uom_id
                return product.uom_id._compute_price(price or 0.0, uom), False
        return super()._get_configurator_price(
            product_or_template, quantity, date, currency, pricelist, **kwargs
        )

    @api.model_create_multi
    def create(self, vals_list):
        templates = super().create(vals_list)
        # The variant is made in super(), after the inverse had nobody to write on.
        for template, vals in zip(templates, vals_list):
            if vals.get("pan_rental_pieces"):
                template.pan_rental_pieces = vals["pan_rental_pieces"]
        return templates

    def copy(self, default=None):
        """A price for some variants is for the same ones of the copy, and never for all of them."""
        copies = super().copy(default)
        for template, copy in zip(self, copies):
            variants = {
                product.product_template_attribute_value_ids.product_attribute_value_id: product
                for product in copy.product_variant_ids
            }
            for price in copy.pan_rental_price_ids.filtered("product_ids"):
                values = price.product_ids.mapped(
                    lambda product: (
                        product.product_template_attribute_value_ids.product_attribute_value_id
                    )
                )
                found = [variants[value].id for value in values if value in variants]
                if found:
                    price.product_ids = [(6, 0, found)]
                else:
                    price.unlink()
        return copies
