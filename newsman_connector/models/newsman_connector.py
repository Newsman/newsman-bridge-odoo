"""The settings of the connector and the one place where the NewsMAN client is made.

    connector = self.env["newsman.connector"]
    lists = connector._client().list.all()

Every method here starts with an underscore on purpose: Odoo does not let such a method be
called from outside the server, so the API key cannot be read through them.
"""

import logging
from datetime import timedelta

from newsman import Newsman, NewsmanError
from odoo import api, fields, models, release
from odoo.exceptions import UserError
from odoo.tools import email_normalize

_logger = logging.getLogger(__name__)

#: Every setting is a system parameter whose key starts with this.
PREFIX = "newsman_connector."
#: How far before the last run a scheduled run looks for changed records.
OVERLAP = timedelta(minutes=5)


class NewsmanConnector(models.AbstractModel):
    _name = "newsman.connector"
    _description = "NewsMAN connector"

    @api.model
    def _setting(self, name, default=""):
        """The value of one setting, as text.

        :param name: The name without the prefix, for example "list_id"
        :param default: What to return when the setting is empty
        """
        params = self.env["ir.config_parameter"].sudo()
        # Odoo 20 reads a system parameter with get_str(); before it, with get_param().
        read = params.get_str if hasattr(params, "get_str") else params.get_param

        return read(PREFIX + name) or default

    @api.model
    def _set_setting(self, name, value):
        """Stores one setting; an empty value clears it."""
        params = self.env["ir.config_parameter"].sudo()
        if hasattr(params, "set_str"):
            params.set_str(PREFIX + name, value or None)
        else:
            params.set_param(PREFIX + name, value or False)

    @api.model
    def _is_on(self, name):
        """True when the switch with this name is on."""
        return str(self._setting(name)).strip().lower() in ("true", "1")

    @api.model
    def _changed_since(self, name):
        """From what time on a scheduled run looks for changed records; None before the first run.

        It is a few minutes before the last run: a record saved by a long operation that began
        before that run and ended after it carries the earlier time. Sending a record twice
        does no harm.

        :param name: The setting that holds the time of the last run, for example
            "contacts_synced_at"
        """
        last_run = self._setting(name)
        if not last_run:
            return None

        return fields.Datetime.to_string(fields.Datetime.to_datetime(last_run) - OVERLAP)

    @api.model
    def _list_id(self):
        """The id of the NewsMAN list chosen in the settings.

        :raises UserError: When no list was chosen yet
        """
        list_id = self._setting("list_id")
        if not list_id:
            raise UserError(self.env._("Choose the NewsMAN list in Settings > NewsMAN first."))

        return list_id

    @api.model
    def _client(self, token=None):
        """The NewsMAN client. Everything that talks to NewsMAN gets its client here.

        :param token: A key to use instead of the saved one (the settings form uses it to
            check a key before it is saved)
        :raises UserError: When there is no API key, or it does not look like one
        """
        token = token or self._setting("api_token")
        if not token:
            raise UserError(self.env._("Set the NewsMAN API key in Settings > NewsMAN first."))
        try:
            return Newsman(
                token,
                user_agent_suffix=f"Odoo/{release.major_version}",
                transport=self._transport(),
            )
        except NewsmanError as error:
            raise UserError(str(error)) from error

    @api.model
    def _transport(self):
        """What makes the HTTP calls. Nothing is returned here, so the SDK uses its own.

        The tests replace this method to answer the calls themselves.
        """

    @api.model
    def _handle_webhook_events(self, events):
        """Adds to the email blacklist the addresses NewsMAN says to stop sending to.

        These are the unsubscribes, the spam complaints and the hard bounces.

        :param events: The events of one webhook call, as the SDK reads them
        :returns: How many addresses were added
        """
        blacklist = self.env["mail.blacklist"].sudo()
        added = 0
        for event in events:
            if not event.should_stop_sending:
                continue
            email = email_normalize(event.email)
            if not email:
                continue
            blacklist._add(email, message=self.env._("Reported by NewsMAN: %s", event.type))
            added += 1
        if added:
            _logger.info("NewsMAN webhook: %s address(es) added to the email blacklist.", added)

        return added
