from types import SimpleNamespace

from odoo.tests import HttpCase, TransactionCase, tagged

from odoo.addons.newsman_connector.tests.common import NewsmanMixin
from odoo.addons.newsman_connector_website.models import website as website_module

REMARKETING_ID = "12345-1234-000000000000000000000000-0123456789abcdef"


class TrackingMixin(NewsmanMixin):
    def setUp(self):
        super().setUp()
        self.connector._set_setting("remarketing_id", REMARKETING_ID)
        self.connector._set_setting("tracking_enabled", "True")
        self.website = self.env["website"].search([], limit=1)

    def shop_product(self):
        if "website_published" not in self.env["product.template"]._fields:
            self.skipTest("The shop (website_sale) is not installed.")

        return self.env["product.template"].create(
            {
                "name": "Elkton <Jacket>",
                "list_price": 249,
                "taxes_id": False,
                "website_published": True,
            }
        )


@tagged("post_install", "-at_install")
class TestTrackingScript(TrackingMixin, TransactionCase):
    def test_the_script_carries_the_remarketing_id(self):
        script = self.website._newsman_tracking()

        self.assertTrue(script.startswith("<script>"))
        self.assertIn(REMARKETING_ID, script)
        self.assertIn('_nzm.run("send", "pageview");', script)

    def test_there_is_no_script_while_the_switch_is_off(self):
        self.connector._set_setting("tracking_enabled", "")

        self.assertEqual(self.website._newsman_tracking(), "")

    def test_there_is_no_script_without_a_remarketing_id(self):
        self.connector._set_setting("remarketing_id", "")

        self.assertEqual(self.website._newsman_tracking(), "")

    def test_a_remarketing_id_that_is_not_one_leaves_the_page_without_the_script(self):
        self.connector._set_setting("remarketing_id", "<script>alert(1)</script>")

        with self.assertLogs("odoo.addons.newsman_connector_website.models.website", "WARNING"):
            self.assertEqual(self.website._newsman_tracking(), "")

    def test_a_product_page_reports_the_product_as_viewed(self):
        product = self.shop_product()

        script = self.website._newsman_tracking(product=product)

        self.assertIn('"ec:addProduct"', script)
        self.assertIn(f'"id":{product.id}', script.replace(" ", ""))
        self.assertIn('_nzm.run("ec:setAction", "detail");', script)
        self.assertNotIn("<Jacket>", script)

    def test_other_values_named_product_or_order_are_ignored(self):
        script = self.website._newsman_tracking(product="a text", order=self.website)

        self.assertNotIn("ec:", script)

    def test_the_page_after_the_checkout_reports_the_purchase_once(self):
        if "sale.order" not in self.env or not hasattr(self.env["sale.order"], "_newsman_order"):
            self.skipTest("Sales is not installed.")
        product = self.shop_product()
        partner = self.env["res.partner"].create({"name": "Ana Pop", "email": "ana@newsman.dev"})
        order = self.env["sale.order"].create(
            {
                "partner_id": partner.id,
                "order_line": [
                    (0, 0, {"product_id": product.product_variant_id.id, "product_uom_qty": 2})
                ],
            }
        )
        session = {}
        page = SimpleNamespace(
            httprequest=SimpleNamespace(path="/shop/confirmation"), session=session
        )
        self.patch(website_module, "request", page)

        script = self.website._newsman_tracking(order=order)

        self.assertIn('"ec:setAction", "purchase"', script)
        self.assertIn(order.name, script)
        self.assertIn(f'"revenue":"{order.amount_total:.2f}"', script.replace(" ", ""))
        self.assertNotIn("purchase", self.website._newsman_tracking(order=order))

        page.httprequest.path = "/shop/payment"
        session.clear()
        self.assertNotIn("purchase", self.website._newsman_tracking(order=order))


@tagged("post_install", "-at_install")
class TestTrackingPages(TrackingMixin, HttpCase):
    def test_the_pages_of_the_website_have_the_script_in_the_head(self):
        page = self.url_open("/").text

        head = page.split("</head>")[0]
        self.assertIn(REMARKETING_ID, head)

    def test_the_pages_have_no_script_while_the_switch_is_off(self):
        self.connector._set_setting("tracking_enabled", "")

        self.assertNotIn(REMARKETING_ID, self.url_open("/").text)

    def test_the_product_page_of_the_shop_reports_the_view(self):
        product = self.shop_product()

        page = self.url_open(product.website_url).text

        self.assertIn(REMARKETING_ID, page)
        self.assertIn('_nzm.run("ec:setAction", "detail");', page)
