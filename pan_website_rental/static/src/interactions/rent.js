// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import { localization } from "@web/core/l10n/localization";
import { rpc } from "@web/core/network/rpc";
import { registry } from "@web/core/registry";
import { redirect } from "@web/core/utils/urls";
import { Interaction } from "@web/public/interaction";

const { DateTime, Settings } = luxon;

const ids = (elements) => [...elements].map((el) => parseInt(el.value)).filter(Boolean);

/** What the server says about an action it refused, or null when it was something else. */
const getRefusal = (error) =>
    error.exceptionName?.startsWith("odoo.exceptions.") ? error.data?.message || error.message : null;

/** Without a zone: the clock of the shop, wherever the visitor is. */
const read = (text) => (text ? DateTime.fromISO(text) : false);
const readTime = (moment) => write(moment).slice(11);
const write = (moment) => (moment?.isValid ? moment.toISO({ includeOffset: false }).slice(0, 16) : "");

/** When there was no time yet, and when one day ends, as the server reads days. */
const OPEN = { hour: 10, minute: 0, second: 0, millisecond: 0 };
const CLOSE = { ...OPEN, hour: 17 };

/** A start and a stop with the date picker of Odoo, and the words of the server below them. */
class Period extends Interaction {
    static type = "datetime";

    setup() {
        // Odoo takes the names of months and days from the browser, the rest of the page from the website. The digits
        // stay those of the prices.
        Settings.defaultLocale = `${document.documentElement.lang || "en"}-u-nu-latn`;
        this.fieldsEl = this.el.querySelector(".o_pan_period");
        this.startEl = this.fieldsEl.querySelector(".o_pan_start");
        this.stopEl = this.fieldsEl.querySelector(".o_pan_stop");
        this.stateEl = this.el.querySelector(".o_pan_rent_state");
        const calendar = JSON.parse(this.fieldsEl.dataset.calendar);
        this.closed = new Set(calendar.closed);
        this.shortest = calendar.shortest;
        /** The days that are not free, in order. */
        this.taken = [];
        this.known = [read(this.fieldsEl.dataset.start), read(this.fieldsEl.dataset.stop)];
        this.length = this.getLength(this.known) || { days: 1 };
        const { type } = this.constructor;
        this.picker = this.services.datetime_picker.create({
            target: this.fieldsEl,
            getInputs: () => [this.startEl, this.stopEl],
            // Nobody rents by the second.
            format:
                type === "date"
                    ? localization.dateFormat
                    : localization.dateTimeFormat.replace(/[^a-zA-Z]s+/, ""),
            onChange: this.protectSyncAfterAsync(this.onPicked),
            onApply: this.protectSyncAfterAsync(this.onApplied),
            pickerProps: {
                type,
                range: true,
                showWeekNumbers: false,
                value: this.known,
                minDate: read(calendar.now).startOf("day"),
                maxDate: read(calendar.far),
                ...this.getDayProps(),
            },
        });
        this.picker.enable();
        /** Somebody chose hours, instead of only days. */
        this.hasOwnHours = false;
        this.isOneDay = false;
        /** The return is the next one to be picked, not the start. */
        this.wasStop = false;
        this.registerCleanup(() => {
            this.picker.close();
            this.picker.disable();
        });
    }

    start() {
        this.addListener(this.startEl, "focus", () => (this.wasStop = false));
        this.addListener(this.stopEl, "focus", () => (this.wasStop = true));
    }

    // ------------------------------------------------------------------------------------ which days can be picked

    getDayProps() {
        return {
            isDateValid: (day) => this.canPick(day),
            dayCellClass: (day) => (this.taken.includes(day.toISODate()) ? "o_pan_taken" : ""),
        };
    }

    /** A hint. The server looks at the whole period, and has the last word. */
    canPick(day) {
        const date = day.toISODate();
        if (this.closed.has(day.weekday) || this.taken.includes(date)) {
            return false;
        }
        const [start] = this.value;
        if (this.picker?.state.focusedDateIndex !== 1 || !start) {
            return true;
        }
        const [count, unit] = this.shortest;
        const first = start.startOf("day");
        const next = this.taken.find((taken) => taken > first.toISODate());
        return (
            day.endOf("day") >= (start.plus({ [unit]: count }) || first) &&
            day >= first &&
            (!next || date < next)
        );
    }

