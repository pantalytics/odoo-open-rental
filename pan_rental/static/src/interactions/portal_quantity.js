// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import { SaleUpdateLineButton } from "@sale_management/interactions/sale_update_line_button";
import { patch } from "@web/core/utils/patch";

/** A quantity of a quotation that is not free: the words of the server, and the number there was. */
patch(SaleUpdateLineButton.prototype, {
    async callUpdateLineRoute(orderId, params) {
        const answer = await super.callUpdateLineRoute(orderId, params);
        this.refusal = answer?.pan_problem && { lineId: params.line_id, problem: answer.pan_problem };
        return answer;
    },

    refreshOrderUI() {
        if (!this.refusal) {
            return super.refreshOrderUI();
        }
        this.el.querySelectorAll(".o_pan_quantity_problem").forEach((el) => el.remove());
        const { lineId, problem } = this.refusal;
        const inputEl = this.el.querySelector(`.js_quantity[data-line-id="${lineId}"]`);
        inputEl.value = inputEl.defaultValue;
        const problemEl = document.createElement("div");
        problemEl.className = "o_pan_quantity_problem small text-danger";
        problemEl.setAttribute("role", "alert");
        problemEl.textContent = problem;
        inputEl.closest("td").append(problemEl);
    },
});
