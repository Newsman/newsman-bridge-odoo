"""The orders part of the NewsMAN section of the Settings page."""

from newsman import NewsmanError
from odoo import fields, models
from odoo.exceptions import UserError

from odoo.addons.newsman_connector.models.newsman_connector import PREFIX


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    newsman_sync_orders = fields.Boolean(
        string="Send orders to NewsMAN",
        config_parameter=PREFIX + "sync_orders",
    )
    newsman_orders_result = fields.Char(
        string="Last time orders were sent",
        compute="_compute_newsman_results",
    )

    def _compute_newsman_results(self):
        super()._compute_newsman_results()
        connector = self.env["newsman.connector"]
        for settings in self:
            settings.newsman_orders_result = connector._setting("orders_result") or False

    def action_newsman_sync_orders(self):
        """Sends every confirmed order to NewsMAN remarketing now."""
        try:
            result = self.env["sale.order"]._newsman_sync(full=True)
        except NewsmanError as error:
            raise UserError(str(error)) from error

        return self._newsman_notice(
            self.env._(
                "%(sent)s order(s) sent to NewsMAN, %(failed)s not sent.",
                sent=result["sent"],
                failed=len(result["failed"]),
            )
        )
