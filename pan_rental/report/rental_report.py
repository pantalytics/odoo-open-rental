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
        """Costs come on the day of the return, on the product they were made for. The days are those of the company.

        Written for the planner of PostgreSQL, see the reports in docs/DESIGN.md:
        - The days of a line come out of unnest(array_fill()), which it takes for 10 rows. The LIMIT, which takes nothing
          off, makes that 1. It takes generate_series() for 1,000, and then compiles every query (JIT), which takes
          longer than the query. With 10 it still does so for a pivot by month and product.
        - unnest(ARRAY[first_day]) is one row. It makes PostgreSQL work out the columns of "lines" once per order line
          instead of once per day, and still use a filter on the state, the company or the order inside.
        - What only describes a row is a LEFT JOIN on an id: it is skipped when nobody asks for it.
        """
        return SQL(
            """
            SELECT lines.id::bigint * 100000 + day.number - 1 AS id,
                   lines.first_day + day.number::int - 1 AS date,
                   lines.order_id, lines.partner_id, lines.user_id, lines.company_id, lines.state, lines.kind,
                   lines.currency_id,
                   lines.product_id,
                   product.product_tmpl_id,
                   template.categ_id,
                   lines.quantity * line_unit.factor / unit.factor AS quantity,
                   day.price
              FROM (
                SELECT line.id,
                       line.order_id,
                       line.company_id,
                       COALESCE(line.pan_cost_kind, 'rental') AS kind,
                       COALESCE(rented.product_id, line.product_id) AS product_id,
                       line.price_subtotal / COALESCE(NULLIF(orders.currency_rate, 0), 1) AS price,
                       CASE WHEN line.pan_cost_kind IS NULL THEN line.product_uom_qty ELSE 0 END AS quantity,
                       line.product_uom_id,
                       orders.state, orders.partner_id, orders.user_id,
                       company.currency_id,
                       unnest(ARRAY[(
                         CASE WHEN line.pan_cost_kind IS NULL THEN orders.pan_rental_start
                              ELSE orders.pan_rental_stop END
                         AT TIME ZONE 'UTC' AT TIME ZONE COALESCE(company.pan_rental_tz, 'UTC'))::date]) AS first_day,
                       CASE WHEN line.pan_cost_kind IS NULL THEN (
                         (orders.pan_rental_stop - interval '1 second')
                         AT TIME ZONE 'UTC' AT TIME ZONE COALESCE(company.pan_rental_tz, 'UTC'))::date END AS last_day
                  FROM sale_order_line line
                  JOIN sale_order orders ON orders.id = line.order_id
                  JOIN res_company company ON company.id = line.company_id
             LEFT JOIN sale_order_line rented ON rented.id = line.pan_cost_of_id
                 WHERE orders.pan_is_rental
                   AND (line.pan_is_rental OR line.pan_cost_of_id IS NOT NULL)
                   AND COALESCE(line.pan_cost_kind, '') NOT IN ('deposit', 'deposit_back')
                   AND line.product_id IS NOT NULL
                   AND line.product_uom_id IS NOT NULL
                   ) lines
         LEFT JOIN product_product product ON product.id = lines.product_id
         LEFT JOIN product_template template ON template.id = product.product_tmpl_id
         LEFT JOIN uom_uom unit ON unit.id = template.uom_id
         LEFT JOIN uom_uom line_unit ON line_unit.id = lines.product_uom_id
        CROSS JOIN LATERAL (
                SELECT price, number
                  FROM unnest(array_fill(
                            lines.price / GREATEST(lines.last_day - lines.first_day + 1, 1),
                            ARRAY[GREATEST(lines.last_day - lines.first_day + 1, 1)]
                       )) WITH ORDINALITY AS every(price, number)
                 LIMIT GREATEST(lines.last_day - lines.first_day + 1, 1)
                   ) day
             WHERE lines.first_day IS NOT NULL
            """
        )