    async loadDays(params) {
        const taken = await this.waitFor(rpc("/shop/rent/days", params));
        this.taken = taken;
        // Another function, so that an open calendar shows it.
        Object.assign(this.picker.state, this.getDayProps());
    }

    // --------------------------------------------------------------------------------------------------- the period

    get value() {
        return this.picker?.state.value || this.known;
    }

    get pickup() {
        return write(this.value[0]);
    }

    get dropoff() {
        return write(this.value[1]);
    }

    /** By the clock on the wall, or null when it is none. */
    getLength([start, stop]) {
        return start && stop && stop > start ? stop.diff(start, ["days", "minutes"]).toObject() : null;
    }

    /** While the calendar is open. What was picked last: the start, the return, or only a time. */
    getPicked() {
        const isStop = this.picker.state.focusedDateIndex === 1;
        const picked = isStop === this.wasStop ? null : this.wasStop ? "stop" : "start";
        this.wasStop = isStop;
        return picked;
    }

    onPicked([start, stop]) {
        let picked = this.getPicked();
        const [, before] = this.shown || this.known;
        if (!picked && this.wasStop && stop < start && before && !stop.hasSame(before, "day")) {
            // Twice the same day, with a return earlier on the day: Odoo then waits for another return.
            picked = "stop";
            this.wasStop = false;
            this.picker.state.focusedDateIndex = 0;
        }
        if (picked === "start" && start) {
            // As long as before, until somebody picks another return.
            const first = this.known[0] ? start : start.set(OPEN);
            this.picker.state.value = [first, first.plus(this.length)];
        } else if (picked === "stop" && start && stop && !(stop > start)) {
            // Twice the same day: that day, or for what goes by the night until the next one.
            const [first, last] = this.known;
            const isNight = first && last && !last.hasSame(first, "day") && readTime(last) < readTime(first);
            const close = start.set(isNight ? { hour: last.hour, minute: last.minute } : CLOSE);
            const later = isNight ? close.plus({ days: 1 }) : start.plus({ hours: 1 });
            this.isOneDay = true;
            this.picker.state.value = [start, close > start ? close : later];
        }
        this.shown = this.value;
    }

    /** The calendar is closed, or a date was typed. */
    onApplied() {
        const [start, stop] = this.value;
        if (write(start) === write(this.known[0]) && write(stop) === write(this.known[1])) {
            return;
        }
        this.settle();
        this.onPeriod();
    }

    /** Another start moves the return along, so that nobody has to pick two dates to see a price. */
    settle() {
        const [start, stop] = this.value;
        const moved = write(start) !== write(this.known[0]);
        const value = start && moved && !(stop > start) ? [start, start.plus(this.length)] : [start, stop];
        const isTime = value.some((moment, i) => readTime(moment) !== readTime(this.known[i]));
        this.hasOwnHours ||= isTime && !this.isOneDay;
        this.isOneDay = false;
        this.keep(value);
    }

    /** The period from now on. */
    keep(value) {
        this.known = this.shown = value;
        this.length = this.getLength(value) || this.length;
        if (value.some((moment, i) => write(moment) !== write(this.value[i]))) {
            this.picker.state.value = value;
            // The picker is still writing the old ones in the fields.
            Promise.resolve().then(() => this.picker.enable());
        }
    }

    /** Several days and no hours of their own: the server knows which hours go with those days. */
    get isByDays() {
        const [start, stop] = this.value;
        return Boolean(!this.hasOwnHours && start && stop && !stop.hasSame(start, "day"));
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
        "#pan_rent_quantity": { "t-on-input": this.debounced(this.onProduct, 300) },
        ".o_pan_rent input": { "t-on-keydown": this.onKeydown },
        'input.product_id[name="product_id"]': { "t-on-change": this.onProduct },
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
        super.start();
        this.onProduct();
    }

