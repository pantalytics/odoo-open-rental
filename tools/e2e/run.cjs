// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
// A day at the counter and a visitor on the website, with a mouse and on a phone. Makes its own products and people
// (their names end in RUN, which has to be new to the database), so run it on a database for testing with all modules.
// It turns on paying by wire transfer in the shop and sets the clock of the company to Amsterdam.
//   BASE=http://127.0.0.1:8069 DB=rental node tools/e2e/run.cjs
//   SHOTS=docs/screens: also writes the screenshots
const {BASE, RUN, Session, check, done, open, quit} = require("./lib.cjs");

const pad = (n) => String(n).padStart(2, "0");
// A Tuesday, five weeks from now: nothing of somebody else, and never a closed day.
const tuesday = new Date();
tuesday.setUTCHours(0, 0, 0, 0);
tuesday.setUTCDate(tuesday.getUTCDate() - ((tuesday.getUTCDay() + 6) % 7) + 36);
const day = (days) => {
    const date = new Date(tuesday);
    date.setUTCDate(date.getUTCDate() + days);
    return date;
};
const input = (days, hour) => `${day(days).toISOString().slice(0, 10)}T${pad(hour)}:00`;
// By the clock of Amsterdam, as the database has it.
const utc = (days, hour) => {
    const moment = new Date(`${input(days, hour)}:00Z`);
    const there = Number(new Intl.DateTimeFormat("en-GB", {timeZone: "Europe/Amsterdam", hour: "2-digit", hour12: false}).format(moment));
    moment.setUTCHours(moment.getUTCHours() - ((there - moment.getUTCHours() + 24) % 24));
    return moment.toISOString().slice(0, 19).replace("T", " ");
};
const stamp = (moment) => moment.toISOString().slice(0, 19).replace("T", " ");
// As an American visitor reads and types it.
const shown = (text) => {
    const hour = Number(text.slice(11, 13));
    return `${text.slice(5, 7)}/${text.slice(8, 10)}/${text.slice(0, 4)} ${pad(hour % 12 || 12)}:${text.slice(14, 16)} ${hour < 12 ? "AM" : "PM"}`;
};
const same = (got, wanted) => JSON.stringify(got) === JSON.stringify(wanted) || got;

