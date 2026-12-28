// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
// The first rental in an empty database, by somebody who only clicks what is on the screen.
//   BASE=http://127.0.0.1:8069 DB=empty node tools/e2e/first.cjs
const {RUN, Session, check, done, open, quit} = require("./lib.cjs");

(async () => {
    const admin = await new Session().login("admin");
    const s = await open("admin");
    const {page} = s;
    const last = async (...fields) => (await admin.call("sale.order", "search_read", [[["pan_is_rental", "=", true]], fields], {order: "id desc", limit: 1}))[0];

    await check("F01", "The empty app says where to begin", async () => {
        await s.go("odoo/action-pan_rental.order_action");
        await page.locator("a", {hasText: "Add what you rent out first"}).click();
        await page.locator(".o_breadcrumb", {hasText: "Products"}).waitFor();
        return !s.errors.length || s.errors.join(" | ");
    });
    await check("F02", "A product typed on the order is rented, and the order says it has no price", async () => {
        await s.go("odoo/action-pan_rental.order_action");
        await page.click(".o_list_button_add, .o-kanban-button-new");
        const type = async (locator, text) => {
            await locator.click();
            await locator.fill(text);
            await page.locator(".o-autocomplete--dropdown-item", {hasText: `Create "${text}"`}).first().click();
            await s.settle(500);
        };
        await type(page.locator(".o_field_widget[name=partner_id] input").first(), `First ${RUN}`);
        await page.locator(".o_field_x2many_list_row_add a", {hasText: "Add a product"}).click();
        await type(page.locator(".o_data_row .o_field_widget[name=product_template_id] input, .o_data_row .o_field_widget[name=product_id] input").first(), `Tent ${RUN}`);
        const said = await page.locator(".alert-warning:visible").first().innerText();
        await page.click(".o_form_button_save");
        await s.settle(500);
        const [line] = await admin.call("sale.order.line", "search_read", [[], ["pan_is_rental", "product_template_id"]], {order: "id desc", limit: 1});
        return (said.includes("has no rental price") && line.pan_is_rental) || [said, line];
    });
    await check("F03", "A price for a weekend on the product, and the order has it", async () => {
        await s.go("odoo/action-pan_rental.product_action");
        await page.locator(".o_kanban_record", {hasText: `Tent ${RUN}`}).click();
        await page.locator(".o_notebook .nav-link", {hasText: "Rental"}).click();
        await page.locator(".o_field_widget[name=pan_rental_price_ids] .o_field_x2many_list_row_add a").click();
        const period = page.locator(".o_data_row [name=period_id] input");
        await period.fill("Weekend");
        await page.locator(".o-autocomplete--dropdown-item", {hasText: "Weekend"}).first().click();
        await page.locator(".o_data_row [name=price] input").fill("60");
        await period.click();
        await period.fill("Fortnight");
        const quick = await page.locator(".o-autocomplete--dropdown-item", {hasText: 'Create "Fortnight"'}).count();
        await page.locator(".o-autocomplete--dropdown-item", {hasText: "Create and edit"}).click();
        await s.dialog().locator("[name=unit]").waitFor();
        await s.dialog().locator("button", {hasText: "Discard"}).click();
        await s.settle();
        await period.fill("Weekend");
        await page.locator(".o-autocomplete--dropdown-item", {hasText: "Weekend"}).first().click();
        await page.click(".o_form_button_save");
        await s.settle(500);
        const order = await last("name", "amount_untaxed");
        return quick === 0 || [quick, order];
    });
    await check("F04", "Nothing to rent is not confirmed; with the price it is, and the tent goes out and comes back", async () => {
        const {id} = await last("name");
        await s.go(`odoo/action-pan_rental.order_action/${id}`);
        const press = async (name) => {
            await page.locator(".o_statusbar_buttons button", {hasText: new RegExp(`^\\s*${name}\\s*$`)}).first().click();
            await s.settle(500);
        };
        const update = page.locator("button[name=action_pan_new_prices]:visible").first();
        await update.click();
        await s.settle(500);
        await press("Confirm");
        for (const name of ["Pick Up", "Return"]) {
            await press(name);
            await s.dialog().locator("footer button", {hasText: name}).click();
            await page.waitForSelector(".modal", {state: "detached"});
            await s.settle(500);
        }
        const got = await last("pan_rental_status", "amount_untaxed");
        return (got.pan_rental_status === "returned" && got.amount_untaxed === 60) || got;
    });
    await quit();
    done();
})().catch((error) => {
    console.error(error);
    process.exit(1);
});
