from contextlib import contextmanager
from email.message import EmailMessage
from unittest.mock import MagicMock, patch

from odoo import modules
from odoo.addons.base.models.ir_mail_server import MailDeliveryException
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import NewsmanCase

QUEUED = [{"email": "ana@newsman.dev", "status": "queued", "send_id": "0d0e8a14"}]


@tagged("post_install", "-at_install")
class TestMailServer(NewsmanCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        servers = cls.env["ir.mail_server"]
        servers.search([]).action_archive()
        cls.newsman = servers.create(
            {"name": "NewsMAN", "smtp_authentication": "newsman", "sequence": 1}
        )

    @contextmanager
    def sending(self):
        """Lets Odoo send for real, which it never does during tests, and watches SMTP.

        The messages of a NewsMAN server go to ``self.api``; an SMTP connection, if one is
        asked for, is ``self.smtp``.
        """
        servers = type(self.env["ir.mail_server"])
        if hasattr(servers, "_disable_send"):
            allowed = patch.object(servers, "_disable_send", lambda _server: False)
        else:  # Odoo 18
            allowed = patch.object(modules.module, "current_test", False)
        with allowed, patch("smtplib.SMTP", MagicMock()) as self.smtp:
            yield

    def message(self, **headers):
        message = EmailMessage()
        message["From"] = "Shop <shop@newsman.dev>"
        message["To"] = "Ana Pop <ana@newsman.dev>"
        message["Subject"] = "Your order"
        message["Message-Id"] = "<1.2.3@newsman.dev>"
        for name, value in headers.items():
            message[name] = value
        message.set_content("Thank you.")

        return message

    def test_a_newsman_server_sends_through_the_transactional_api(self):
        self.api.reply(QUEUED)

        with self.sending():
            message_id = self.env["ir.mail_server"].send_email(
                self.message(), mail_server_id=self.newsman.id
            )

        request = self.api.last_request
        self.assertEqual(request.operation, "transactional.messageSendRaw")
        self.assertEqual(request.params["list_id"], "1000")
        self.assertEqual(request.params["recipients"], ["ana@newsman.dev"])
        self.assertIn("Subject: Your order", request.params["mime_message"])
        self.assertIn("Thank you.", request.params["mime_message"])
        self.assertNotIn("account_id", request.params)
        self.assertEqual(message_id, "<1.2.3@newsman.dev>")
        self.smtp.assert_not_called()

    def test_it_is_the_server_odoo_picks_when_it_is_the_best_one(self):
        self.api.reply(QUEUED)

        with self.sending():
            self.env["ir.mail_server"].send_email(self.message())

        self.assertEqual(self.api.last_request.operation, "transactional.messageSendRaw")
        self.smtp.assert_not_called()

    def test_the_smtp_account_of_the_settings_is_used(self):
        self.connector._set_setting("smtp_account_id", "acc-77")
        self.api.reply(QUEUED)

        with self.sending():
            self.env["ir.mail_server"].send_email(self.message(), mail_server_id=self.newsman.id)

        self.assertEqual(self.api.last_request.params["account_id"], "acc-77")

    def test_hidden_recipients_get_the_message_and_are_not_shown(self):
        self.api.reply(
            [*QUEUED, {"email": "boss@newsman.dev", "status": "queued", "send_id": "0d0e8a15"}]
        )

        with self.sending():
            self.env["ir.mail_server"].send_email(
                self.message(Bcc="boss@newsman.dev"), mail_server_id=self.newsman.id
            )

        request = self.api.last_request
        self.assertEqual(request.params["recipients"], ["ana@newsman.dev", "boss@newsman.dev"])
        self.assertNotIn("boss@newsman.dev", request.params["mime_message"])

    def test_a_message_newsman_does_not_accept_is_a_failed_delivery(self):
        self.api.reply(
            [{"email": "ana@newsman.dev", "status": "rejected", "reason": "notallowed_from_domain"}]
        )

        with self.sending(), self.assertRaises(MailDeliveryException) as raised:
            self.env["ir.mail_server"].send_email(self.message(), mail_server_id=self.newsman.id)

        self.assertIn("notallowed_from_domain", str(raised.exception))

    def test_a_call_newsman_refuses_is_a_failed_delivery(self):
        self.api.reply_error(17003, "Could not find the SMTP account")

        with self.sending(), self.assertRaises(MailDeliveryException) as raised:
            self.env["ir.mail_server"].send_email(self.message(), mail_server_id=self.newsman.id)

        self.assertIn("Could not find the SMTP account", str(raised.exception))

    def test_an_smtp_server_keeps_sending_over_smtp(self):
        smtp_server = self.env["ir.mail_server"].create(
            {"name": "Own SMTP", "smtp_host": "smtp.newsman.dev", "smtp_port": 25, "sequence": 5}
        )

        with self.sending():
            self.env["ir.mail_server"].send_email(self.message(), mail_server_id=smtp_server.id)

        self.assertEqual(self.api.requests, [])
        self.assertEqual(self.smtp.call_args.args[:2], ("smtp.newsman.dev", 25))
        self.smtp.return_value.send_message.assert_called_once()

    def test_without_a_newsman_server_nothing_goes_to_newsman(self):
        self.newsman.action_archive()
        self.env["ir.mail_server"].create(
            {"name": "Own SMTP", "smtp_host": "smtp.newsman.dev", "smtp_port": 25}
        )

        with self.sending():
            self.env["ir.mail_server"].send_email(self.message())

        self.assertEqual(self.api.requests, [])
        self.smtp.return_value.send_message.assert_called_once()

    def test_an_archived_newsman_server_cannot_be_used(self):
        self.newsman.action_archive()

        with self.sending(), self.assertRaises(UserError):
            self.env["ir.mail_server"].send_email(self.message(), mail_server_id=self.newsman.id)

        self.assertEqual(self.api.requests, [])

    def test_the_mail_queue_of_odoo_sends_through_the_newsman_server(self):
        mail = self.env["mail.mail"].create(
            {
                "subject": "Your invoice",
                "body_html": "<p>Attached.</p>",
                "email_from": "Shop <shop@newsman.dev>",
                "email_to": "ana@newsman.dev",
                "mail_server_id": self.newsman.id,
                "auto_delete": False,
            }
        )
        self.api.reply(QUEUED)

        with self.sending():
            mail.send()

        self.assertEqual(mail.state, "sent")
        request = self.api.last_request
        self.assertEqual(request.operation, "transactional.messageSendRaw")
        self.assertEqual(request.params["recipients"], ["ana@newsman.dev"])
        self.assertIn("Subject: Your invoice", request.params["mime_message"])
        self.smtp.assert_not_called()

    def test_nothing_is_sent_while_odoo_runs_its_tests(self):
        self.env["ir.mail_server"].send_email(self.message(), mail_server_id=self.newsman.id)

        self.assertEqual(self.api.requests, [])

    def test_the_connection_test_checks_the_key_and_the_list_without_sending(self):
        self.api.reply([{"list_id": 1000, "list_name": "Main", "list_type": "newsletter"}])

        with self.sending():
            action = self.newsman.test_smtp_connection()

        self.assertEqual([request.operation for request in self.api.requests], ["list.all"])
        self.assertEqual(action["params"]["type"], "success")
        self.smtp.assert_not_called()

    def test_the_connection_test_fails_when_the_list_is_not_in_the_account(self):
        self.api.reply([{"list_id": 2000, "list_name": "Other", "list_type": "newsletter"}])

        with self.assertRaises(UserError):
            self.newsman.test_smtp_connection()
