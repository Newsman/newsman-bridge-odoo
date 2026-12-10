"""The NewsMAN tracking script of the website pages."""

import logging

from markupsafe import Markup
from newsman import NewsmanError, TrackingScript
from odoo import models
from odoo.http import request

_logger = logging.getLogger(__name__)

#: The session key that remembers the last order reported as a purchase.
_REPORTED = "newsman_reported_order"


class Website(models.Model):
    _inherit = "website"

    def _newsman_tracking(self, product=None, order=None):
        """The script element for the head of a page; empty when tracking is off.

        The layout passes what the page shows, when the shop is installed: on a product page
        the product, which is reported as viewed; on the page shown after the checkout the
        order, which is reported as a purchase, once.

        :param product: The ``product`` value of the page, if any
        :param order: The ``order`` value of the page, if any
        """
        connector = self.env["newsman.connector"].sudo()
        if not connector._is_on("tracking_enabled"):
            return ""
        try:
            script = TrackingScript(connector._setting("remarketing_id"))
            script.currency(self.sudo().company_id.currency_id.name)
            if getattr(product, "_name", "") == "product.template" and len(product) == 1:
                script.view_product(self._newsman_product(product))
            if getattr(order, "_name", "") == "sale.order" and len(order) == 1:
                self._newsman_purchase(script, order.sudo())
        except NewsmanError as error:
            # A page must never fail because of the tracking script.
            _logger.warning("NewsMAN tracking script left out: %s", error)
            return ""

        # The SDK encodes every value it puts in the script, so the element is safe as it is.
        return Markup(script.render())  # noqa: S704

    def _newsman_product(self, product):
        """A product page in the words of the tracking script."""
        price = product.list_price
        if request and hasattr(product, "_get_combination_info"):
            # The price the visitor sees: with the price list and the taxes of the website.
            price = product._get_combination_info().get("price", price)

        return {
            "id": product.id,
            "name": product.name,
            "category": product.categ_id.sudo().name or "",
            "price": price,
        }

    def _newsman_purchase(self, script, order):
        """Adds the purchase to the script on the page shown right after the checkout."""
        if (
            not request
            or request.httprequest.path != "/shop/confirmation"
            or request.session.get(_REPORTED) == order.id
            or not hasattr(order, "_newsman_order")
        ):
            return
        sent = order._newsman_order()
        names = {
            line.product_id.product_tmpl_id.id: line.product_id.name
            for line in order.order_line
            if line.product_id
        }
        script.purchase(
            {"id": sent["order_no"], "revenue": sent["total"], "shipping": sent["shipping"]},
            [
                {
                    "id": line["id"],
                    "name": names.get(line["id"], ""),
                    "price": line["price"],
                    "quantity": line["quantity"],
                }
                for line in sent["products"]
            ],
        )
        request.session[_REPORTED] = order.id
