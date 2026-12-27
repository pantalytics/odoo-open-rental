// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import { serializeDateTime } from "@web/core/l10n/dates";
import { patch } from "@web/core/utils/patch";
import { ComboConfiguratorDialog } from "@sale/js/combo_configurator_dialog/combo_configurator_dialog";
import { ProductConfiguratorDialog } from "@sale/js/product_configurator_dialog/product_configurator_dialog";
import { SaleOrderLineProductField } from "@sale/js/sale_product_field";

// The dialog for variants and optional products shows what they cost for the period of the order.
function getPeriod(order) {
    if (!order.pan_is_rental || !order.pan_rental_start || !order.pan_rental_stop) {
        return {};
    }
    return {
        pan_rental_start: serializeDateTime(order.pan_rental_start),
        pan_rental_stop: serializeDateTime(order.pan_rental_stop),
    };
}

patch(SaleOrderLineProductField.prototype, {
    _getAdditionalRpcParams() {
        return { ...super._getAdditionalRpcParams(), ...getPeriod(this.props.record.model.root.data) };
    },
    _getAdditionalDialogProps() {
        const period = getPeriod(this.props.record.model.root.data);
        const props = super._getAdditionalDialogProps();
        return period.pan_rental_start ? { ...props, panRentalPeriod: period } : props;
    },
});

for (const Dialog of [ProductConfiguratorDialog, ComboConfiguratorDialog]) {
    patch(Dialog, { props: { ...Dialog.props, panRentalPeriod: { type: Object, optional: true } } });
    patch(Dialog.prototype, {
        _getAdditionalRpcParams() {
            return { ...super._getAdditionalRpcParams(), ...this.props.panRentalPeriod };
        },
        _getAdditionalDialogProps() {
            const props = super._getAdditionalDialogProps();
            const period = this.props.panRentalPeriod;
            return period ? { ...props, panRentalPeriod: period } : props;
        },
    });
}
