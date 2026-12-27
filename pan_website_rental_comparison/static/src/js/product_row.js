// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import { patch } from "@web/core/utils/patch";
import { ProductRow } from "@website_sale_comparison/js/product_row/product_row";

ProductRow.props = { ...ProductRow.props, pan_rental_period: { type: String, optional: true } };

patch(ProductRow.prototype, {
    /** What is only rented costs that much per period. */
    get formattedPrice() {
        const period = this.props.pan_rental_period;
        return period ? `${super.formattedPrice} / ${period}` : super.formattedPrice;
    },
});
