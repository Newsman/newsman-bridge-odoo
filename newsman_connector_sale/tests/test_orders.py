from datetime import datetime, timedelta

from odoo import fields
from odoo.tests import tagged

from odoo.addons.newsman_connector.tests.common import NewsmanCase


def saved(request):
    """NewsMAN's answer when it takes every order of the call."""
    return {order["order_no"]: {"saved": True, "errors": []} for order in request.params["orders"]}


@tagged("post_install", "-at_install")
class TestOrders(NewsmanCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env["res.partner"].create(
            {"name": "Ana Pop", "email": "ana@newsman.dev", "phone": "+40 721 000 001"}
        )
        cls.tax = cls.env["account.tax"].create(
            {"name": "VAT 10%", "amount": 10, "amount_type": "percent", "price_include": False}
            if "price_include" in cls.env["account.tax"]._fields
            else {"name": "VAT 10%", "amount": 10, "amount_type": "percent"}
        )
        products = cls.env["product.product"]
        cls.shirt = products.create(
            {"name": "Shirt", "default_code": "SH-01", "list_price": 24.99, "taxes_id": False}
        )
        cls.book = products.create({"name": "Book", "list_price": 100, "taxes_id": cls.tax.ids})
        cls.voucher = products.create({"name": "Voucher", "type": "service", "taxes_id": False})
        # A price list of its own, so that the prices are the ones written here.
        cls.pricelist = cls.env["product.pricelist"].create({"name": "Plain prices"})

    def line(self, product, quantity=1, **values):
        return (0, 0, {"product_id": product.id, "product_uom_qty": quantity, **values})

    def order(self, *lines, confirm=True, **values):
        order = self.env["sale.order"].create(
            {
                "partner_id": self.partner.id,
                "pricelist_id": self.pricelist.id,
                "order_line": list(lines) or [self.line(self.shirt, 2)],
                **values,
            }
        )
        if confirm:
            order.action_confirm()
        # Confirming an order sets its date to now.
        order.date_order = datetime(2026, 5, 4, 10, 30, 0)
        order.company_id.partner_id.tz = "UTC"

        return order

    def touch(self, orders, moment):
        """Makes the orders look changed at the given time."""
        orders.flush_recordset()
        self.env.cr.execute(
            "UPDATE sale_order SET write_date = %s WHERE id IN %s", [moment, tuple(orders.ids)]
        )
        orders.invalidate_recordset(["write_date"])

    def test_a_confirmed_order_is_written_the_way_newsman_takes_it(self):
        order = self.order(self.line(self.shirt, 2))

        self.assertEqual(
            order._newsman_order(),
            {
                "order_no": order.name,
                "email": "ana@newsman.dev",
                "firstname": "Ana",
                "lastname": "Pop",
                "phone": "+40 721 000 001",
                "status": "sale",
                "created_at": "2026-05-04 10:30:00",
                "shipping": "0.00",
                "fees": 0,
                "total": "49.98",
                "currency": order.currency_id.name,
                "products": [
                    {
                        "id": self.shirt.product_tmpl_id.id,
                        "variation_code": "SH-01",
                        "quantity": 2,
                        "price": "24.99",
                    }
                ],
            },
        )

    def test_the_price_of_a_product_is_with_taxes_and_after_the_line_discount(self):
        order = self.order(self.line(self.book, 3, discount=50))

        sent = order._newsman_order()

        self.assertEqual(sent["products"][0]["price"], "55.00")
        self.assertEqual(sent["products"][0]["variation_code"], "")
        self.assertEqual(sent["total"], "165.00")
        self.assertNotIn("discount", sent)

    def test_a_line_with_a_negative_amount_is_the_discount(self):
        order = self.order(self.line(self.shirt, 2), self.line(self.voucher, 1, price_unit=-9.98))

        sent = order._newsman_order()

        self.assertEqual(sent["discount"], "9.98")
        self.assertEqual(sent["total"], "40.00")
        self.assertEqual(len(sent["products"]), 1)

    def test_a_delivery_line_is_the_shipping_fee(self):
        if "is_delivery" not in self.env["sale.order.line"]._fields:
            self.skipTest("The delivery module is not installed.")
        order = self.order(
            self.line(self.shirt, 2), self.line(self.voucher, 1, price_unit=15, is_delivery=True)
        )

        sent = order._newsman_order()

        self.assertEqual(sent["shipping"], "15.00")
        self.assertEqual(sent["total"], "64.98")
        self.assertEqual(len(sent["products"]), 1)

    def test_sections_and_notes_are_not_products(self):
        order = self.order(
            (0, 0, {"display_type": "line_section", "name": "Clothes"}),
            self.line(self.shirt, 1),
            (0, 0, {"display_type": "line_note", "name": "Thank you"}),
        )

        self.assertEqual(len(order._newsman_order()["products"]), 1)

    def test_the_order_date_is_written_in_the_time_zone_of_the_company(self):
        order = self.order()
        order.company_id.partner_id.tz = "Europe/Bucharest"

        self.assertEqual(order._newsman_order()["created_at"], "2026-05-04 13:30:00")

    def test_send_all_orders_sends_the_confirmed_orders(self):
        order = self.order()
        quotation = self.order(confirm=False)
        self.partner.copy({"email": False, "name": "No Email"})
        self.api.reply_with(saved)

        result = self.env["sale.order"]._newsman_sync(full=True)

        request = self.api.last_request
        self.assertEqual(request.operation, "remarketing.saveOrders")
        self.assertEqual(request.params["list_id"], "1000")
        numbers = [sent["order_no"] for sent in request.params["orders"]]
        self.assertIn(order.name, numbers)
        self.assertNotIn(quotation.name, numbers)
        self.assertEqual(result, {"sent": len(numbers), "statuses": 0, "failed": []})

    def test_an_order_of_a_customer_without_an_email_is_not_sent(self):
        nobody = self.env["res.partner"].create({"name": "No Email"})
        order = self.order(partner_id=nobody.id)
        self.api.reply_with(saved)

        self.env["sale.order"]._newsman_sync(full=True)

        requests = self.api.requests
        numbers = [sent["order_no"] for sent in requests[-1].params["orders"]] if requests else []
        self.assertNotIn(order.name, numbers)

    def test_the_first_scheduled_run_sends_nothing_and_notes_the_time(self):
        self.order()
        self.connector._set_setting("sync_orders", "True")

        self.env["sale.order"]._newsman_cron_sync()

        self.assertEqual(self.api.requests, [])
        self.assertTrue(self.connector._setting("orders_synced_at"))

    def test_a_scheduled_run_sends_only_the_orders_changed_since_the_last_one(self):
        now = fields.Datetime.now()
        old = self.order()
        changed = self.order()
        quotation = self.order(confirm=False)
        self.connector._set_setting("sync_orders", "True")
        self.connector._set_setting(
            "orders_synced_at", fields.Datetime.to_string(now + timedelta(hours=1))
        )
        self.touch(changed | quotation, now + timedelta(hours=2))
        self.api.reply_with(saved)

        self.env["sale.order"]._newsman_cron_sync()

        numbers = [sent["order_no"] for sent in self.api.last_request.params["orders"]]
        self.assertEqual(numbers, [changed.name])
        self.assertNotIn(old.name, numbers)
        self.assertIn("1 order(s) sent", self.connector._setting("orders_result"))

    def test_the_scheduled_run_does_nothing_while_the_switch_is_off(self):
        self.order()
        self.connector._set_setting("orders_synced_at", "2000-01-01 00:00:00")

        self.env["sale.order"]._newsman_cron_sync()

        self.assertEqual(self.api.requests, [])

    def test_an_order_newsman_does_not_save_is_reported_as_failed(self):
        now = fields.Datetime.now()
        order = self.order()
        self.connector._set_setting(
            "orders_synced_at", fields.Datetime.to_string(now + timedelta(hours=1))
        )
        self.touch(order, now + timedelta(hours=2))
        self.api.reply({order.name: {"saved": False, "errors": ["Invalid email"]}})

        with self.assertLogs("odoo.addons.newsman_connector_sale.models.sale_order", "WARNING"):
            result = self.env["sale.order"]._newsman_sync()

        self.assertEqual(result, {"sent": 0, "statuses": 0, "failed": [order.name]})
        self.assertFalse(order.newsman_status)

    def test_the_button_of_the_settings_says_how_many_orders_were_sent(self):
        self.order()
        self.api.reply_with(saved)

        action = self.env["res.config.settings"].create({}).action_newsman_sync_orders()

        self.assertEqual(action["tag"], "display_notification")
        self.assertIn("order(s) sent to NewsMAN", action["params"]["message"])

    def sync_changes(self):
        """A scheduled run that sends no order: only the changes of status."""
        self.connector._set_setting(
            "orders_synced_at",
            fields.Datetime.to_string(fields.Datetime.now() + timedelta(days=1)),
        )

        return self.env["sale.order"]._newsman_sync()

    def test_an_order_newsman_saved_keeps_its_status_without_looking_changed(self):
        order = self.order()
        self.touch(order, datetime(2026, 5, 4, 10, 30, 0))
        self.api.reply_with(saved)

        self.env["sale.order"]._newsman_sync(full=True)

        self.assertEqual(order.newsman_status, "sale")
        self.assertEqual(order.write_date, datetime(2026, 5, 4, 10, 30, 0))

    def test_a_cancelled_order_sends_its_new_status_once(self):
        order = self.order()
        self.api.reply_with(saved)
        self.env["sale.order"]._newsman_sync(full=True)
        order._action_cancel()
        self.api.reply(True)

        result = self.sync_changes()

        request = self.api.last_request
        self.assertEqual(request.operation, "remarketing.setPurchaseStatus")
        self.assertEqual(
            request.params, {"list_id": "1000", "order_id": order.name, "status": "cancel"}
        )
        self.assertEqual(result, {"sent": 0, "statuses": 1, "failed": []})
        self.assertEqual(order.newsman_status, "cancel")
        self.assertIn("1 status change(s) sent", self.connector._setting("orders_result"))

        calls = len(self.api.requests)
        self.sync_changes()
        self.assertEqual(len(self.api.requests), calls)

    def test_an_order_confirmed_again_sends_its_status_before_the_order(self):
        order = self.order()
        self.api.reply_with(saved)
        self.env["sale.order"]._newsman_sync(full=True)
        order._action_cancel()
        self.api.reply(True)
        self.sync_changes()
        order.action_draft()
        order.action_confirm()
        self.api.reply(True).reply_with(saved)

        result = self.env["sale.order"]._newsman_sync(full=True)

        operations = [request.operation for request in self.api.requests[-2:]]
        self.assertEqual(operations, ["remarketing.setPurchaseStatus", "remarketing.saveOrders"])
        self.assertEqual(self.api.requests[-2].params["status"], "sale")
        self.assertEqual(result["statuses"], 1)
        self.assertEqual(order.newsman_status, "sale")

    def test_a_quotation_cancelled_before_it_was_sent_sends_nothing(self):
        quotation = self.order(confirm=False)
        quotation._action_cancel()

        self.sync_changes()

        self.assertEqual(self.api.requests, [])
        self.assertFalse(quotation.newsman_status)

    def test_a_status_newsman_refuses_is_reported_and_tried_again_next_time(self):
        order = self.order()
        self.api.reply_with(saved)
        self.env["sale.order"]._newsman_sync(full=True)
        order._action_cancel()
        self.api.reply_error(1505, "No site_id for list_id: 1000")

        with self.assertLogs("odoo.addons.newsman_connector_sale.models.sale_order", "WARNING"):
            result = self.sync_changes()

        self.assertEqual(result, {"sent": 0, "statuses": 0, "failed": [order.name]})
        self.assertEqual(order.newsman_status, "sale")
        self.api.reply(True)
        self.assertEqual(self.sync_changes()["statuses"], 1)
