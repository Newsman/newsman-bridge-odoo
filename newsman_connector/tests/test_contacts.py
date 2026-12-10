from datetime import timedelta

from newsman import ApiError
from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import NewsmanCase


@tagged("post_install", "-at_install")
class TestContacts(NewsmanCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        partners = cls.env["res.partner"]
        cls.company = partners.create(
            {
                "name": "Acme SRL",
                "is_company": True,
                "vat": "RO00000000",
                "email": "office@newsman.dev",
            }
        )
        cls.ana = partners.create(
            {
                "name": "Ana Maria Pop",
                "email": "Ana Pop <Ana@Newsman.dev>",
                "phone": "+40 721 000 001",
                "city": "Cluj-Napoca",
                "country_id": cls.env.ref("base.ro").id,
            }
        )
        cls.employee = partners.create(
            {"name": "Radu Ban", "email": "radu@newsman.dev", "parent_id": cls.company.id}
        )
        cls.stopped = partners.create({"name": "Dan Stop", "email": "stop@newsman.dev"})
        cls.env["mail.blacklist"].create({"email": "stop@newsman.dev"})
        cls.silent = partners.create({"name": "Ion Mut"})
        cls.archived = partners.create(
            {"name": "Old One", "email": "old@newsman.dev", "active": False}
        )

    def touch(self, partners, moment):
        """Makes the contacts look changed at the given time."""
        partners.flush_recordset()
        self.env.cr.execute(
            "UPDATE res_partner SET write_date = %s WHERE id IN %s", [moment, tuple(partners.ids)]
        )
        partners.invalidate_recordset(["write_date"])

    def test_sync_now_sends_every_contact_that_has_an_email(self):
        self.api.reply("import-1")

        count = self.env["res.partner"]._newsman_sync(full=True)

        request = self.api.last_request
        self.assertEqual(request.operation, "import.jsonl")
        self.assertEqual(request.params["list_id"], "1000")
        rows = self.sent_rows()
        self.assertEqual(count, len(rows))
        self.assertEqual(
            rows["ana@newsman.dev"],
            {
                "email": "ana@newsman.dev",
                "firstname": "Ana",
                "lastname": "Maria Pop",
                "phone": "+40 721 000 001",
                "city": "Cluj-Napoca",
                "country": "Romania",
            },
        )
        self.assertEqual(rows["radu@newsman.dev"]["company"], "Acme SRL")
        self.assertEqual(
            rows["office@newsman.dev"], {"email": "office@newsman.dev", "firstname": "Acme SRL"}
        )

    def test_blacklisted_archived_and_missing_emails_are_never_sent(self):
        self.api.reply("import-1")

        self.env["res.partner"]._newsman_sync(full=True)

        rows = self.sent_rows()
        self.assertNotIn("stop@newsman.dev", rows)
        self.assertNotIn("old@newsman.dev", rows)
        self.assertNotIn(None, rows)
        self.assertNotIn("", rows)

    def test_an_address_shared_by_two_contacts_is_sent_once(self):
        self.env["res.partner"].create({"name": "Ana Again", "email": "ana@newsman.dev"})
        self.api.reply("import-1")

        self.env["res.partner"]._newsman_sync(full=True)

        lines = self.api.last_request.params["json_lines"]
        self.assertEqual(lines.count('"ana@newsman.dev"'), 1)

    def test_the_first_scheduled_run_sends_nothing_and_notes_the_time(self):
        self.connector._set_setting("sync_contacts", "True")

        self.env["res.partner"]._newsman_cron_sync()

        self.assertEqual(self.api.requests, [])
        self.assertTrue(self.connector._setting("contacts_synced_at"))

    def test_a_scheduled_run_sends_only_the_contacts_changed_since_the_last_one(self):
        now = fields.Datetime.now()
        self.connector._set_setting("sync_contacts", "True")
        self.connector._set_setting(
            "contacts_synced_at", fields.Datetime.to_string(now + timedelta(hours=1))
        )
        self.touch(self.ana | self.stopped | self.silent, now + timedelta(hours=2))
        self.api.reply("import-1")

        self.env["res.partner"]._newsman_cron_sync()

        self.assertEqual(list(self.sent_rows()), ["ana@newsman.dev"])
        self.assertGreaterEqual(
            self.connector._setting("contacts_synced_at"), fields.Datetime.to_string(now)
        )
        self.assertIn("1 contact(s) sent", self.connector._setting("contacts_result"))

    def test_a_contact_changed_just_before_the_last_run_is_sent_again(self):
        now = fields.Datetime.now()
        self.connector._set_setting("sync_contacts", "True")
        self.connector._set_setting(
            "contacts_synced_at", fields.Datetime.to_string(now + timedelta(hours=1))
        )
        self.touch(self.ana, now + timedelta(minutes=57))
        self.api.reply("import-1")

        self.env["res.partner"]._newsman_cron_sync()

        self.assertEqual(list(self.sent_rows()), ["ana@newsman.dev"])

    def test_a_scheduled_run_calls_nothing_when_no_contact_changed(self):
        self.connector._set_setting("sync_contacts", "True")
        self.connector._set_setting(
            "contacts_synced_at",
            fields.Datetime.to_string(fields.Datetime.now() + timedelta(hours=1)),
        )

        self.env["res.partner"]._newsman_cron_sync()

        self.assertEqual(self.api.requests, [])

    def test_the_scheduled_run_does_nothing_while_the_switch_is_off(self):
        self.connector._set_setting("contacts_synced_at", "2000-01-01 00:00:00")

        self.env["res.partner"]._newsman_cron_sync()

        self.assertEqual(self.api.requests, [])
        self.assertEqual(self.connector._setting("contacts_synced_at"), "2000-01-01 00:00:00")

    def test_a_refused_import_keeps_the_time_of_the_last_run(self):
        self.connector._set_setting("contacts_synced_at", "2000-01-01 00:00:00")
        self.api.reply_error(2, "The list does not exist")

        with self.assertRaises(ApiError):
            self.env["res.partner"]._newsman_sync()

        self.assertEqual(self.connector._setting("contacts_synced_at"), "2000-01-01 00:00:00")

    def test_the_sync_needs_a_list(self):
        self.connector._set_setting("list_id", "")

        with self.assertRaises(UserError):
            self.env["res.partner"]._newsman_sync(full=True)

        self.assertEqual(self.api.requests, [])

    def test_the_button_of_the_settings_says_how_many_contacts_were_sent(self):
        self.api.reply("import-1")

        action = self.env["res.config.settings"].create({}).action_newsman_sync_contacts()

        self.assertEqual(action["tag"], "display_notification")
        self.assertIn("contact(s) sent to NewsMAN", action["params"]["message"])

    def test_the_button_of_the_settings_shows_what_newsman_answered_when_it_refuses(self):
        self.api.reply_error(2, "The list does not exist")

        with self.assertRaisesRegex(UserError, "The list does not exist"):
            self.env["res.config.settings"].create({}).action_newsman_sync_contacts()
