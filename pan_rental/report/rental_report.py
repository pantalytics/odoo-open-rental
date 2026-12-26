# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models
from odoo.tools import SQL


class RentalReport(models.Model):
    """One row per order line and day it is rented: what each day brought in and how many pieces were out."""

    _name = "pan.rental.report"
    _description = "Rental Analysis"
    _auto = False
    _order = "date desc"
    _rec_name = "order_id"

    date = fields.Date(string="Day", readonly=True)
    order_id = fields.Many2one("sale.order", readonly=True)
    partner_id = fields.Many2one("res.partner", string="Customer", readonly=True)
    user_id = fields.Many2one("res.users", string="Salesperson", readonly=True)
    company_id = fields.Many2one("res.company", readonly=True)
    currency_id = fields.Many2one("res.currency", readonly=True)
    product_id = fields.Many2one("product.product", readonly=True)
    product_tmpl_id = fields.Many2one(
        "product.template", string="Product Template", readonly=True
    )
    categ_id = fields.Many2one(
        "product.category", string="Product Category", readonly=True
    )
    state = fields.Selection(
        [
            ("draft", "Quotation"),
            ("sent", "Quotation Sent"),
            ("sale", "Order"),
            ("cancel", "Cancelled"),
        ],
        readonly=True,
    )
    kind = fields.Selection(
        [
            ("rental", "Rental"),
            ("late", "Late Costs"),
            ("longer", "Longer"),
            ("lost", "Not Coming Back"),
            ("kept", "Kept from Deposit"),
        ],
        readonly=True,
    )
    quantity = fields.Float(string="Piece Days", digits="Product Unit", readonly=True)
    price = fields.Monetary(string="Untaxed Amount", readonly=True)

    @property
    def _table_query(self):
        # Costs come on the day of the return, on the product they were made for. The days are those of the company.
        return SQL(
            """
            WITH lines AS (
                SELECT line.id,
                       line.order_id,
                       line.company_id,
                       COALESCE(line.pan_cost_kind, 'rental') AS kind,
                       COALESCE(rented.product_id, line.product_id) AS product_id,
                       line.price_subtotal / COALESCE(NULLIF(orders.currency_rate, 0), 1) AS price,
                       CASE WHEN line.pan_cost_kind IS NULL
                            THEN line.product_uom_qty * line_unit.factor / unit.factor
                            ELSE 0 END AS quantity,
                       orders.state, orders.partner_id, orders.user_id,
                       (CASE WHEN line.pan_cost_kind IS NULL THEN orders.pan_rental_start
                             ELSE orders.pan_rental_stop END
                         AT TIME ZONE 'UTC' AT TIME ZONE COALESCE(company.pan_rental_tz, 'UTC'))::date AS first_day,
                       ((orders.pan_rental_stop - interval '1 second')
                         AT TIME ZONE 'UTC' AT TIME ZONE COALESCE(company.pan_rental_tz, 'UTC'))::date AS last_day
                  FROM sale_order_line line
                  JOIN sale_order orders ON orders.id = line.order_id
                  JOIN res_company company ON company.id = line.company_id
             LEFT JOIN sale_order_line rented ON rented.id = line.pan_cost_of_id
                  JOIN product_product product ON product.id = line.product_id
                  JOIN product_template template ON template.id = product.product_tmpl_id
                  JOIN uom_uom unit ON unit.id = template.uom_id
                  JOIN uom_uom line_unit ON line_unit.id = line.product_uom_id
                 WHERE orders.pan_is_rental
                   AND (line.pan_is_rental OR line.pan_cost_of_id IS NOT NULL)
                   AND COALESCE(line.pan_cost_kind, '') NOT IN ('deposit', 'deposit_back')
            ), days AS (
                SELECT lines.*,
                       CASE WHEN kind = 'rental' THEN last_day ELSE first_day END AS until
                  FROM lines
            )
            SELECT days.id::bigint * 100000 + (day::date - days.first_day) AS id,
                   day::date AS date,
                   days.order_id, days.partner_id, days.user_id, days.company_id, days.state, days.kind,
                   company.currency_id,
                   days.product_id,
                   product.product_tmpl_id,
                   template.categ_id,
                   days.quantity,
                   days.price / GREATEST(until - first_day + 1, 1) AS price
              FROM days
              JOIN res_company company ON company.id = days.company_id
              JOIN product_product product ON product.id = days.product_id
              JOIN product_template template ON template.id = product.product_tmpl_id
        CROSS JOIN LATERAL generate_series(first_day, GREATEST(until, first_day), interval '1 day') AS day
            """
        )
