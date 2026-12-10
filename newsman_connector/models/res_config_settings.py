"""The NewsMAN section of the Settings page."""

import json
import secrets

from newsman import NewsmanError, TrackingScript
from odoo import api, fields, models
from odoo.exceptions import UserError

from .newsman_connector import PREFIX


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    newsman_api_token = fields.Char(
        string="NewsMAN API key",
        config_parameter=PREFIX + "api_token",
        groups="base.group_system",
        help='The key from NewsMAN, Account > API, in the form "<user id>-<api key>".',
    )
    newsman_list_id = fields.Selection(
        selection="_newsman_list_choices",
        string="NewsMAN list",
        config_parameter=PREFIX + "list_id",
        help="The list the contacts and the orders are sent to.",
    )
    newsman_remarketing_id = fields.Char(
        string="NewsMAN remarketing ID",
        config_parameter=PREFIX + "remarketing_id",
        help="From NewsMAN, Settings > Remarketing: four parts joined by dashes.",
    )
    newsman_smtp_account_id = fields.Char(
        string="NewsMAN SMTP account ID",
        config_parameter=PREFIX + "smtp_account_id",
        help="Only when the list has several SMTP accounts: the ID shown with the SMTP "
        "settings in NewsMAN. It is used by an outgoing mail server of the kind NewsMAN API.",
    )
    newsman_sync_contacts = fields.Boolean(
        string="Send contacts to NewsMAN",
        config_parameter=PREFIX + "sync_contacts",
    )
    newsman_contacts_result = fields.Char(
        string="Last time contacts were sent",
        compute="_compute_newsman_results",
    )
    newsman_webhook_enabled = fields.Boolean(
        string="Receive events from NewsMAN",
        config_parameter=PREFIX + "webhook_enabled",
    )
    newsman_webhook_secret = fields.Char(
        string="NewsMAN webhook secret",
        config_parameter=PREFIX + "webhook_secret",
        groups="base.group_system",
    )
    newsman_webhook_url = fields.Char(
        string="NewsMAN webhook address",
        compute="_compute_newsman_webhook_url",
    )

    @api.model
    def _newsman_list_choices(self):
        """The lists of the account, as they were when "Load the lists" was last pressed."""
        connector = self.env["newsman.connector"]
        try:
            choices = [(str(id), str(name)) for id, name in json.loads(connector._setting("lists"))]
        except (TypeError, ValueError):
            choices = []
        # The chosen list stays in the choices even when it is not among the loaded ones.
        chosen = connector._setting("list_id")
        if chosen and chosen not in dict(choices):
            choices.append((chosen, chosen))

        return choices

    @api.depends("newsman_webhook_secret")
    def _compute_newsman_webhook_url(self):
        for settings in self:
            secret = settings.newsman_webhook_secret
            settings.newsman_webhook_url = (
                f"{settings.get_base_url()}/newsman/webhook/{secret}" if secret else False
            )

    def _compute_newsman_results(self):
        connector = self.env["newsman.connector"]
        for settings in self:
            settings.newsman_contacts_result = connector._setting("contacts_result") or False

    def action_newsman_load_lists(self):
        """Saves the API key and asks NewsMAN for the lists of the account."""
        self.ensure_one()
        connector = self.env["newsman.connector"]
        token = (self.newsman_api_token or "").strip()
        try:
            lists = connector._client(token).list.all()
        except NewsmanError as error:
            raise UserError(str(error)) from error
        choices = [
            (str(row["list_id"]), row.get("list_name") or str(row["list_id"]))
            for row in lists
            if row.get("list_type") != "sms"
        ]
        connector._set_setting("api_token", token)
        connector._set_setting("lists", json.dumps(choices))

        return {"type": "ir.actions.client", "tag": "reload"}

    def action_newsman_load_remarketing_id(self):
        """Asks NewsMAN for the remarketing id of the chosen list and saves both."""
        self.ensure_one()
        connector = self.env["newsman.connector"]
        if not self.newsman_list_id:
            raise UserError(self.env._("Choose the NewsMAN list first."))
        try:
            settings = connector._client().remarketing.get_settings(list_id=self.newsman_list_id)
            remarketing_id = TrackingScript.from_settings(settings).remarketing_id
        except NewsmanError as error:
            raise UserError(str(error)) from error
        connector._set_setting("list_id", self.newsman_list_id)
        connector._set_setting("remarketing_id", remarketing_id)

        return {"type": "ir.actions.client", "tag": "reload"}

    def action_newsman_new_webhook_secret(self):
        """Makes a new random secret for the webhook address. The old address stops working."""
        self.env["newsman.connector"]._set_setting("webhook_secret", secrets.token_urlsafe(32))

        return {"type": "ir.actions.client", "tag": "reload"}

    def action_newsman_sync_contacts(self):
        """Sends every contact to the NewsMAN list now."""
        try:
            count = self.env["res.partner"]._newsman_sync(full=True)
        except NewsmanError as error:
            raise UserError(str(error)) from error

        return self._newsman_notice(self.env._("%s contact(s) sent to NewsMAN.", count))

    def _newsman_notice(self, message):
        """A green message in the corner of the screen."""
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"type": "success", "message": message, "sticky": False},
        }
