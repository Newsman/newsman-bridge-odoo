import json

from newsman import parse_webhook_events
from odoo.tests import HttpCase, tagged

from .common import NewsmanCase, NewsmanMixin

SECRET = "b7Jk2mQx9LrT4vWz8NcA1dF6gH3pS5uY"
EVENTS = [
    {"type": "unsub", "data": {"email": "Gone@Newsman.dev"}},
    {"type": "spam", "data": {"email": "angry@newsman.dev"}},
    {"type": "bounce", "data": {"email": "dead@newsman.dev", "hard_bounce": 1}},
    {"type": "bounce", "data": {"email": "full@newsman.dev", "hard_bounce": 0}},
    {"type": "subscribe", "data": {"email": "new@newsman.dev"}},
    {"type": "click", "data": {"email": "reader@newsman.dev", "link": "https://newsman.dev"}},
]


@tagged("post_install", "-at_install")
class TestWebhookEvents(NewsmanCase):
    def blacklisted(self):
        emails = [event["data"]["email"].lower() for event in EVENTS]

        return set(self.env["mail.blacklist"].search([("email", "in", emails)]).mapped("email"))

    def test_unsubscribes_complaints_and_hard_bounces_are_blacklisted(self):
        added = self.connector._handle_webhook_events(parse_webhook_events(EVENTS))

        self.assertEqual(added, 3)
        self.assertEqual(
            self.blacklisted(), {"gone@newsman.dev", "angry@newsman.dev", "dead@newsman.dev"}
        )

    def test_an_address_already_blacklisted_is_kept_once(self):
        self.env["mail.blacklist"].create({"email": "gone@newsman.dev"})

        self.connector._handle_webhook_events(parse_webhook_events(EVENTS[:1]))

        self.assertEqual(
            self.env["mail.blacklist"].search_count([("email", "=", "gone@newsman.dev")]), 1
        )

    def test_an_event_without_a_valid_email_is_skipped(self):
        events = parse_webhook_events(
            [{"type": "unsub", "data": {}}, {"type": "unsub", "data": {"email": "not an email"}}]
        )

        self.assertEqual(self.connector._handle_webhook_events(events), 0)

    def test_a_blacklisted_contact_is_left_out_of_the_next_sync(self):
        self.env["res.partner"].create({"name": "Gone Away", "email": "gone@newsman.dev"})
        # A contact that stays, so the sync has something to send in an empty database too.
        self.env["res.partner"].create({"name": "Still Here", "email": "here@newsman.dev"})
        self.connector._handle_webhook_events(parse_webhook_events(EVENTS[:1]))
        self.api.reply("import-1")

        self.env["res.partner"]._newsman_sync(full=True)

        sent = self.sent_rows()
        self.assertIn("here@newsman.dev", sent)
        self.assertNotIn("gone@newsman.dev", sent)


@tagged("post_install", "-at_install")
class TestWebhookAddress(NewsmanMixin, HttpCase):
    def setUp(self):
        super().setUp()
        self.connector._set_setting("webhook_secret", SECRET)
        self.connector._set_setting("webhook_enabled", "True")

    def post(self, secret=SECRET, events=EVENTS):
        return self.url_open(
            f"/newsman/webhook/{secret}", data={"newsman_events": json.dumps(events)}
        )

    def test_a_call_with_the_secret_blacklists_the_addresses(self):
        response = self.post()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"events": 6, "blacklisted": 3})
        self.assertTrue(self.env["mail.blacklist"].search([("email", "=", "gone@newsman.dev")]))
        self.assertFalse(self.env["mail.blacklist"].search([("email", "=", "new@newsman.dev")]))

    def test_a_wrong_secret_is_answered_as_if_nothing_were_there(self):
        response = self.post(secret="wrong")

        self.assertEqual(response.status_code, 404)
        self.assertFalse(self.env["mail.blacklist"].search([("email", "=", "gone@newsman.dev")]))

    def test_a_missing_secret_is_not_found(self):
        response = self.url_open("/newsman/webhook/", data={"newsman_events": "[]"})

        self.assertEqual(response.status_code, 404)

    def test_no_secret_in_the_settings_means_no_webhook(self):
        self.connector._set_setting("webhook_secret", "")

        self.assertEqual(self.post(secret="").status_code, 404)
        self.assertEqual(self.post(secret="False").status_code, 404)

    def test_the_webhook_switched_off_is_not_found(self):
        self.connector._set_setting("webhook_enabled", "")

        self.assertEqual(self.post().status_code, 404)

    def test_a_call_that_is_not_from_newsman_changes_nothing(self):
        response = self.url_open(f"/newsman/webhook/{SECRET}", data={"other": "1"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"events": 0, "blacklisted": 0})

    def test_events_that_cannot_be_read_are_a_bad_request(self):
        response = self.url_open(f"/newsman/webhook/{SECRET}", data={"newsman_events": "{not json"})

        self.assertEqual(response.status_code, 400)

    def test_the_address_only_takes_posts(self):
        response = self.url_open(f"/newsman/webhook/{SECRET}")

        self.assertNotEqual(response.status_code, 200)
