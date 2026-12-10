import json

from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from .common import NewsmanCase

LISTS = [
    {"list_id": 1000, "list_name": "Main", "list_type": "newsletter"},
    {"list_id": 1001, "list_name": "Texts", "list_type": "sms"},
]


@tagged("post_install", "-at_install")
class TestSettings(NewsmanCase):
    def test_the_client_uses_the_saved_key(self):
        self.api.reply(LISTS)

        self.connector._client().list.all()

        request = self.api.last_request
        self.assertEqual(request.operation, "list.all")
        self.assertEqual(request.headers["authorization"], "Bearer 1-testkey")
        self.assertIn("Odoo/", request.headers["user-agent"])

    def test_without_a_key_the_user_is_told_where_to_set_it(self):
        self.connector._set_setting("api_token", "")

        with self.assertRaises(UserError):
            self.connector._client()

    def test_a_text_that_is_not_a_key_is_refused_before_any_call(self):
        with self.assertRaises(UserError):
            self.connector._client("not a key")

        self.assertEqual(self.api.requests, [])

    def test_without_a_list_the_user_is_told_to_choose_one(self):
        self.connector._set_setting("list_id", "")

        with self.assertRaises(UserError):
            self.connector._list_id()

    def test_load_the_lists_saves_the_key_and_the_email_lists(self):
        settings = self.env["res.config.settings"].create({"newsman_api_token": " 7-newkey "})
        self.api.reply(LISTS)

        action = settings.action_newsman_load_lists()

        self.assertEqual(self.api.last_request.headers["authorization"], "Bearer 7-newkey")
        self.assertEqual(self.connector._setting("api_token"), "7-newkey")
        self.assertEqual(json.loads(self.connector._setting("lists")), [["1000", "Main"]])
        self.assertEqual(action["tag"], "reload")

    def test_a_key_newsman_refuses_is_not_saved(self):
        settings = self.env["res.config.settings"].create({"newsman_api_token": "7-wrongkey"})
        self.api.reply_error(1, "Invalid API key", status=401)

        with self.assertRaises(UserError):
            settings.action_newsman_load_lists()

        self.assertEqual(self.connector._setting("api_token"), "1-testkey")

    def test_the_list_is_chosen_among_the_loaded_ones(self):
        self.connector._set_setting("lists", json.dumps([["1000", "Main"], ["2000", "Second"]]))
        settings = self.env["res.config.settings"]

        choices = settings.fields_get(["newsman_list_id"])["newsman_list_id"]["selection"]
        self.assertEqual(
            [tuple(choice) for choice in choices], [("1000", "Main"), ("2000", "Second")]
        )

        settings.create({"newsman_list_id": "2000"}).execute()

        self.assertEqual(self.connector._list_id(), "2000")

    def test_the_chosen_list_stays_a_choice_when_the_lists_were_not_loaded(self):
        self.assertEqual(
            self.env["res.config.settings"]._newsman_list_choices(), [("1000", "1000")]
        )

    def test_the_switches_are_saved_with_the_settings(self):
        self.assertFalse(self.connector._is_on("sync_contacts"))

        self.env["res.config.settings"].create(
            {"newsman_sync_contacts": True, "newsman_webhook_enabled": True}
        ).execute()

        self.assertTrue(self.connector._is_on("sync_contacts"))
        self.assertTrue(self.connector._is_on("webhook_enabled"))

        self.env["res.config.settings"].create({"newsman_sync_contacts": False}).execute()

        self.assertFalse(self.connector._is_on("sync_contacts"))

    def test_the_remarketing_id_is_read_from_newsman(self):
        settings = self.env["res.config.settings"].create({"newsman_list_id": "1000"})
        self.api.reply(
            {"site_id": 12345, "list_id": 1000, "form_id": "0a1b2c", "control_list_hash": "ffee"}
        )

        settings.action_newsman_load_remarketing_id()

        self.assertEqual(self.api.last_request.operation, "remarketing.getSettings")
        self.assertEqual(self.connector._setting("remarketing_id"), "12345-1000-0a1b2c-ffee")

    def test_a_new_webhook_secret_gives_a_new_webhook_address(self):
        settings = self.env["res.config.settings"].create({})
        self.assertFalse(settings.newsman_webhook_url)

        settings.action_newsman_new_webhook_secret()

        secret = self.connector._setting("webhook_secret")
        self.assertGreaterEqual(len(secret), 32)
        settings = self.env["res.config.settings"].create({})
        self.assertTrue(settings.newsman_webhook_url.endswith(f"/newsman/webhook/{secret}"))

    def test_the_key_is_readable_by_administrators_only(self):
        user = new_test_user(self.env, login="newsman_employee", groups="base.group_user")
        params = self.env["ir.config_parameter"].with_user(user)
        read = params.get_str if hasattr(params, "get_str") else params.get_param

        with self.assertRaises(AccessError):
            read("newsman_connector.api_token")
        with self.assertRaises(AccessError):
            self.env["res.config.settings"].with_user(user).create({}).newsman_api_token
