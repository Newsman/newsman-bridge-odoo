"""The address NewsMAN posts its events to: ``POST /newsman/webhook/<secret>``."""

from newsman import InvalidArgumentError, is_webhook_secret_valid, webhook_events_from_form
from odoo import http
from odoo.http import request
from werkzeug.exceptions import BadRequest, NotFound


class NewsmanWebhook(http.Controller):
    @http.route(
        "/newsman/webhook/<string:secret>",
        type="http",
        auth="public",
        methods=["POST"],
        csrf=False,
        save_session=False,
    )
    def webhook(self, secret, **_fields):
        """Reads the events of one call and blacklists the addresses to stop sending to.

        NewsMAN does not sign its calls: the secret in the address is what proves who calls.
        A wrong secret, or the webhook switched off, answers 404, as if nothing were here.
        """
        connector = request.env["newsman.connector"].sudo()
        expected = connector._setting("webhook_secret")
        if not connector._is_on("webhook_enabled") or not is_webhook_secret_valid(expected, secret):
            raise NotFound()
        try:
            events = webhook_events_from_form(request.httprequest.form)
        except InvalidArgumentError as error:
            raise BadRequest(str(error)) from error
        blacklisted = connector._handle_webhook_events(events)

        return request.make_json_response({"events": len(events), "blacklisted": blacklisted})
