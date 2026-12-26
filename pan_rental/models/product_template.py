# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import RedirectWarning, UserError


class ProductTemplate(models.Model):
    _inherit = "product.template"

    pan_rent_ok = fields.Boolean(string="Rental", help="Can be rented out.")
    pan_rental_price_ids = fields.One2many(
        "pan.rental.price", "product_tmpl_id", string="Rental Prices", copy=True
    )
    pan_rental_price_text = fields.Char(
        string="Rental Price", compute="_compute_pan_rental_price_text"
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

    _check_pan_deposit = models.Constraint(
        "CHECK(pan_deposit >= 0)", "The deposit is 0 or more."
    )
    _check_pan_preparation = models.Constraint(
        "CHECK(pan_preparation_hours >= 0)", "The preparation time is 0 or more."
    )

    @api.constrains("pan_deposit")
    def _check_pan_deposit_account(self):
        """Said to who sets it up, and not to the first customer."""
        for template in self.filtered("pan_deposit"):
            company = template.company_id or self.env.company
            if company._pan_get_deposit_account(check=False):
                continue
            text = company._pan_format_no_deposit_account()
            if self.env.user.has_group("base.group_system"):
                raise RedirectWarning(
                    text,
                    self.env.ref("pan_rental.settings_action").id,
                    self.env._("Settings"),
                )
            raise UserError(text)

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

    @api.model_create_multi
    def create(self, vals_list):
        templates = super().create(vals_list)
        # The variant is made in super(), after the inverse had nobody to write on.
        for template, vals in zip(templates, vals_list):
            if vals.get("pan_rental_pieces"):
                template.pan_rental_pieces = vals["pan_rental_pieces"]
        return templates