    /** Another variant or number is free on other days. */
    onProduct() {
        const asked = `${this.productId} ${this.quantity}`;
        // The page starts with the period of the server.
        const isFirst = !this.askedDays;
        if (asked !== this.askedDays) {
            this.askedDays = asked;
            this.loadDays({ product_id: this.productId, quantity: this.quantity });
        }
        this.onPeriod(!isFirst);
    }

    get productId() {
        return parseInt(this.el.querySelector('input.product_id[name="product_id"]').value) || 0;
    }

    /** As it is on the screen, 0 when it is no whole number. The server refuses less than 1. */
    get quantity() {
        const quantity = Number(this.quantityEl.value);
        return Number.isInteger(quantity) ? quantity : 0;
    }

    onKeydown(ev) {
        if (ev.key === "Enter") {
            ev.preventDefault();
            ev.target.dispatchEvent(new Event("change", { bubbles: true }));
        }
    }

    async onPeriod(canMove = true) {
        // Only the answer to the last question counts.
        const asked = ++this.asked;
        this.buttonEl.disabled = true;
        const offer = await this.waitFor(
            rpc("/shop/rent/offer", {
                product_id: this.productId,
                start: this.pickup,
                stop: this.dropoff,
                quantity: this.quantity,
                by_days: canMove && this.isByDays,
            })
        );
        if (asked !== this.asked) {
            return;
        }
        if (offer.start) {
            this.keep([read(offer.start), read(offer.stop)]);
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
                        pan_rental_start: this.pickup,
                        pan_rental_stop: this.dropoff,
                    },
                    { isBuyNow: true }
                )
            );
        } catch (error) {
            const refusal = getRefusal(error);
            if (!refusal) {
                throw error;
            }
            await this.onPeriod(false);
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
        _root: { "t-on-focusout": this.onLeave },
        _document: { "t-on-click": this.onCheckout },
    };

    setup() {
        super.setup();
        this.saved = this.period;
        this.savedValue = this.value;
        this.loadDays({});
        this.saving = null;
        this.saveLater = this.debounced(() => this.save(), REST);
    }

    get period() {
        return `${this.pickup} ${this.dropoff}`;
    }

    onPeriod() {
        this.say("");
        this.saveLater();
    }

    onLeave(ev) {
        if (!this.picker.isOpen() && !this.el.contains(ev.relatedTarget)) {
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
        this.picker.close();
        this.settle();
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
                start: this.pickup,
                stop: this.dropoff,
            });
            if (asked !== this.period) {
                continue;
            }
            if (problem) {
                this.next = null;
                // The fields say what the cart has, and the words which days were refused.
                const refused = `${this.startEl.value} - ${this.stopEl.value}`;
                this.keep(this.savedValue);
                this.say(`${refused}: ${problem}`, true);
                // On a phone Checkout is far below it.
                this.el.scrollIntoView({ block: "center" });
                return false;
            }
            this.saved = asked;
            this.savedValue = this.value;
            if (!this.next) {
                // Other prices, and perhaps other lines.
                window.location.reload();
            }
        }
        return true;
    }
}

/** Which days somebody wants to rent, beside the other filters of the shop. */
export class RentFilter extends Period {
    static selector = ".o_pan_rent_filter";
    static type = "date";

    onPicked([start, stop]) {
        if (this.getPicked() === "stop" && start && stop) {
            this.picker.close();
        }
    }

    /** Twice the same day is one day. */
    settle() {
        const [start, stop] = this.value;
        this.known = [start, start && stop && stop < start ? start : stop];
    }

    /** With one of the two there is nothing to look for yet. */
    onPeriod() {
        const [first, last] = this.known.map((day) => write(day).slice(0, 10));
        if (!first || !last) {
            return;
        }
        document.querySelector(".o_wsale_products_grid_table_wrapper")?.classList.add("opacity-50");
        const url = new URL(this.el.dataset.url, window.location.origin);
        url.searchParams.set("rental_from", first);
        url.searchParams.set("rental_to", last);
        redirect(`${url.pathname}${url.search}`);
    }
}

registry.category("public.interactions").add("pan_website_rental.filter", RentFilter);
registry.category("public.interactions").add("pan_website_rental.rent", Rent);
registry.category("public.interactions").add("pan_website_rental.period", RentPeriod);
