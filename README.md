# NewsMAN Connector for Odoo

Connects Odoo with [NewsMAN](https://www.newsman.com) (email and SMS marketing). It works on
Odoo 18, 19 and 20 with the same code.

What it does:

- sends the contacts that have an email address to a NewsMAN list;
- sends the confirmed sales orders to NewsMAN remarketing (with the Sales app);
- adds to Odoo's email blacklist the addresses NewsMAN reports as unsubscribed, as spam
  complaints or as hard bounces;
- adds the NewsMAN tracking script to the website, with product views and purchases in the
  shop (with the Website and eCommerce apps);
- lets Odoo send its own email through the NewsMAN transactional API instead of SMTP, when
  you choose so.

Everything is off until you switch it on. The modules are in English and Romanian (the `i18n`
folder of each module): load Romanian in Settings > Languages to see them in Romanian.

## The modules

| Folder | Installed | What it holds |
|---|---|---|
| `newsman_connector` | by you | Settings, contacts, webhook, outgoing mail server |
| `newsman_connector_sale` | by Odoo, when Sales is installed | Orders |
| `newsman_connector_website` | by Odoo, when Website is installed | Tracking script |

You install `newsman_connector`; Odoo adds the other two by itself as soon as the apps they
need are there.

## Install

1. Install the NewsMAN Python SDK in the Python environment that runs Odoo:

   ```
   pip install newsman-sdk
   ```

   Until it is on PyPI, install it from GitHub:

   ```
   pip install "git+https://github.com/Newsman/newsman-sdk-python"
   ```

   Without it Odoo refuses to install the module and says that the external dependency
   `newsman-sdk` is not met.

2. Take the branch of your Odoo series (`18.0`, `19.0` or `20.0`; the code is the same, only
   the version in the manifests differs):

   ```
   git clone -b 19.0 https://github.com/Newsman/newsman-bridge-odoo
   ```

   Copy the three folders into a folder of your Odoo `addons_path` (or add this folder to
   it) and restart Odoo.

3. In Odoo: Apps > Update Apps List, search for "NewsMAN" (remove the "Apps" filter) and
   install "NewsMAN Connector".

## Settings

Open Settings > NewsMAN. Only administrators (the "Settings" access right) can open this page
and read the API key.

**Account**

- **API key**: from NewsMAN, Account > API, in the form `<user id>-<api key>`. Press "Save the
  key and load the lists": the key is checked with NewsMAN and saved, and the lists of the
  account are loaded.
- **List**: choose the list the contacts and the orders are sent to, then press Save.
- **Remarketing ID**: press "Get it from NewsMAN", or copy it from NewsMAN, Settings >
  Remarketing. The website tracking script needs it.

**Contacts**

- **Send contacts to NewsMAN**: every hour, the contacts changed since the last run are sent.
- **Sync now**: sends every contact now. Use it once, for the contacts that were in Odoo
  before the connector: the hourly run never sends old contacts by itself.

**Orders** (with Sales)

- **Send orders to NewsMAN**: every hour, the confirmed orders changed since the last run are
  sent.
- **Send all orders**: sends every confirmed order now. Use it once, for the old orders.

**Outgoing email**

- **SMTP account ID**: only when the NewsMAN list has several SMTP accounts. See "Sending
  Odoo's email through NewsMAN" below.

**Webhook**

- **Receive events from NewsMAN**: switches the webhook address on.
- **Webhook secret**: press "Make a new secret". The page then shows the webhook address,
  `https://<your Odoo>/newsman/webhook/<secret>`. Give this address to NewsMAN as the webhook
  of the list, for the events unsubscribe, spam complaint and bounce.

**Website** (with Website)

- **Add the NewsMAN tracking script to the website**.

## What is sent, and when

### Contacts

A contact is sent when it is active, has a valid email address and that address is not in
Odoo's email blacklist (Settings > Technical > Email > Email Blacklist, in developer mode). An
address shared by several contacts is sent once.

| NewsMAN field | Odoo |
|---|---|
| `email` | Email, in lower case |
| `firstname`, `lastname` | Name: the first word, and the rest. A company gives its whole name as the first name. |
| `phone` | Phone (or Mobile, on Odoo 18) |
| `city` | City |
| `country` | Country name |
| `company` | The company the person belongs to |

Empty values are left out. The contacts go to NewsMAN as an import, which NewsMAN works
through in the background; they are added to the list as subscribed. Send only people who
agreed to receive your messages. An address that is already in the list as unsubscribed
stays unsubscribed: the import updates its name and other fields only.

The hourly run is the scheduled action "NewsMAN: send changed contacts" (Settings > Technical
> Scheduled Actions), where the interval can be changed.

### Orders

An order is sent when it is confirmed (status "Sales Order") and its customer has an email
address.

| NewsMAN field | Odoo |
|---|---|
| `order_no` | Order reference, for example S00042 |
| `email`, `firstname`, `lastname`, `phone` | The customer of the order |
| `products` | One per order line: the id of the product, the internal reference (SKU) of the variant as `variation_code`, the quantity, the price of one unit with taxes and after the discount of the line |
| `shipping` | The delivery lines, with taxes |
| `discount` | The lines with a negative amount (rewards, discounts on the whole order) |
| `total` | Total with taxes |
| `currency` | Currency of the order |
| `status` | The status of the order in Odoo's own words: `sale` |
| `created_at` | Order date, in the time zone of the company's contact (else of the salesperson, else UTC) |

Sections, notes and down payments are not sent as products. The product id is the id of the
product template, the same id the website tracking script reports.

Later changes of the status of an order that was sent go to NewsMAN too: when such an order
is cancelled, the next run tells NewsMAN its new status, `cancel` (and `sale` again if it is
confirmed again). The status NewsMAN has is kept on the order (the technical field "Status sent
to NewsMAN"), so each change is sent once; a status NewsMAN refuses is tried again by the next
run. Quotations that were never confirmed send nothing.

The hourly run is the scheduled action "NewsMAN: send changed orders".

### Webhook

NewsMAN posts its events to the webhook address. For an unsubscribe, a spam complaint or a
hard bounce, the address is added to Odoo's email blacklist: Odoo stops sending marketing
email to it, and the contact is no longer sent to NewsMAN. Other events are ignored.

A call with a wrong secret is answered "404 Not Found". If your server has several databases,
Odoo must know which one a public address belongs to: set `dbfilter` so that the host name
selects one database.

### Website

The tracking script is added to the head of every website page. In the shop, a product page
reports the product as viewed, and the page shown after the checkout reports the purchase,
once.

## Sending Odoo's email through NewsMAN

This is off until you add an outgoing mail server of the kind "NewsMAN API":

1. Set the API key and the list in Settings > NewsMAN. The list must have an SMTP account in
   NewsMAN (Settings > SMTP); when it has several, fill in "SMTP account ID".
2. Open Settings > NewsMAN > Outgoing email > "Outgoing mail servers" (or Settings > General
   Settings > Emails > Use Custom Email Servers > Outgoing Email Servers) and press New.
3. Give it a name, and for "Authenticate with" choose **NewsMAN API**. There is no host, port
   or password to fill in.
4. In "FROM Filtering", write the domain (or the address) NewsMAN lets your account send from,
   for example `example.com`. Odoo then uses this server for senders of that domain, and
   rewrites other senders to your notification address.
5. Press "Test Connection": it checks the API key and the list. It does not send a message.

Odoo picks an outgoing mail server for each message by "FROM Filtering" and by priority, as it
always does. The messages that go to a NewsMAN server are handed to the NewsMAN transactional
API; your SMTP servers keep working as before. To stop sending through NewsMAN, archive or
delete the server.

Good to know:

- A message NewsMAN does not accept (for example a sender on a domain your account may not
  use) is marked as failed in Odoo, with NewsMAN's reason.
- Bounces of these messages are handled by NewsMAN and do not come back to Odoo's bounce
  address.
- Uninstalling the connector deletes the outgoing mail servers of the kind "NewsMAN API".

## For developers

- The NewsMAN client is made in one place: `self.env["newsman.connector"]._client()`.
- `res.partner._newsman_subscriber()` and `sale.order._newsman_order()` build what is sent
  for one record; `_newsman_domain()` on both models says which records are sent. Override
  them in a module of your own to send other fields or fewer records.
- The tests run with Odoo's own test runner and never leave the machine:

  ```
  odoo -d <database> -i newsman_connector --test-enable --stop-after-init \
      --test-tags /newsman_connector,/newsman_connector_sale,/newsman_connector_website
  ```

  `tools/verify_odoo.sh <series>` runs them on a new database in Docker (see the script for
  the image it needs).

## License

MIT.
