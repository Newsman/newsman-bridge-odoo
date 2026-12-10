"""Sends the confirmed sales orders to NewsMAN remarketing, and later changes of their status.

self.env["sale.order"]._newsman_sync(full=True)    # every confirmed order
self.env["sale.order"]._newsman_sync()             # the ones changed since the last run

Each order sent keeps the status NewsMAN has for it (``newsman_status``). When the status of
such an order changes (cancelled, confirmed again), the next run sends the new one with
``remarketing.setPurchaseStatus``, in Odoo's own words ("cancel", "sale").
"""

import logging

import pytz
from newsman import ApiError, InvalidArgumentError, OrderSync, create_order
from odoo import api, fields, models
from odoo.tools import split_every

_logger = logging.getLogger(__name__)

#: How many orders are read from the database at a time.
BATCH = 200


class SaleOrder(models.Model):
    _inherit = "sale.order"

    newsman_status = fields.Char(
        string="Status sent to NewsMAN",
        copy=False,
        readonly=True,
        help="The status NewsMAN last received for the order; empty while it was not sent.",
    )

    def _newsman_order(self):
        """This order in the shape NewsMAN remarketing takes.

        What is read: the order number, the customer (email, name, phone), one product per
        line at the price of one unit with taxes and after the discount of the line, the
        delivery lines as the shipping fee, the lines with a negative amount (rewards,
        discounts on the whole order) as the discount, the total with taxes, the currency,
        the status and the order date.

        A product is sent with the id of its product template; the internal reference (SKU)
        of the variant ordered goes in ``variation_code``.

        :raises InvalidArgumentError: When the order has no customer email or no product
        """
        self.ensure_one()
        currency = self.currency_id
        partner = self.partner_id
        firstname, lastname = partner._newsman_names()
        products = []
        shipping = discount = 0.0
        for line in self.order_line:
            if line.display_type or not line.product_id or line.is_downpayment:
                continue
            if line._is_delivery():
                shipping += line.price_total
            elif line.price_total < 0 or line.product_uom_qty <= 0:
                discount -= line.price_total
            else:
                quantity = line.product_uom_qty
                products.append(
                    {
                        "id": line.product_id.product_tmpl_id.id,
                        "variation_code": line.product_id.default_code or "",
                        "quantity": int(quantity) if quantity == int(quantity) else quantity,
                        "price": self._newsman_amount(line.price_total / quantity),
                    }
                )
        order = {
            "order_no": self.name,
            "email": partner.email_normalized or "",
            "firstname": firstname,
            "lastname": lastname,
            "phone": partner.phone or self.partner_shipping_id.phone or "",
            "status": self.state,
            "created_at": self._newsman_local_time(self.date_order),
            "shipping": self._newsman_amount(shipping),
            "total": self._newsman_amount(self.amount_total),
            "currency": currency.name,
            "products": products,
        }
        if not currency.is_zero(discount):
            order["discount"] = self._newsman_amount(discount)

        return create_order(order)

    def _newsman_amount(self, value):
        """An amount as text, with the decimals of the currency of the order: "24.99"."""
        currency = self.currency_id

        return f"{currency.round(value):.{currency.decimal_places}f}"

    def _newsman_local_time(self, moment):
        """The time the company sees: NewsMAN reads a date without a time zone.

        The time zone is the one of the company's contact, else the one of the salesperson,
        else UTC.
        """
        zone = self.company_id.partner_id.tz or self.user_id.tz or "UTC"

        return pytz.utc.localize(moment).astimezone(pytz.timezone(zone)).replace(tzinfo=None)

    @api.model
    def _newsman_domain(self, since=None):
        """Which orders are sent: confirmed, with a customer that has an email.

        :param since: Only the orders changed at or after this time
        """
        domain = [("state", "=", "sale"), ("partner_id.email_normalized", "!=", False)]
        if since:
            domain.append(("write_date", ">=", since))

        return domain

    @api.model
    def _newsman_status_changes(self):
        """The orders sent to NewsMAN whose status is no longer the one NewsMAN has."""
        self.flush_model(["state", "newsman_status"])
        self.env.cr.execute(
            "SELECT id FROM sale_order"
            " WHERE newsman_status IS NOT NULL AND state != newsman_status ORDER BY id"
        )

        return self.browse([row[0] for row in self.env.cr.fetchall()])

    @api.model
    def _newsman_note_status(self, statuses):
        """Keeps the status NewsMAN now has for each order.

        Written in SQL so that the orders do not look changed (``write_date``) and are not sent
        again by the next run.

        :param statuses: Order id => status
        """
        if not statuses:
            return
        self.flush_model(["newsman_status"])
        by_status = {}
        for order_id, status in statuses.items():
            by_status.setdefault(status, []).append(order_id)
        for status, ids in by_status.items():
            for chunk in split_every(BATCH * 5, ids):
                self.env.cr.execute(
                    "UPDATE sale_order SET newsman_status = %s WHERE id IN %s",
                    [status, tuple(chunk)],
                )
        self.invalidate_model(["newsman_status"])

    @api.model
    def _newsman_send_statuses(self, newsman, list_id):
        """Sends the new status of the orders whose status changed after they were sent.

        :returns: ``(how many statuses NewsMAN took, the order numbers it refused)``
        """
        changed = 0
        failed = []
        for ids in split_every(BATCH, self._newsman_status_changes().ids):
            batch = self.browse(ids)
            taken = {}
            for order in batch:
                try:
                    newsman.remarketing.set_purchase_status(
                        list_id=list_id, order_id=order.name, status=order.state
                    )
                except ApiError as error:
                    # Tried again by the next run.
                    _logger.warning(
                        "NewsMAN did not take the status %s of order %s: %s",
                        order.state,
                        order.name,
                        error,
                    )
                    failed.append(order.name)
                    continue
                taken[order.id] = order.state
            self._newsman_note_status(taken)
            changed += len(taken)
            batch.invalidate_recordset()

        return changed, failed

    @api.model
    def _newsman_sync(self, full=False):
        """Sends orders to NewsMAN remarketing, which saves them in the background.

        First the new status of the orders sent before whose status changed (a cancelled
        order, for example), then the confirmed orders.

        :param full: True to send every confirmed order; False to send the ones changed since
            the last run. The very first run without ``full`` sends no order: it only notes
            the time, so that old orders go out when somebody asks for them.
        :returns: ``{"sent": how many orders NewsMAN took, "statuses": how many changes of
            status it took, "failed": the order numbers it refused or that could not be
            sent}``
        :raises UserError: When the API key or the list is not set
        :raises NewsmanError: When NewsMAN refuses a call or cannot be reached
        """
        connector = self.env["newsman.connector"]
        list_id = connector._list_id()
        started = fields.Datetime.to_string(fields.Datetime.now())
        since = None if full else connector._changed_since("orders_synced_at")
        newsman = connector._client()
        # Before the orders: an order confirmed again must not keep NewsMAN's old status.
        statuses, failed = self._newsman_send_statuses(newsman, list_id)
        sent = 0
        if full or since:
            order_ids = self.search(self._newsman_domain(since), order="id").ids

            # Order number => (id, status sent).
            numbers = {}

            def orders():
                for ids in split_every(BATCH, order_ids):
                    batch = self.browse(ids)
                    for order in batch:
                        try:
                            data = order._newsman_order()
                        except InvalidArgumentError as error:
                            # For example an order with notes only: it has no product.
                            _logger.info("NewsMAN: order %s was not sent: %s", order.name, error)
                            failed.append(order.name)
                            continue
                        numbers[order.name] = (order.id, order.state)
                        yield data
                    batch.invalidate_recordset()

            if order_ids:
                results = OrderSync(newsman).save_orders(list_id, orders())
                taken = {}
                for number, result in results.items():
                    if result.get("saved"):
                        sent += 1
                        if number in numbers:
                            order_id, status = numbers[number]
                            taken[order_id] = status
                    else:
                        _logger.warning(
                            "NewsMAN did not save order %s: %s", number, result.get("errors")
                        )
                        failed.append(number)
                self._newsman_note_status(taken)
        connector._set_setting("orders_synced_at", started)
        connector._set_setting(
            "orders_result",
            f"{started} UTC: {sent} order(s) sent, {statuses} status change(s) sent",
        )

        return {"sent": sent, "statuses": statuses, "failed": failed}

    @api.model
    def _newsman_cron_sync(self):
        """The scheduled action: sends the changed orders when the switch is on."""
        if self.env["newsman.connector"]._is_on("sync_orders"):
            self._newsman_sync()
