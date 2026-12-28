# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo import api, fields, models
from odoo.tools import format_datetime

from ..tools import count_nights


class SaleOrder(models.Model):
    """The period of a rental in words, and what is wrong with it."""

    _inherit = "sale.order"

    pan_rental_duration = fields.Char(
        string="Duration", compute="_compute_pan_rental_duration"
    )

    @api.depends(
        "pan_rental_start",
        "pan_rental_stop",
        "company_id",
        "order_line.pan_rental_price_id",
    )
    def _compute_pan_rental_duration(self):
        for order in self:
            start, stop = order.pan_rental_start, order.pan_rental_stop
            if not start or not stop or stop <= start:
                order.pan_rental_duration = False
                continue
            nights = 0
            if any(
                period._pan_is_by_night()
                for period in order.order_line.sudo().pan_rental_price_id.period_id
            ):
                tz = order.company_id._pan_get_rental_tz()
                nights = count_nights(start, stop, tz)
            order.pan_rental_duration = (
                order._pan_format_nights(nights)
                if nights
                else order._pan_format_hours((stop - start).total_seconds() / 3600)
            )

    def _pan_format_nights(self, nights):
        return self.env._("1 night") if nights == 1 else self.env._("%s nights", nights)

    def _pan_format_hours(self, hours):
        """ "2 days, 3 hours"."""
        minutes = round(hours * 60)
        days, minutes = divmod(minutes, 24 * 60)
        hours, minutes = divmod(minutes, 60)
        parts = []
        if days:
            parts.append(
                self.env._("1 day") if days == 1 else self.env._("%s days", days)
            )
        if hours:
            parts.append(
                self.env._("1 hour") if hours == 1 else self.env._("%s hours", hours)
            )
        if minutes:
            parts.append(self.env._("%s minutes", minutes))
        return ", ".join(parts)

    def _pan_format_period(self):
        """The period in the customer's language, by the clock of the company."""
        self.ensure_one()
        lang, tz = self._get_lang(), self.company_id._pan_get_rental_tz()
        return tuple(
            format_datetime(self.env, moment, tz=tz, dt_format="short", lang_code=lang)
            for moment in (self.pan_rental_start, self.pan_rental_stop)
        )

    def _pan_get_period_problem(self):
        """What is wrong with the period of a quotation, or an empty text."""
        self.ensure_one()
        start, stop = self.pan_rental_start, self.pan_rental_stop
        if self.state == "sale":
            return ""
        if not start:
            return self.env._("Fill in the pick-up.")
        if not stop:
            return self.env._("Fill in the return.")
        if stop <= start:
            return self.env._("The return is before the pick-up.")
        # Somebody at the counter takes some time to fill in an order that starts now.
        margin = max(self.company_id._pan_get_late_margin(), timedelta(hours=1))
        if start < fields.Datetime.now() - margin:
            return self.env._("The pick-up is in the past.")
        return ""
