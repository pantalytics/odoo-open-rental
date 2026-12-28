# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from lxml import etree

from odoo import fields
from odoo.fields import Command
from odoo.tests import HttpCase, tagged

from .common import DAY, RentalCase


@tagged("post_install", "-at_install")
class TestQuotation(RentalCase, HttpCase):
    """The overview, and what Odoo's own quotations can do."""

    # ------------------------------------------------------------------------------------------- the overview

    def test_the_overview_starts_with_cards(self):
        action = self.env.ref("pan_rental.order_action")
        self.assertEqual(action.views[0][1], "kanban")
        kinds = [kind for __, kind in action.views]
        self.assertLessEqual({"list", "calendar", "pivot", "graph"}, set(kinds))
        for view_id, kind in action.views:
            self.env["sale.order"].get_view(view_id, kind)
        arch = etree.fromstring(
            self.env["sale.order"].get_view(action.search_view_id.id, "search")["arch"]
        )
        self.assertEqual(
            arch.xpath("//searchpanel/field/@name"),
            ["pan_rental_status", "invoice_status"],
        )

    def test_the_panel_counts(self):
        self.make_order()
        self.make_order(confirm=True)
        self.make_order(self.chair, confirm=True)
        answer = self.env["sale.order"].search_panel_select_range(
            "pan_rental_status",
            enable_counters=True,
            search_domain=[
                ("pan_is_rental", "=", True),
                ("company_id", "=", self.company.id),
            ],
        )
        counts = {row["id"]: row["__count"] for row in answer["values"]}
        self.assertEqual(counts, {"draft": 1, "pickup": 2})

    def test_to_do_today(self):
        now = fields.Datetime.now()
        late = self.make_order(start=now - 3 * DAY, days=1)
        today = self.make_order(self.chair, start=now + timedelta(minutes=1))
        later = self.make_order(self.chair, start=now + 3 * DAY)
        back = self.make_order(self.chair, start=now - 5 * DAY, days=1)
        done = self.make_order(self.chair, start=now - 5 * DAY, days=1)
        orders = late | today | later | back | done
        orders.action_confirm()
        self.hand_over(back, "pickup")
        self.hand_over(done, "pickup")
        self.hand_over(done, "return")
        view = etree.fromstring(self.env.ref("pan_rental.sale_order_search").arch)
        self.assertIn(
            "pan_next_action_date",
            view.xpath("//filter[@name='today']")[0].get("domain"),
        )
        domain = [("pan_next_action_date", "<", "today +1d"), ("id", "in", orders.ids)]
        # A minute before midnight today is tomorrow.
        expected = late | back
        if (now + timedelta(minutes=1)).date() == now.date():
            expected |= today
        self.assertEqual(self.env["sale.order"].search(domain), expected)

    # ------------------------------------------------------------------------- templates and optional products

    def make_template(self, *products):
        self.env.user.group_ids |= self.env.ref(
            "sale_management.group_sale_order_template"
        )
        lines = [Command.create({"product_id": product.id}) for product in products[:1]]
        lines.append(
            Command.create(
                {
                    "name": "Extra",
                    "display_type": "line_section",
                    "is_optional": True,
                    "sequence": 20,
                }
            )
        )
        lines += [
            Command.create(
                {"product_id": product.id, "product_uom_qty": 0, "sequence": 30}
            )
            for product in products[1:]
        ]
        return self.env["sale.order.template"].create(
            {"name": "Party", "sale_order_template_line_ids": lines}
        )

    def test_what_is_only_rented_can_be_in_a_template(self):
        domain = self.env["sale.order.template.line"]._product_id_domain()
        found = self.env["product.product"].search(domain)
        self.assertLessEqual(self.drill | self.napkin, found)

    def test_a_customer_takes_an_optional_rental(self):
        """With its deposit, which the customer does not choose."""
        self.company.pan_deposit_account_id = self.env["account.account"].create(
            {
                "name": "Deposits of customers",
                "code": "299999",
                "account_type": "liability_current",
                "company_ids": [Command.set(self.company.ids)],
            }
        )
        self.chair.pan_deposit = 2
        template = self.make_template(self.drill, self.chair)
        with self.order_form() as form:
            form.partner_id = self.partner
            form.pan_rental_start = self.start
            form.pan_rental_stop = self.start + 3 * DAY
            form.sale_order_template_id = template
        order = form.save()
        self.assertEqual(order.amount_untaxed, 30)
        chair = order.order_line.filtered(lambda line: line.product_id == self.chair)
        deposit = chair.pan_cost_ids
        self.assertEqual(deposit.product_uom_qty, 0)
        self.update_on_portal(order, chair, 10)
        self.assertEqual((chair.product_uom_qty, chair.price_unit), (10, 3))
        self.assertEqual(deposit.product_uom_qty, 10)
        self.assertEqual(order.amount_untaxed, 30 + 30 + 20)
        self.update_on_portal(order, deposit, 0)
        self.assertEqual(deposit.product_uom_qty, 10)
        order.action_confirm()
        self.assertEqual(self.free(self.chair), 190)

    def update_on_portal(self, order, line, quantity):
        self.env.flush_all()
        answer = self.url_open(
            f"/my/orders/{order.id}/update_line_dict",
            json={
                "params": {
                    "access_token": order._portal_ensure_token(),
                    "line_id": line.id,
                    "input_quantity": quantity,
                }
            },
        ).json()
        self.assertNotIn("error", answer)
        self.env.invalidate_all()

    def test_the_dialog_shows_the_price_of_the_period(self):
        """Odoo's dialog for variants and optional products."""
        self.drill.product_tmpl_id.optional_product_ids = (
            self.chair | self.napkin
        ).product_tmpl_id
        self.drill.list_price = 999
        seller = self.salesman("counter")
        seller.password = "counter-counter"
        self.authenticate("counter", "counter-counter")
        params = {
            "product_template_id": self.drill.product_tmpl_id.id,
            "quantity": 1,
            "currency_id": self.company.currency_id.id,
            "so_date": "2031-01-01 00:00:00",
            "company_id": self.company.id,
        }
        period = {
            "pan_rental_start": fields.Datetime.to_string(self.start),
            "pan_rental_stop": fields.Datetime.to_string(self.start + 6 * DAY),
        }

        def ask(**extra):
            answer = self.url_open(
                "/sale/product_configurator/get_values",
                json={"params": {**params, **extra}},
            ).json()
            self.assertNotIn("error", answer)
            result = answer["result"]
            return {
                product["display_name"]: product["price"]
                for product in result["products"] + result["optional_products"]
            }

        self.assertEqual(ask(**period), {"Drill": 50, "Chair": 6, "Napkin": 3})
        self.assertEqual(ask()["Drill"], 999)