(async () => {
    const admin = await new Session().login("admin");
    const [me] = await admin.call("res.users", "search_read", [[["login", "=", "admin"]], ["company_id"]]);
    const company = me.company_id[0];
    await admin.call("res.company", "write", [[company], {
        pan_rental_tz: "Europe/Amsterdam", pan_late_margin_hours: 1, pan_rental_min_duration: 0, pan_closed_sun: false,
    }]);
    const [wire] = await admin.call("payment.provider", "search", [[["code", "=", "custom"], ["company_id", "=", company]]]);
    await admin.call("payment.provider", "write", [[wire], {state: "enabled", is_published: true}]);
    const seller = `seller-${RUN}`;
    await admin.create("res.users", {
        name: `Seller ${RUN}`, login: seller, password: seller, email: `${seller}@example.com`, tz: "Europe/Amsterdam",
        group_ids: [[6, 0, [
            await admin.ref("base.group_user"), await admin.ref("sales_team.group_sale_salesman_all_leads"),
            await admin.ref("stock.group_stock_user"), await admin.ref("point_of_sale.group_pos_user"),
        ]]],
    });
    const customer = await admin.create("res.partner", {name: `Customer ${RUN}`});
    const [period, shelf] = [{}, (await admin.call("stock.warehouse", "search_read", [[["company_id", "=", company]], ["lot_stock_id"]]))[0].lot_stock_id[0]];
    for (const name of ["hour", "day", "night", "week"]) {
        period[name] = await admin.ref(`pan_rental.period_${name}`);
    }
    const product = async (name, prices, vals = {}) => {
        const id = await admin.create("product.template", {
            name: `${name} ${RUN}`, type: "consu", is_storable: true, sale_ok: false, pan_rent_ok: true, taxes_id: false,
            pan_preparation_hours: 0, pan_late_price_day: 15, pan_late_price_hour: 4,
            pan_rental_price_ids: Object.entries(prices).map(([unit, price]) => [0, 0, {period_id: period[unit], price}]),
            ...vals,
        });
        return {id, variant: (await admin.get("product.template", id, "product_variant_id"))[0], name: `${name} ${RUN}`};
    };
    const stock = async (variant, quantity, lot = false) => {
        const quant = await admin.call("stock.quant", "create", [{product_id: variant, location_id: shelf, inventory_quantity: quantity, lot_id: lot}], {context: {inventory_mode: true}});
        await admin.call("stock.quant", "action_apply_inventory", [[quant].flat()]);
    };
    const drill = await product("Drill", {day: 10, week: 50}, {tracking: "serial"});
    for (const name of ["D1", "D2"]) {
        await stock(drill.variant, 1, await admin.create("stock.lot", {name: `${name}-${RUN}`, product_id: drill.variant}));
    }
    const chair = await product("Chair", {day: 1});
    await stock(chair.variant, 200);
    const bike = await product("Bike", {hour: 5, day: 20}, {is_published: true});
    await stock(bike.variant, 2);
    const held = await admin.create("account.account", {
        name: `Deposits ${RUN}`, code: `21${String(Date.now()).slice(-7)}`, account_type: "liability_current", reconcile: true,
    });
    await admin.call("res.company", "write", [[company], {pan_deposit_account_id: held}]);
    const saw = await product("Saw", {day: 10}, {tracking: "serial", pan_deposit: 50});
    const saws = {};
    for (const name of ["S1", "S2", "S3"]) {
        saws[name] = await admin.create("stock.lot", {name: `${name}-${RUN}`, product_id: saw.variant});
        await stock(saw.variant, 1, saws[name]);
    }
    const cargo = await product("Cargo bike", {day: 40}, {is_published: true, pan_deposit: 100});
    await stock(cargo.variant, 5);
    const helmet = await product("Helmet", {}, {pan_rent_ok: false, sale_ok: true, list_price: 30, is_published: true, allow_out_of_stock_order: true});
    const order = async (what, quantity, start, stop, confirm = true) => {
        const id = await admin.create("sale.order", {
            partner_id: customer, pan_is_rental: true, pan_rental_start: start, pan_rental_stop: stop,
            order_line: [[0, 0, {product_id: what.variant, product_uom_qty: quantity}]],
        });
        if (confirm) {
            await admin.call("sale.order", "action_confirm", [[id]]);
        }
        return id;
    };
    const read = async (id, ...fields) => (await admin.call("sale.order", "read", [[id], fields]))[0];

    const shot = async (name, screen) => {
        if (process.env.SHOTS) {
            await screen.settle(500);
            await screen.page.screenshot({path: `${process.env.SHOTS}/${name}.png`});
        }
    };
    const clean = (screen) => screen.errors.splice(0).join(" | ") || true;

    // ------------------------------------------------------------------------------------------------ the counter
    const s = await open(seller);
    const {page} = s;
    const field = (name) => page.locator(`.o_form_view .o_field_widget[name=${name}]`).first();
    const pick = async (locator, text) => {
        await locator.click();
        await locator.fill(text);
        await page.locator(".o-autocomplete--dropdown-item", {hasText: text}).first().click();
        await s.settle();
    };
    const press = async (name) => {
        await page.locator(".o_statusbar_buttons button", {hasText: new RegExp(`^\\s*${name}\\s*$`)}).first().click();
        await s.settle(500);
    };
    let made = 0;

    await check("E01", "New order: customer and product give a period and a price at once", async () => {
        await s.go("odoo/action-pan_rental.order_action");
        await page.click(".o_list_button_add, .o-kanban-button-new");
        await page.waitForSelector(".o_form_view");
        await pick(field("partner_id").locator("input"), `Customer ${RUN}`);
        await page.locator(".o_field_x2many_list_row_add a", {hasText: "Add a product"}).click();
        await pick(page.locator(".o_data_row .o_field_widget[name=product_template_id] input, .o_data_row .o_field_widget[name=product_id] input").first(), drill.name);
        await page.click(".o_form_button_save");
        await s.settle(500);
        await shot("order-1440", s);
        made = (await admin.call("sale.order", "search", [[["partner_id", "=", customer]]], {order: "id desc", limit: 1}))[0];
        const got = await read(made, "amount_total", "pan_is_rental", "pan_rental_status");
        return same([got.amount_total, got.pan_is_rental, got.pan_rental_status], [10, true, "draft"]);
    });
    await check("E02", "Confirm chooses a serial number", async () => {
        await press("Confirm");
        await page.locator(".o_field_widget[name=pan_rental_status]").waitFor();
        const got = await read(made, "pan_rental_status", "order_line");
        const [line] = await admin.call("sale.order.line", "read", [got.order_line, ["pan_lot_ids"]]);
        return same([got.pan_rental_status, line.pan_lot_ids.length], ["pickup", 1]);
    });
    await check("E03", "Pick Up takes two clicks, and the piece leaves the shelf", async () => {
        await press("Pick Up");
        await shot("pickup-1440", s);
        await s.dialog().locator("footer button", {hasText: "Pick Up"}).click();
        await page.waitForSelector(".modal", {state: "detached"});
        await s.settle(500);
        const [shelved] = await admin.call("product.product", "read", [[drill.variant], ["free_qty"]]);
        return same([(await read(made, "pan_rental_status")).pan_rental_status, shelved.free_qty], ["return", 1]);
    });
    await check("E04", "Return, and it is there again", async () => {
        await press("Return");
        await shot("return-1440", s);
        await s.dialog().locator("footer button", {hasText: "Return"}).click();
        await page.waitForSelector(".modal", {state: "detached"});
        await s.settle(500);
        const [shelved] = await admin.call("product.product", "read", [[drill.variant], ["free_qty"]]);
        return same([(await read(made, "pan_rental_status")).pan_rental_status, shelved.free_qty], ["returned", 2]);
    });
    await check("E05", "Too many: the order says how many are free, Confirm is refused", async () => {
        await order(chair, 80, utc(0, 10), utc(2, 10));
        const big = await order(chair, 150, utc(1, 10), utc(3, 10), false);
        await s.go(`odoo/action-pan_rental.order_action/${big}`);
        const said = await page.locator(".alert-warning", {hasText: "free in this period"}).innerText();
        await shot("order-not-free-1440", s);
        await press("Confirm");
        const refused = await s.dialog().innerText();
        await s.dialog().locator("button", {hasText: /Close|Ok/i}).first().click();
        s.errors.length = 0;
        return said.includes("120") && refused.includes("Not enough free") && (await read(big, "state")).state === "draft" || [said, refused];
    });
    await check("E06", "Late: the costs are there before saving, and on the order after", async () => {
        const now = Date.now();
        const late = await order(chair, 1, stamp(new Date(now - 49.5 * 3600000)), stamp(new Date(now - 26.5 * 3600000)));
        await s.go(`odoo/action-pan_rental.order_action/${late}`);
        await press("Pick Up");
        await s.dialog().locator("footer button", {hasText: "Pick Up"}).click();
        await page.waitForSelector(".modal", {state: "detached"});
        await s.settle(500);
        await press("Return");
        const said = await s.dialog().innerText();
        await shot("return-late-1440", s);
        await s.dialog().locator("footer button", {hasText: "Return"}).click();
        await page.waitForSelector(".modal", {state: "detached"});
        await s.settle(500);
        const total = (await read(late, "amount_untaxed")).amount_untaxed;
        return (said.includes("27.00") && total === 28) || [said, total];
    });
    await check("E07", "The other screens open", async () => {
        const now = Date.now();
        await order(chair, 40, stamp(new Date(now)), stamp(new Date(now + 48 * 3600000)));
        const away = await order(chair, 25, stamp(new Date(now)), stamp(new Date(now + 3600000)));
        await s.go(`odoo/action-pan_rental.order_action/${away}`);
        await press("Pick Up");
        await s.dialog().locator("footer button", {hasText: "Pick Up"}).click();
        await page.waitForSelector(".modal", {state: "detached"});
        const screens = {
            "orders": "pan_rental.order_action",
            "products": "pan_rental.product_action", "pickups": "pan_rental.pickup_action", "returns": "pan_rental.return_action",
            "away": "pan_rental.away_action", "report": "pan_rental.rental_report_action", "periods": "pan_rental.period_action",
            "handovers": "pan_rental.handover_action",
        };
        for (const [name, action] of Object.entries(screens)) {
            await s.go(`odoo/action-${action}`);
            await page.locator(".o_action_manager .o_view_controller").waitFor();
            await shot(`${name}-1440`, s);
        }
        await s.go(`odoo/action-pan_rental.product_action/${drill.id}`);
        await page.locator(".o_notebook .nav-link", {hasText: "Rental"}).click();
        await shot("product-1440", s);
        return clean(s);
    });

    // ----------------------------------------------------------------------------------------------- the schedule
    const row = (name) => page.locator(".o_pan_gantt_row", {has: page.locator(".o_pan_gantt_name", {hasText: name})});
    const drag = async (from, to) => {
        await page.mouse.move(...from);
        await page.mouse.down();
        await page.mouse.move((from[0] + to[0]) / 2, (from[1] + to[1]) / 2, {steps: 8});
        await page.mouse.move(...to, {steps: 8});
        await page.mouse.up();
        await s.settle(700);
    };
    const middle = async (locator) => {
        const box = await locator.boundingBox();
        return [box.x + box.width / 2, box.y + box.height / 2, box];
    };
    let planned = 0;
    await check("E08", "The schedule has a row per product, also when nothing is rented", async () => {
        const start = day(-27);
        start.setUTCHours(9, 0, 0, 0);
        planned = await order(bike, 1, stamp(start), stamp(new Date(start.getTime() + 24 * 3600000)));
        await s.go("odoo/action-pan_rental_schedule.schedule_action");
        await page.waitForSelector(".o_pan_gantt_grid");
        // Not before the first week is there: that would come over it.
        await s.settle(500);
        // On a Sunday that day is in the week that begins then.
        if (new Date().getUTCDay()) {
            await page.locator(".o_pan_gantt button .oi-arrow-right, .o_content button .oi-arrow-right, .oi-arrow-right").first().click();
        }
        await page.locator(".o_searchview_input").pressSequentially(RUN);
        await page.locator(".o_searchview_autocomplete .o-dropdown-item", {hasText: "Product"}).first().click();
        await s.settle(500);
        await shot("schedule-1440", s);
        const rows = await page.locator(".o_pan_gantt_name").allInnerTexts();
        return (rows.some((text) => text.includes(bike.name)) && !clean(s).length) || rows;
    });
    await check("E09", "The bar of an order opens in a small dialog", async () => {
        await row(bike.name).locator(".o_pan_gantt_bar").first().click();
        await s.settle(500);
        await page.locator(".o_popover button", {hasText: "Edit"}).click();
        await s.dialog().waitFor();
        await s.settle(500);
        await shot("schedule-dialog-1440", s);
        const said = await s.dialog().innerText();
        const link = await s.dialog().locator(".o_field_widget[name=order_id] a").count();
        await s.dialog().locator(".btn-close").click();
        await s.settle();
        return (said.includes("20.00") && link === 1 && clean(s)) || [said, link];
    });
    await check("E10", "Dragging a bar two days moves the period, in the database too", async () => {
        const bar = row(bike.name).locator(".o_pan_gantt_bar").first();
        const before = (await read(planned, "pan_rental_start")).pan_rental_start;
        const [x, y, box] = await middle(bar);
        await drag([x, y], [x + box.width * 2, y]);
        const after = (await read(planned, "pan_rental_start")).pan_rental_start;
        await shot("schedule-moved-1440", s);
        return (after > before && clean(s)) || [before, after];
    });

    await check("E24", "By serial number: a row per piece, also the one that is free", async () => {
        await s.go("odoo/action-pan_rental_schedule.schedule_action");
        await page.waitForSelector(".o_pan_gantt_grid");
        await page.locator(".o_searchview_facet", {hasText: "Product"}).locator(".o_facet_remove").click();
        await s.settle();
        await page.click(".o_searchview_dropdown_toggler");
        await page.locator(".o_group_by_menu .o_menu_item", {hasText: "Serial Number"}).first().click();
        await page.keyboard.press("Escape");
        await s.settle(700);
        await shot("schedule-pieces-1440", s);
        const rows = await page.locator(".o_pan_gantt_name").allInnerTexts();
        const has = (name) => rows.some((text) => text.includes(`${name}-${RUN}`));
        return (has("D1") && has("D2") && clean(s)) || rows;
    });

    // ------------------------------------------------------------------------------------------------ the website
    const type = async (screen, field, moment) => {
        const box = screen.page.locator(`#pan_rent_${field}`);
        await box.fill(shown(moment));
        await box.press("Enter");
    };
    const typed = (screen, field) => screen.page.inputValue(`#pan_rent_${field}`);
    const visitor = async (screen, start, stop, quantity = 1, what = bike) => {
        const url = await admin.get("product.template", what.id, "website_url");
        await screen.go(url.slice(1));
        await type(screen, "start", start);
        await type(screen, "stop", stop);
        await screen.page.fill("#pan_rent_quantity", String(quantity));
        await screen.settle(800);
    };
    const state = (screen) => screen.page.locator(".o_pan_rent_state").first().innerText();
    const rent = async (screen) => {
        await screen.page.click(".o_pan_rent_add");
        await screen.page.waitForURL("**/shop/cart");
        await screen.settle();
    };
    const narrow = (screen) => screen.page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
    const v = await open(null);
    await check("E11", "The page of a bike starts with a period that can be rented", async () => {
        await v.go(`shop?search=${encodeURIComponent(bike.name)}`);
        await shot("shop-1440", v);
        const url = await admin.get("product.template", bike.id, "website_url");
        await v.go(url.slice(1));
        await v.settle(500);
        await shot("web-product-1440", v);
        return same([await state(v), await v.page.locator(".o_pan_rent_add").isEnabled()], ["Available", true]);
    });
    await check("E12", "Three hours: the price, and in the cart with the period", async () => {
        await visitor(v, input(0, 10), input(0, 13));
        const total = await v.page.locator(".o_pan_rent_total").innerText();
        await rent(v);
        await shot("cart-1440", v);
        const text = await v.page.locator("#shop_cart").innerText();
        return (total.includes("15.00") && text.includes(bike.name) && text.includes("15.00") && clean(v)) || [total, text];
    });
    await check("E13", "Three bikes of two: says how many, and Rent is off", async () => {
        await visitor(v, input(0, 10), input(0, 13), 3);
        return same([await state(v), await v.page.locator(".o_pan_rent_add").isDisabled()], ["Only 1 available in this period.", true]);
    });
    await check("E14", "A closed day is refused with its name", async () => {
        await admin.call("res.company", "write", [[company], {pan_closed_sun: true}]);
        const w = await open(null);
        await visitor(w, input(5, 10), input(5, 13));
        const said = await state(w);
        await shot("web-closed-1440", w);
        await w.close();
        return said.includes("closed on Sunday") || said;
    });
    await check("E15", "Another start moves the return along", async () => {
        const w = await open(null);
        await visitor(w, input(0, 10), input(0, 13));
        await type(w, "start", input(1, 10));
        await w.settle(800);
        const got = await typed(w, "stop");
        await w.close();
        return same(got, shown(input(1, 13)));
    });
    await check("E16", "Another period in the cart: the price follows", async () => {
        await v.go("shop/cart");
        await type(v, "stop", input(1, 10));
        await v.page.waitForFunction(() => document.querySelector("#shop_cart")?.innerText.includes("20.00"));
        return clean(v);
    });
    await check("E17", "A period that ends before it starts is refused, and the cart stays", async () => {
        await type(v, "stop", input(-1, 10));
        await v.page.locator("a[name=website_sale_main_button]:visible").first().click();
        await v.settle(800);
        const said = `${await state(v)} ${v.page.url().endsWith("/shop/cart") ? "" : v.page.url()}`;
        await v.go("shop/cart");
        return said.includes("after the pick-up") && (await typed(v, "stop")) === shown(input(1, 10)) || said;
    });
    await check("E18", "A helmet beside it is bought", async () => {
        const url = await admin.get("product.template", helmet.id, "website_url");
        await v.go(url.slice(1));
        await v.page.click("#add_to_cart");
        await v.settle(800);
        await v.go("shop/cart");
        const text = await v.page.locator("#shop_cart").innerText();
        return (text.includes("20.00") && text.includes(helmet.name) && clean(v)) || text;
    });
    let paid = 0;
    await check("E19", "Pays by transfer: the bike is kept for them", async () => {
        await v.page.locator("a[name=website_sale_main_button]:visible").first().click();
        await v.page.waitForSelector("input[name=name]");
        await v.page.fill("input[name=name]", `Visitor ${RUN}`);
        await v.page.fill("input[name=email]", `visitor-${RUN}@example.com`);
        await v.page.fill("input[name=phone]", "+31 20 555 0100");
        await v.page.fill("input[name=street]", "Street 1");
        await v.page.fill("input[name=zip]", "1000 AA");
        await v.page.fill("input[name=city]", "Amsterdam");
        await v.page.selectOption("select[name=country_id]", {label: "Netherlands"});
        await v.page.locator("#save_address:visible, a[name=website_sale_main_button]:visible").first().click();
        await v.settle(1500);
        if (!v.page.url().includes("/shop/payment")) {
            await v.page.locator("a[name=website_sale_main_button]:visible").first().click();
            await v.page.waitForURL("**/shop/payment**");
        }
        await v.settle(800);
        await shot("web-payment-1440", v);
        await v.page.locator("button[name=o_payment_submit_button]:visible").first().click();
        await v.page.waitForURL("**/shop/confirmation**");
        await v.settle();
        await shot("web-confirmation-1440", v);
        const found = await admin.call("sale.order", "search_read", [[["partner_id.name", "=", `Visitor ${RUN}`]], ["pan_hold_until", "amount_total", "state"]]);
        paid = found[0]?.id;
        return (found.length === 1 && found[0].pan_hold_until > stamp(new Date()) && found[0].state === "sent") || found;
    });

    await check("E33", "A deposit: on the page, and beside the price in the cart", async () => {
        for (const [phone, size] of [[false, 1440], [true, 390]]) {
            const w = await open(null, {phone});
            await visitor(w, input(0, 10), input(1, 10), 2, cargo);
            await w.page.locator(".o_pan_rent").scrollIntoViewIfNeeded();
            await shot(`web-deposit-${size}`, w);
            const said = await w.page.locator(".o_pan_rent").innerText();
            await rent(w);
            const total = w.page.locator("#cart_total:visible, .o_total_card:visible").first();
            await total.scrollIntoViewIfNeeded();
            await shot(`cart-deposit-${size}`, w);
            const text = await total.innerText();
            const fine = said.includes("100.00") && text.includes("80.00") && text.includes("200.00") && text.includes("280.00");
            const wide = await narrow(w);
            const errors = clean(w);
            await w.close();
            if (!fine || !wide || errors !== true) {
                return [size, said, text, wide, errors];
            }
        }
        return true;
    });

    // The calendar of Odoo opens under the two dates; the days of other months are in it too, but grey.
    const dayCell = async (screen, date) => {
        const title = new Intl.DateTimeFormat("en-US", {month: "long", year: "numeric", timeZone: "UTC"}).format(date);
        const picker = screen.page.locator(".o_datetime_picker");
        for (let i = 0; i < 4 && !(await picker.innerText()).includes(title); i++) {
            await picker.locator(".o_next").click();
        }
        return picker.locator(".o_date_item_cell:not(.o_out_of_range)").filter({hasText: new RegExp(`^\\s*${date.getUTCDate()}\\s*$`)}).first();
    };
    const canoe = await product("Canoe", {day: 35}, {is_published: true});
    await stock(canoe.variant, 1);
    await order(canoe, 1, utc(1, 10), utc(5, 10));
    const room = await product("Room", {night: 100}, {is_published: true, type: "service", is_storable: false});
    await admin.call("product.product", "write", [[room.variant], {pan_rental_pieces: 5}]);
    const hammer = await product("Hammer drill", {day: 25}, {is_published: true, sale_ok: true, list_price: 270});
    await stock(hammer.variant, 1);
    await order(hammer, 1, utc(11, 10), utc(12, 10));
    const chairs = await product("Folding chair", {day: 2});
    await stock(chairs.variant, 50);
    const quotation = await admin.create("sale.order", {
        partner_id: customer, pan_is_rental: true, pan_rental_start: utc(8, 10), pan_rental_stop: utc(9, 10), order_line: [
            [0, 0, {name: "Options", display_type: "line_section", is_optional: true, sequence: 1}],
            [0, 0, {product_id: chairs.variant, product_uom_qty: 0, sequence: 2}],
        ],
    }).then(async (id) => {
        await admin.call("sale.order", "action_quotation_sent", [[id]]);
        const action = await admin.call("sale.order", "action_preview_sale_order", [[id]]);
        const [line] = await admin.call("sale.order.line", "search", [[["order_id", "=", id], ["product_id", "!=", false]]]);
        return {url: action.url.slice(1), line};
    });
    for (const [size, phone] of [[1440, false], [390, true]]) {
        const s = await open(null, {phone});
        const field = phone ? "#pan_rent_start_menu" : "#pan_rent_start_side";
        const choose = async (first, last) => {
            if (phone) {
                await s.page.locator('button[data-bs-target="#o_wsale_offcanvas"]:visible').first().click();
                await s.settle(500);
            }
            await s.page.click(field);
            await (await dayCell(s, day(first))).click();
            await Promise.all([s.page.waitForURL("**rental_from=**"), (await dayCell(s, day(last))).click()]);
            await s.settle();
        };
        const cards = async () => (await s.page.locator(".oe_product_cart").allInnerTexts()).join(" | ");
        await check(phone ? "E62" : "E60", `${size}: the shop on chosen days shows what is free then, and the page starts with them`, async () => {
            await s.go(`shop?search=${RUN}`);
            await choose(8, 10);
            const later = await cards();
            await shot(`shop-days-${size}`, s);
            await s.go(`shop?search=${RUN}&rental_from=${input(2, 10).slice(0, 10)}&rental_to=${input(3, 10).slice(0, 10)}`);
            const taken = await cards();
            await s.page.locator(`.oe_product_cart:has-text("${bike.name}") .o_wsale_products_item_title a`).first().click();
            await s.page.waitForSelector(".o_pan_rent");
            await s.settle(600);
            const got = [
                later.includes(canoe.name), later.includes("70.00 / 2 days"), later.includes(helmet.name),
                taken.includes(canoe.name), taken.includes(bike.name),
                await typed(s, "start"), await typed(s, "stop"), await narrow(s), clean(s),
            ];
            return same(got, [true, true, false, false, true, shown(input(2, 10)), shown(input(3, 10)), true, true]) === true || [got, later];
        });
        await check(phone ? "E63" : "E61", `${size}: the calendar strikes through the days that are not free, and takes the others`, async () => {
            await s.go((await admin.get("product.template", canoe.id, "website_url")).slice(1));
            await s.settle(600);
            await s.page.click("#pan_rent_start");
            const gone = await dayCell(s, day(2));
            const closed = [(await gone.getAttribute("disabled")) !== null, (await gone.getAttribute("class")).includes("o_pan_taken")];
            await shot(`calendar-${size}`, s);
            await (await dayCell(s, day(6))).click();
            await (await dayCell(s, day(8))).click();
            await s.page.locator(".o_datetime_picker").getByText("Apply").click();
            await s.settle(800);
            const got = [
                ...closed, (await typed(s, "start")).slice(0, 10), (await typed(s, "stop")).slice(0, 10),
                await state(s), await s.page.locator(".o_pan_rent_total").innerText(), await narrow(s), clean(s),
            ];
            return same(got, [true, true, shown(input(6, 10)).slice(0, 10), shown(input(8, 10)).slice(0, 10), "Available", got[5], true, true]) === true && got[5].includes("70.00") || got;
        });
        await check(phone ? "E66" : "E65", `${size}: a room by the night costs its nights, on the card, on the page, with other days and in the cart`, async () => {
            const total = async () => (await s.page.locator(".o_pan_rent_total").innerText()).replace(/[^\d.]/g, "");
            const pick = async (first, last) => {
                await s.page.click("#pan_rent_start");
                await (await dayCell(s, day(first))).click();
                await (await dayCell(s, day(last))).click();
                await s.page.locator(".o_datetime_picker").getByText("Apply").click();
                await s.settle(800);
                return [await typed(s, "start"), await typed(s, "stop"), await total()];
            };
            await s.go(`shop?search=${RUN}`);
            await choose(8, 10);
            const card = (await cards()).includes("200.00 / 2 nights");
            await shot(`shop-nights-${size}`, s);
            await s.page.locator(`.oe_product_cart:has-text("${room.name}") .o_wsale_products_item_title a`).first().click();
            await s.page.waitForSelector(".o_pan_rent");
            await s.settle(800);
            const page = [await typed(s, "start"), await typed(s, "stop"), await total()];
            const longer = await pick(8, 11);
            const oneDay = await pick(9, 9);
            await shot(`page-nights-${size}`, s);
            const fits = [await narrow(s), clean(s)];
            await rent(s);
            const cart = (await s.page.locator("#shop_cart").innerText()).includes("100.00");
            const got = [card, page, longer, oneDay, cart, ...fits];
            const night = (first, last, price) => [shown(input(first, 16)), shown(input(last, 10)), price];
            return same(got, [true, night(8, 10, "200.00"), night(8, 11, "300.00"), night(9, 10, "100.00"), true, true, true]) === true || got;
        });
        await check(phone ? "E68" : "E67", `${size}: rented and sold: Rent stands out, and the cart says what is rented and what is bought`, async () => {
            await s.go("shop/cart");
            await s.page.locator(".js_delete_product:visible").first().click();
            await s.page.waitForFunction(() => !document.querySelector(".o_cart_product"));
            await s.go(`${(await admin.get("product.template", hammer.id, "website_url")).slice(1)}?rental_from=${input(8, 10).slice(0, 10)}&rental_to=${input(9, 10).slice(0, 10)}`);
            await s.settle(800);
            const color = (name) => s.page.locator(name).evaluate((el) => getComputedStyle(el).backgroundColor);
            const buttons = [(await s.page.innerText("#add_to_cart")).trim(), (await color("#add_to_cart")) !== (await color(".o_pan_rent_add"))];
            await shot(`page-rent-buy-${size}`, s);
            // Nobody rents 0 or -3.
            const less = [];
            for (const quantity of ["0", "-3", "", "1"]) {
                await s.page.fill("#pan_rent_quantity", quantity);
                await s.settle(700);
                less.push(await s.page.locator(".o_pan_rent_add").isEnabled());
            }
            await s.page.click("#add_to_cart");
            await s.settle(800);
            await s.go(`${(await admin.get("product.template", hammer.id, "website_url")).slice(1)}?rental_from=${input(8, 10).slice(0, 10)}&rental_to=${input(9, 10).slice(0, 10)}`);
            await s.settle(800);
            await rent(s);
            const lines = (await s.page.locator(".o_cart_product").allInnerTexts()).map((text) => [/\bBuy\b/.test(text), /\bRent\b/.test(text)]);
            await shot(`cart-rent-buy-${size}`, s);
            return same([buttons, less, lines, await narrow(s), clean(s)], [["Buy", true], [false, false, false, true], [[true, false], [false, true]], true, true]);
        });
        await check(phone ? "E70" : "E69", `${size}: other days in the cart that are not free: said, and the fields go back to the days of the cart`, async () => {
            await type(s, "stop", input(13, 10));
            await s.page.locator("a[name=website_sale_main_button]:visible").first().click();
            await s.settle(1000);
            await shot(`cart-refused-${size}`, s);
            return same([
                (await state(s)).includes(`${shown(input(13, 10))}: ${hammer.name}: 1 asked, 0 free`), await typed(s, "start"), await typed(s, "stop"),
                await s.page.locator(".o_pan_rent_state").evaluate((el) => el.getBoundingClientRect().top > 0 && el.getBoundingClientRect().bottom < window.innerHeight),
                s.page.url().endsWith("/shop/cart"), clean(s),
            ], [true, shown(input(8, 10)), shown(input(9, 10)), true, true, true]);
        });
        await check(phone ? "E72" : "E71", `${size}: a quotation online: 60 of 50 chairs is refused with how many there are`, async () => {
            await s.go(quotation.url);
            const field = s.page.locator(`.js_quantity[data-line-id="${quotation.line}"]`);
            await field.fill("60");
            await field.press("Tab");
            await s.settle(1000);
            await shot(`quotation-${size}`, s);
            return same([await s.page.locator(".o_pan_quantity_problem:visible").allInnerTexts(), await field.inputValue(), await narrow(s), clean(s)],
                [["Only 50 available in this period."], "0", true, true]);
        });
        await s.close();
    }

    // On a phone: the bikes are two, one is kept, so one is left.
    const p = await open(null, {phone: true});
    await check("E20", "On a phone: from the page to the cart, nothing falls off the screen", async () => {
        await visitor(p, input(0, 11), input(0, 12));
        await p.page.locator(".o_pan_rent").scrollIntoViewIfNeeded();
        await shot("web-product-390", p);
        const first = await narrow(p);
        await rent(p);
        await shot("cart-390", p);
        return same([first, await narrow(p)], [true, true]);
    });
    await check("E25", "On a phone: another date and straight to checkout, that is the period they pay for", async () => {
        await type(p, "stop", input(0, 13));
        await p.page.locator("a[name=website_sale_main_button]:visible").first().click();
        await p.page.waitForURL((url) => !url.pathname.endsWith("/shop/cart"));
        await p.settle();
        await shot("web-address-390", p);
        const period = p.page.locator(".o_pan_order_period");
        const [seen, said] = [await period.isVisible(), await period.innerText()];
        await p.go("shop/cart");
        return same([seen, said.includes("1:00"), await typed(p, "stop")], [true, true, shown(input(0, 13))]) || said;
    });
    await check("E21", "The last one is gone before they pay: the cart says so, checkout does not go on", async () => {
        await order(bike, 1, utc(0, 9), utc(0, 18));
        await p.go("shop/checkout");
        await shot("cart-gone-390", p);
        const said = await p.page.locator(".o_pan_cart_problem").innerText();
        return (p.page.url().endsWith("/shop/cart") && said.includes("free in this period")) || [p.page.url(), said];
    });
    const n = await open(seller, {phone: true});
    await check("E22", "The counter on a phone", async () => {
        await n.go("odoo/action-pan_rental.order_action");
        await shot("orders-390", n);
        await n.go(`odoo/action-pan_rental.order_action/${paid || made}`);
        await shot("order-390", n);
        await n.go("odoo/action-pan_rental_schedule.schedule_action");
        await shot("schedule-390", n);
        return clean(n);
    });
    const tap = async (screen, name) => {
        const button = screen.page.locator(".o_statusbar_buttons button:visible", {hasText: new RegExp(`^\\s*${name}\\s*$`)});
        if (!(await button.count())) {
            await screen.page.locator(".o_statusbar_buttons .dropdown-toggle:visible, .o_statusbar_buttons button.o-dropdown:visible").first().click();
        }
        await screen.page.locator("button:visible", {hasText: new RegExp(`^\\s*${name}\\s*$`)}).first().click();
        await screen.dialog().waitFor();
        await screen.settle(500);
    };
    await check("E26", "On a phone: 200 chairs out, 190 back and 10 that do not come back", async () => {
        const now = Date.now();
        const party = await product("Party chair", {day: 1}, {list_price: 25});
        await stock(party.variant, 200);
        const id = await order(party, 200, stamp(new Date(now)), stamp(new Date(now + 24 * 3600000)));
        await n.go(`odoo/action-pan_rental.order_action/${id}`);
        const visible = async (name) => {
            const box = await n.dialog().locator(`.o_data_row [name=${name}]`).first().boundingBox();
            return Boolean(box) && box.x >= 0 && box.x + box.width <= 391;
        };
        await tap(n, "Pick Up");
        await shot("pickup-390", n);
        const seen = [await visible("quantity")];
        await n.dialog().locator("footer button:visible", {hasText: "Pick Up"}).click();
        await n.page.waitForSelector(".modal", {state: "detached"});
        await n.settle(500);
        await tap(n, "Return");
        seen.push(await visible("quantity"), await visible("lost"));
        await n.dialog().locator(".o_data_row [name=lost]").first().click();
        await n.dialog().locator(".o_data_row [name=lost] input").fill("10");
        await n.page.keyboard.press("Tab");
        await n.settle(500);
        await shot("return-390", n);
        await n.dialog().locator("footer button:visible", {hasText: "Return"}).click();
        await n.page.waitForSelector(".modal", {state: "detached"});
        await n.settle(500);
        const got = await read(id, "pan_rental_status", "amount_untaxed");
        const [shelved] = await admin.call("product.product", "read", [[party.variant], ["free_qty"]]);
        return same([...seen, got.pan_rental_status, got.amount_untaxed, shelved.free_qty], [true, true, true, "returned", 450, 190]);
    });
    // Three saws: S2 is promised for next week, S3 goes out in E28, so for two weeks there is only S1.
    const now = Date.now();
    const hours = (count) => stamp(new Date(now + count * 3600000));
    const offered = async (screen) => {
        await screen.dialog().locator(".o_data_row [name=lot_id]").first().click();
        const box = screen.dialog().locator(".o_data_row [name=lot_id] input").first();
        await box.click();
        await screen.page.locator(".o-autocomplete--dropdown-item").first().waitFor();
        await screen.settle();
        return (await screen.page.locator(".o-autocomplete--dropdown-item").allInnerTexts()).map((text) => text.trim()).filter((text) => text.includes(RUN));
    };
    const give = async (id, lot) => {
        const [line] = await admin.call("sale.order.line", "search", [[["order_id", "=", id], ["pan_is_rental", "=", true]]]);
        await admin.call("sale.order.line", "write", [[line], {pan_lot_ids: [[6, 0, [lot]]]}]);
    };
    let refund = 0;
    await check("E28", "Pick Up offers the serial numbers that are free, one tap for another", async () => {
        const other = await order(saw, 1, hours(24 * 7), hours(24 * 8));
        await give(other, saws.S2);
        const id = await order(saw, 1, hours(0), hours(24));
        await give(id, saws.S1);
        refund = id;
        await s.go(`odoo/action-pan_rental.order_action/${id}`);
        await shot("deposit-order-1440", s);
        await press("Pick Up");
        const there = await offered(s);
        await shot("pickup-serial-1440", s);
        await page.locator(".o-autocomplete--dropdown-item", {hasText: `S3-${RUN}`}).click();
        await s.settle();
        await s.dialog().locator("footer button", {hasText: "Pick Up"}).click();
        await page.waitForSelector(".modal", {state: "detached"});
        await s.settle(500);
        const [line] = await admin.call("sale.order.line", "search_read", [[["order_id", "=", id], ["pan_is_rental", "=", true]], ["pan_lot_ids"]]);
        return same([there, line.pan_lot_ids], [[`S2-${RUN}`, `S3-${RUN}`], [saws.S3]]);
    });
    await check("E29", "On a phone: not the one that is out, nor the one promised before the return; the camera is there", async () => {
        const id = await order(saw, 1, hours(0), hours(24 * 14));
        await n.go(`odoo/action-pan_rental.order_action/${id}`);
        await tap(n, "Pick Up");
        const chosen = await n.dialog().locator(".o_data_row [name=lot_id]").first().innerText();
        await n.dialog().locator(".o_data_row [name=lot_id]").first().click();
        await n.settle();
        const camera = await n.dialog().locator(".o_data_row [name=lot_id] .o_barcode").count();
        await shot("pickup-serial-390", n);
        await n.dialog().locator("footer button:visible", {hasText: "Discard"}).click();
        await n.page.waitForSelector(".modal", {state: "detached"});
        const line = await admin.call("sale.order.line", "search", [[["order_id", "=", id], ["pan_is_rental", "=", true]]]);
        const found = await admin.call("stock.lot", "name_search", [""], {domain: [["pan_pickup_line_id", "=", line[0]]], context: {pan_pickup_line_id: line[0]}});
        return same([chosen.trim(), camera, found.map((row) => row[1])], [`S1-${RUN}`, 1, [`S1-${RUN}`]]);
    });
    await check("E30", "The deposit is paid, and Refund Deposit is not there before the return", async () => {
        const invoice = [await admin.call("sale.advance.payment.inv", "create", [[{advance_payment_method: "delivered", sale_order_ids: [[6, 0, [refund]]]}]])].flat();
        await admin.call("sale.advance.payment.inv", "create_invoices", [invoice]);
        const [move] = await admin.get("sale.order", refund, "invoice_ids");
        await admin.call("account.move", "action_post", [[move]]);
        const context = {active_model: "account.move", active_ids: [move]};
        const payment = [await admin.call("account.payment.register", "create", [[{}]], {context})].flat();
        await admin.call("account.payment.register", "action_create_payments", [payment], {context});
        await s.go(`odoo/action-pan_rental.order_action/${refund}`);
        const got = await read(refund, "pan_deposit_held", "amount_total");
        const button = await page.locator(".o_statusbar_buttons button", {hasText: "Refund Deposit"}).count();
        return same([got.pan_deposit_held, got.amount_total, button], [50, 60, 0]);
    });
    await check("E34", "Price and amount are in sight at 1440 wide, with every column that is on by itself", async () => {
        const seen = await page.evaluate(() => {
            const table = document.querySelector(".o_field_widget[name=order_line] .o_list_table");
            const room = table.closest(".o_list_renderer").getBoundingClientRect();
            const end = (name) => Math.round(table.querySelector(`th[data-name=${name}]`).getBoundingClientRect().right - room.right);
            return [end("price_unit") < 0, end("price_subtotal") < 0, table.scrollWidth - Math.round(room.width)];
        });
        return same(seen, [true, true, 0]);
    });
    await check("E31", "Back with damage: Refund Deposit less 20, in a credit note", async () => {
        await press("Return");
        await s.dialog().locator("footer button", {hasText: "Return"}).click();
        await page.waitForSelector(".modal", {state: "detached"});
        await s.settle(500);
        // On a phone the same dialog, not saved.
        await n.go(`odoo/action-pan_rental.order_action/${refund}`);
        await shot("deposit-order-390", n);
        await tap(n, "Refund Deposit");
        await shot("deposit-refund-390", n);
        const fits = await narrow(n);
        await press("Refund Deposit");
        await s.dialog().locator("[name=keep] input").fill("20");
        await page.keyboard.press("Tab");
        await s.settle(500);
        await s.dialog().locator("[name=reason] input").fill("Bent blade");
        const said = await s.dialog().locator("[name=refund]").innerText();
        await shot("deposit-refund-1440", s);
        await s.dialog().locator("footer button", {hasText: "Refund Deposit"}).click();
        await page.waitForSelector(".modal", {state: "detached"});
        await s.settle(700);
        await shot("deposit-credit-1440", s);
        const moves = await admin.call("account.move", "search_read", [[["id", "in", await admin.get("sale.order", refund, "invoice_ids")], ["move_type", "=", "out_refund"]], ["amount_total", "state"]]);
        await admin.call("account.move", "action_post", [moves.map((move) => move.id)]);
        const got = await read(refund, "pan_deposit_held", "pan_deposit_refunded", "pan_has_refund");
        return same(
            [fits, said.includes("30.00"), moves.map((move) => [move.amount_total, move.state]), got.pan_deposit_held, got.pan_deposit_refunded, got.pan_has_refund, clean(s)],
            [true, true, [[30, "draft"]], 0, 50, false, true]
        );
    });
    await check("E35", "The till refuses a rental, and says where to pay", async () => {
        const id = await order(chair, 2, utc(1, 10), utc(3, 10), false);
        const name = await admin.get("sale.order", id, "name");
        const till = await admin.create("pos.config", {name: `Till ${RUN}`});
        const t = await open(seller);
        await t.go(`pos/ui/${till}`);
        await t.page.getByText("Open Register").first().click();
        await t.dialog().locator("button", {hasText: "Open Register"}).click();
        await t.page.locator(".more-btn").click();
        await t.page.locator("button:visible", {hasText: "Quotation/Order"}).click();
        await t.dialog().locator("tr.o_data_row", {hasText: name}).click();
        const message = t.page.locator(".modal-dialog", {hasText: "Invalid Operation"});
        const said = await message.locator(".modal-body").innerText();
        await shot("till-1440", t);
        await message.locator("button", {hasText: "Ok"}).click();
        const lines = await t.page.locator(".order-container .orderline").count();
        const taken = await admin.count("pos.order.line", [["sale_order_origin_id", "=", id]]);
        await t.close();
        return same([said.trim(), lines, taken], [`${name} is a rental. Take the payment from the sales order.`, 0, 0]);
    });
    const a = await open("admin");
    await check("E32", "The deposit on the product", async () => {
        await a.go(`odoo/action-pan_rental.product_action/${saw.id}`);
        await a.page.locator(".o_notebook .nav-link", {hasText: "Rental"}).click();
        await shot("deposit-product-1440", a);
        return clean(a);
    });
    await check("E27", "An administrator confirms what is not free, after a dialog that says so", async () => {
        const id = await order(chair, 170, utc(1, 10), utc(3, 10), false);
        await a.go(`odoo/action-pan_rental.order_action/${id}`);
        await a.page.locator(".o_statusbar_buttons button", {hasText: /^\s*Confirm\s*$/}).first().click();
        await a.dialog().locator("button", {hasText: "Confirm Anyway"}).waitFor();
        const said = await a.dialog().innerText();
        await shot("confirm-anyway-1440", a);
        await a.dialog().locator("button", {hasText: "Confirm Anyway"}).click();
        await a.page.waitForSelector(".modal", {state: "detached"});
        await a.settle(500);
        const got = await read(id, "state", "pan_is_short");
        const log = await a.page.locator(".o-mail-Chatter").innerText();
        return (got.state === "sale" && got.pan_is_short && said.includes("120") && log.includes("Confirmed although") && clean(a)) || [got, said];
    });
    await check("E23", "Settings", async () => {
        await a.go("odoo/action-pan_rental.settings_action");
        await a.page.locator(".app_settings_block:visible h2", {hasText: "Rental"}).first().waitFor();
        await shot("settings-1440", a);
        return clean(a);
    });
    await admin.call("res.company", "write", [[company], {pan_closed_sun: false}]);
    await quit();
    done();
})().catch((error) => {
    console.error(error);
    process.exit(1);
});
