"""The website part of the NewsMAN section of the Settings page."""

from odoo import fields, models

from odoo.addons.newsman_connector.models.newsman_connector import PREFIX


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    newsman_tracking_enabled = fields.Boolean(
        string="Add the NewsMAN tracking script to the website",
        config_parameter=PREFIX + "tracking_enabled",
    )
