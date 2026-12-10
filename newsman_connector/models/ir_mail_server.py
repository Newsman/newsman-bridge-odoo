"""An outgoing mail server of the kind "NewsMAN API".

Odoo sends its mail through the outgoing mail servers set by the administrator. A server
whose "Authenticate with" is "NewsMAN API" hands the message to the NewsMAN transactional API
instead of opening an SMTP connection. The other servers work as before: nothing here runs
for them.
"""

import logging

from newsman import NewsmanError, TransactionalMailer
from odoo import api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

#: The value of "Authenticate with" that makes a server send through NewsMAN.
NEWSMAN = "newsman"
#: The arguments Odoo gives when it asks for a connection, in their order.
_CONNECT_ARGUMENTS = ("host", "port", "user", "password", "encryption", "smtp_from")


class NewsmanSession:
    """Stands where Odoo expects an open SMTP connection, and sends through NewsMAN.

    Odoo asks a mail server for a connection, calls ``send_message()`` on it for each
    message, then ``quit()``. This object answers the same calls.
    """

    def __init__(self, server, smtp_from):
        self._connector = server.env["newsman.connector"].sudo()
        # What Odoo reads from a connection when it prepares a message.
        self.from_filter = server.from_filter
        self.smtp_from = smtp_from
        self.mail_server_name = server.display_name

    def send_message(self, message, from_addr=None, to_addrs=None, **_options):
        """Sends one message to the given addresses through the NewsMAN transactional API.

        :param message: The message Odoo built, an ``email.message.EmailMessage``
        :param from_addr: The envelope sender; not used, NewsMAN sets its own
        :param to_addrs: Who gets the message; when left out, the addresses in its headers
        :raises NewsmanError: When NewsMAN refuses the call or cannot be reached
        :raises ValueError: When NewsMAN accepts the message for none of the recipients
        """
        connector = self._connector
        mailer = TransactionalMailer(
            connector._client(),
            list_id=connector._list_id(),
            account_id=connector._setting("smtp_account_id") or None,
        )
        results = mailer.send_message(message, recipients=to_addrs or None)
        refused = [result for result in results if result.get("status") != "queued"]
        if refused:
            reasons = "; ".join(
                f"{result.get('email')}: {result.get('reason') or result.get('status')}"
                for result in refused
            )
            if len(refused) == len(results):
                raise ValueError(f"NewsMAN did not accept the message ({reasons}).")
            _logger.warning("NewsMAN did not accept a message for some recipients: %s", reasons)

        return {}

    def quit(self):
        """Nothing to close: every message is one call of its own."""

    def close(self):
        """The same as ``quit()``."""


class IrMailServer(models.Model):
    _inherit = "ir.mail_server"

    smtp_authentication = fields.Selection(
        selection_add=[(NEWSMAN, "NewsMAN API")], ondelete={NEWSMAN: "cascade"}
    )

    @api.depends("smtp_authentication")
    def _compute_smtp_authentication_info(self):
        newsman = self.filtered(lambda server: server.smtp_authentication == NEWSMAN)
        for server in newsman:
            server.smtp_authentication_info = self.env._(
                "Send through the NewsMAN transactional API, with the API key and the list "
                "of Settings > NewsMAN. No SMTP connection is made."
            )

        return super(IrMailServer, self - newsman)._compute_smtp_authentication_info()

    def connect(self, *args, **kwargs):
        """Where Odoo 18 asks for a connection."""
        return self._newsman_session(args, kwargs) or super().connect(*args, **kwargs)

    def _connect__(self, *args, **kwargs):
        """Where Odoo 19 and 20 ask for a connection."""
        return self._newsman_session(args, kwargs) or super()._connect__(*args, **kwargs)

    def _newsman_session(self, args, kwargs):
        """The stand-in connection when the server Odoo would use is a NewsMAN one, else None.

        The server is found the way Odoo finds it: the one asked for by id, or the best
        match for the sender when no host is given.
        """
        asked = {**dict(zip(_CONNECT_ARGUMENTS, args, strict=False)), **kwargs}
        smtp_from = asked.get("smtp_from")
        if asked.get("mail_server_id"):
            server = self.sudo().browse(asked["mail_server_id"])
        elif not asked.get("host"):
            server, smtp_from = self.sudo()._find_mail_server(smtp_from)
        else:
            return None
        if not server or server.smtp_authentication != NEWSMAN:
            return None
        if not server.active and not asked.get("allow_archived"):
            raise UserError(
                self.env._(
                    'The server "%s" cannot be used because it is archived.', server.display_name
                )
            )

        return NewsmanSession(server, smtp_from)

    def test_smtp_connection(self, *args, **kwargs):
        """For a NewsMAN server: checks the API key and the list. No message is sent."""
        newsman = self.filtered(lambda server: server.smtp_authentication == NEWSMAN)
        if newsman:
            connector = self.env["newsman.connector"]
            list_id = connector._list_id()
            try:
                lists = connector._client().list.all()
            except NewsmanError as error:
                raise UserError(
                    self.env._("Connection Test Failed! Here is what we got instead:\n %s", error)
                ) from error
            if list_id not in {str(row.get("list_id")) for row in lists}:
                raise UserError(
                    self.env._("The NewsMAN account has no list with the id %s.", list_id)
                )
        if self - newsman:
            return super(IrMailServer, self - newsman).test_smtp_connection(*args, **kwargs)

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "message": self.env._("Connection Test Successful!"),
                "type": "success",
                "sticky": False,
            },
        }
