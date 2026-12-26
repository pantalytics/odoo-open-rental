// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import { rpc } from "@web/core/network/rpc";
import { registry } from "@web/core/registry";
import { Interaction } from "@web/public/interaction";

const ids = (elements) => [...elements].map((el) => parseInt(el.value)).filter(Boolean);

/** What the server says about an action it refused, or null when it was something else. */
const getRefusal = (error) =>
    error.exceptionName?.startsWith("odoo.exceptions.") ? error.data?.message || error.message : null;

/** A start and a stop, and the words of the server below them. */
class Period extends Interaction {
    setup() {
        this.startEl = this.el.querySelector("#pan_rent_start");
        this.stopEl = this.el.querySelector("#pan_rent_stop");
        this.stateEl = this.el.querySelector(".o_pan_rent_state");
        this.length = this.getLength() || 24 * 3600 * 1000;
    }

    getLength() {
        return new Date(this.stopEl.value) - new Date(this.startEl.value);
    }

    /** Another start moves the return along, so that nobody has to pick two dates to see a price. */
    onStart() {
        const start = new Date(this.startEl.value);
        if (this.startEl.value && !(this.getLength() > 0)) {
            const stop = new Date(start.getTime() + this.length - start.getTimezoneOffset() * 60000);
            this.stopEl.value = stop.toISOString().slice(0, 16);
        }
        this.onStop();
    }

    onStop() {
        if (this.getLength() > 0) {
            this.length = this.getLength();
        }
        this.onPeriod();
    }

    say(text, isProblem) {
        this.stateEl.textContent = text || "";
        this.stateEl.classList.toggle("text-danger", Boolean(isProblem));
        this.stateEl.classList.toggle("text-success", !isProblem);
    }
}

export class Rent extends Period {
    static selector = ".js_main_product:has(.o_pan_rent)";
    dynamicContent = {
        "#pan_rent_start": { "t-on-change": this.onStart },
        "#pan_rent_stop": { "t-on-change": this.onStop },
        "#pan_rent_quantity": { "t-on-input": this.debounced(this.onPeriod, 300) },
        ".o_pan_rent input": { "t-on-keydown": this.onKeydown },
        'input.product_id[name="product_id"]': { "t-on-change": this.onPeriod },
        ".o_pan_rent_add": { "t-on-click.prevent": this.locked(this.onRent, true) },
    };

    setup() {
        super.setup();
        this.buttonEl = this.el.querySelector(".o_pan_rent_add");
        this.totalEl = this.el.querySelector(".o_pan_rent_total");
        this.quantityEl = this.el.querySelector("#pan_rent_quantity");
        this.asked = 0;
    }

    start() {
        this.onPeriod();
    }

    get productId() {
        return parseInt(this.el.querySelector('input.product_id[name="product_id"]').value) || 0;
    }

    get quantity() {
        return Math.max(parseInt(this.quantityEl.value) || 1, 1);
    }

    onKeydown(ev) {
        if (ev.key === "Enter") {
            ev.preventDefault();
            ev.target.dispatchEvent(new Event("change", { bubbles: true }));
        }
    }

    async onPeriod() {
        // Only the answer to the last question counts.
        const asked = ++this.asked;
        this.buttonEl.disabled = true;
        const offer = await this.waitFor(
            rpc("/shop/rent/offer", {
                product_id: this.productId,
                start: this.startEl.value,
                stop: this.stopEl.value,
                quantity: this.quantity,
            })
        );
        if (asked !== this.asked) {
            return;
        }
        this.totalEl.textContent = offer.total;
        this.say(offer.problem || this.el.querySelector(".o_pan_rent").dataset.free, offer.problem);
        this.buttonEl.disabled = Boolean(offer.problem);
    }

    async onRent() {
        const form = this.el.querySelector("form") || this.el;
        const chosen = (extra) =>
            ids(
                form.querySelectorAll(
                    `input.js_variant_change${extra}:checked, select.js_variant_change${extra}`
                )
            );
        try {
            await this.waitFor(
                this.services.cart.add(
                    {
                        productTemplateId: parseInt(form.querySelector("input.product_template_id").value),
                        productId: this.productId || undefined,
                        quantity: this.quantity,
                        ptavs: chosen(":not(.no_variant)"),
                        noVariantAttributeValues: chosen(".no_variant"),
                        productCustomAttributeValues: [...form.querySelectorAll(".variant_custom_value")].map(
                            (el) => ({
                                custom_product_template_attribute_value_id: parseInt(
                                    el.dataset.customProductTemplateAttributeValueId
                                ),
                                custom_value: el.value,
                            })
                        ),
                        pan_rental_start: this.startEl.value,
                        pan_rental_stop: this.stopEl.value,
                    },
                    { isBuyNow: true }
                )
            );
        } catch (error) {
            const refusal = getRefusal(error);
            if (!refusal) {
                throw error;
            }
            await this.onPeriod();
            this.say(refusal, true);
            this.buttonEl.disabled = true;
        }
    }
}

/** How long the period of the cart rests before it is saved: a date is typed in parts. */
const REST = 1500;

export class RentPeriod extends Period {
    static selector = ".o_pan_rent_period";
    dynamicContent = {
        "#pan_rent_start": { "t-on-change": this.onStart },
        "#pan_rent_stop": { "t-on-change": this.onStop },
        _root: { "t-on-focusout": this.onLeave },
        _document: { "t-on-click": this.onCheckout },
    };

    setup() {
        super.setup();
        this.saved = this.period;
        this.saving = null;
        this.saveLater = this.debounced(() => this.save(), REST);
    }

    get period() {
        return `${this.startEl.value} ${this.stopEl.value}`;
    }

    onPeriod() {
        this.say("");
        this.saveLater();
    }

    onLeave(ev) {
        if (!this.el.contains(ev.relatedTarget)) {
            this.save();
        }
    }

    /** Nobody pays for a period that is not the one on the screen. */
    async onCheckout(ev) {
        const link = ev.target.closest?.('a[href^="/shop/checkout"], a[name="website_sale_main_button"]');
        if (!link || (this.period === this.saved && !this.saving)) {
            return;
        }
        ev.preventDefault();
        if (await this.waitFor(this.save(link.href))) {
            window.location = link.href;
        }
    }

    /** One at a time; whether the cart has the period on the screen. */
    async save(next) {
        this.next = next || this.next;
        this.saving = this.saving || this.send().finally(() => (this.saving = null));
        return this.saving;
    }

    async send() {
        while (this.period !== this.saved) {
            const asked = this.period;
            const { problem } = await rpc("/shop/rent/period", {
                start: this.startEl.value,
                stop: this.stopEl.value,
            });
            if (asked !== this.period) {
                continue;
            }
            if (problem) {
                this.next = null;
                this.say(problem, true);
                return false;
            }
            this.saved = asked;
            if (!this.next) {
                // Other prices, and perhaps other lines.
                window.location.reload();
            }
        }
        return true;
    }
}

registry.category("public.interactions").add("pan_website_rental.rent", Rent);
registry.category("public.interactions").add("pan_website_rental.period", RentPeriod);
