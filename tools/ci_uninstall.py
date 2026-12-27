# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
# ruff: noqa: F821
"""Read by `odoo shell` from tools/ci_test.sh: rent something, uninstall, and look at what stayed."""

stock = "pan_lot_ids" in env["sale.order.line"]
values = {"name": "CI Drill", "type": "consu", "pan_rent_ok": True, "taxes_id": False}
if stock:
    values["is_storable"] = True
env.company.pan_deposit_account_id = env["account.account"].create(
    {"name": "Deposits", "code": "219988", "account_type": "liability_current"}
)
drill = env["product.product"].create(
    {
        **values,
        "pan_deposit": 25,
        "pan_rental_price_ids": [
            (0, 0, {"period_id": env.ref("pan_rental.period_day").id, "price": 10})
        ],
    }
)
if stock:
    shelf = env["stock.warehouse"].search([], limit=1).lot_stock_id
    env["stock.quant"]._update_available_quantity(drill, shelf, 5)
    # A second shop, for the return.
    second = env["stock.warehouse"].create({"name": "CI Second", "code": "CI2"})
else:
    drill.pan_rental_pieces = 5
order = env["sale.order"].create(
    {
        "partner_id": env["res.partner"].create({"name": "CI"}).id,
        "pan_is_rental": True,
        "pan_rental_start": "2020-06-01 08:00:00",
        "pan_rental_stop": "2020-06-03 08:00:00",
        "order_line": [(0, 0, {"product_id": drill.id, "product_uom_qty": 2})],
    }
)
order.action_confirm()
action = order.action_pan_pickup()
env[action["res_model"]].with_context(**action["context"]).create({}).action_apply()
line = order.order_line.filtered(lambda line: not line.pan_cost_of_id)
# A deposit of 50 is on the order, and stays there.
assert line.qty_delivered == 2 and order.amount_untaxed == 90, (
    line.qty_delivered,
    order.amount_untaxed,
)
order_id, line_id = order.id, line.id
if "pan_resource_ids" in env["sale.order.line"]:
    role = env["pan.planning.role"].create({"name": "CI Room"})
    env["resource.resource"].create(
        {"name": "101", "resource_type": "material", "pan_role_ids": [(4, role.id)]}
    )
    room = env["product.product"].create(
        {
            "name": "CI Room",
            "type": "service",
            "pan_rent_ok": True,
            "pan_is_planned": True,
            "pan_planning_role_id": role.id,
            "pan_rental_price_ids": [
                (0, 0, {"period_id": env.ref("pan_rental.period_day").id, "price": 10})
            ],
        }
    )
    rented = env["sale.order"].create(
        {
            "partner_id": order.partner_id.id,
            "pan_is_rental": True,
            "pan_rental_start": "2030-06-01 08:00:00",
            "pan_rental_stop": "2030-06-03 08:00:00",
            "order_line": [(0, 0, {"product_id": room.id})],
        }
    )
    rented.action_confirm()
    assert rented.order_line.pan_resource_ids.name == "101"
order._create_invoices().action_post()
if stock:
    extra = {"warehouse_id": second.id}
    order._pan_hand_over("return", [(line, 1, extra)], charge_late=False)
    assert drill.with_context(warehouse_id=second.id).qty_available == 1
quotation = order.copy()
quotation_id, drill_id = quotation.id, drill.id
env.cr.commit()

env["ir.module.module"].search(
    [("name", "=", "pan_rental")]
).button_immediate_uninstall()
env = env(cr=env.registry.cursor())
left = 0
for query in (
    "SELECT count(*) FROM ir_module_module WHERE name LIKE 'pan\\_%rental%' AND state != 'uninstalled'",
    "SELECT count(*) FROM ir_model WHERE model LIKE 'pan.rental%'",
    # The fields of Planning stay, when it is there.
    "SELECT count(*) FROM ir_model_fields f WHERE name LIKE 'pan\\_%' AND NOT EXISTS (SELECT FROM ir_model_data d "
    "WHERE d.model = 'ir.model.fields' AND d.res_id = f.id AND d.module ~ '^pan_(planning|web_gantt)')",
    "SELECT count(*) FROM information_schema.tables WHERE table_name LIKE 'pan\\_rental%'",
    "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' AND column_name LIKE 'pan\\_%' "
    "AND column_name NOT LIKE 'pan\\_planning%' AND NOT EXISTS (SELECT FROM ir_model_fields f "
    "WHERE f.name = column_name AND replace(f.model, '.', '_') = table_name)",
    "SELECT count(*) FROM ir_model_data WHERE module LIKE 'pan\\_%rental%'",
    "SELECT count(*) FROM ir_attachment WHERE res_model LIKE 'pan.rental%'",
    "SELECT count(*) FROM mail_message WHERE model LIKE 'pan.rental%'",
    "SELECT count(*) FROM ir_ui_view WHERE arch_db::text LIKE '%pan\\_rent%'",
    "SELECT count(*) FROM ir_act_window WHERE res_model LIKE 'pan.rental%'",
):
    env.cr.execute(query)
    found = env.cr.fetchone()[0]
    if found:
        print("LEFT BEHIND", found, query)
        left += found
order = env["sale.order"].browse(order_id)
line = env["sale.order.line"].browse(line_id)
if order.state != "sale" or order.amount_untaxed != 90:
    print("NOT CLEAN: the order is now", order.state, order.amount_untaxed)
    left += 1
env.cr.execute(
    "SELECT order_id, qty_delivered_method, qty_delivered FROM sale_order_line WHERE order_id IN %s AND product_id = %s ORDER BY order_id",
    [(order_id, quotation_id), drill_id],
)
found = env.cr.fetchall()
if found != [
    (order_id, "manual", 2),
    (quotation_id, "stock_move" if stock else "manual", 0),
]:
    print("NOT CLEAN: delivered is now", found)
    left += 1
env.cr.execute(
    "SELECT count(*) FROM sale_order_line WHERE qty_delivered_method IS NULL AND display_type IS NULL"
)
if env.cr.fetchone()[0]:
    print("NOT CLEAN: lines without a way to count what was delivered")
    left += 1
# The order still works: a note and an invoice.
order.message_post(body="After")
line.product_uom_qty = 3
env.cr.close()
print("UNINSTALLED" if not left else "NOT CLEAN")
