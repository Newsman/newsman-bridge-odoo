"""What the tests of the connector share: the settings, and a fake NewsMAN API."""

import json

from newsman.testing import MockApi
from odoo.tests import TransactionCase


class NewsmanMixin:
    """Sets an API key and a list, and sends every NewsMAN call to ``self.api``."""

    def setUp(self):
        super().setUp()
        self.connector = self.env["newsman.connector"]
        self.connector._set_setting("api_token", "1-testkey")
        self.connector._set_setting("list_id", "1000")
        self.api = MockApi()
        self.patch(type(self.connector), "_transport", lambda _model: self.api)

    def sent_rows(self):
        """The subscribers of the last import call, email => row."""
        lines = self.api.last_request.params["json_lines"]
        if lines.startswith('"'):
            # One line alone is valid JSON: the SDK wraps it so that NewsMAN reads it as text.
            lines = json.loads(lines)
        rows = [json.loads(line) for line in lines.splitlines()]

        return {row["email"]: row for row in rows}


class NewsmanCase(NewsmanMixin, TransactionCase):
    pass
