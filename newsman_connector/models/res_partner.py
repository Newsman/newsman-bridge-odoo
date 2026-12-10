"""Sends the contacts of Odoo to the NewsMAN list.

self.env["res.partner"]._newsman_sync(full=True)    # every contact
self.env["res.partner"]._newsman_sync()             # the ones changed since the last run
"""

import logging

from newsman import SubscriberImporter
from odoo import api, fields, models
from odoo.tools import split_every

_logger = logging.getLogger(__name__)

#: How many contacts are read from the database at a time.
BATCH = 1000


class ResPartner(models.Model):
    _inherit = "res.partner"

    def _newsman_names(self):
        """The first name and the last name NewsMAN gets for this contact.

        Odoo keeps one name: a company gives it whole as the first name, a person gives the
        first word as the first name and the rest as the last name. What a company is, is
        Odoo's own answer (from Odoo 20 on: a contact with a tax id and no parent).
        """
        self.ensure_one()
        name = " ".join((self.name or "").split())
        if self.is_company:
            return name, ""
        first, _, last = name.partition(" ")

        return first, last

    def _newsman_subscriber(self):
        """This contact as one row of a NewsMAN import. Empty values are left out."""
        self.ensure_one()
        firstname, lastname = self._newsman_names()
        company = self.commercial_partner_id
        row = {
            "email": self.email_normalized,
            "firstname": firstname,
            "lastname": lastname,
            # Odoo 18 still has a second phone field.
            "phone": self.phone or ("mobile" in self._fields and self.mobile) or "",
            "city": self.city,
            "country": self.country_id.name,
            # The company a person belongs to: the contact at the top of its family.
            "company": company.name if company != self else "",
        }

        return {name: value for name, value in row.items() if value}

    @api.model
    def _newsman_domain(self, since=None):
        """Which contacts are sent: active, with a valid email that is not blacklisted.

        :param since: Only the contacts changed at or after this time
        """
        domain = [("email_normalized", "!=", False), ("is_blacklisted", "=", False)]
        if since:
            domain.append(("write_date", ">=", since))

        return domain

    @api.model
    def _newsman_sync(self, full=False):
        """Sends contacts to the NewsMAN list, which imports them in the background.

        :param full: True to send every contact; False to send the ones changed since the
            last run. The very first run without ``full`` sends nothing: it only notes the
            time, so that old contacts go out when somebody asks for them.
        :returns: How many contacts were sent
        :raises UserError: When the API key or the list is not set
        :raises NewsmanError: When NewsMAN refuses the import or cannot be reached
        """
        connector = self.env["newsman.connector"]
        list_id = connector._list_id()
        started = fields.Datetime.to_string(fields.Datetime.now())
        since = None if full else connector._changed_since("contacts_synced_at")
        sent = set()
        if full or since:
            partner_ids = self.search(self._newsman_domain(since), order="id").ids

            def rows():
                # An address shared by several contacts is sent once.
                for ids in split_every(BATCH, partner_ids):
                    partners = self.browse(ids)
                    for partner in partners:
                        row = partner._newsman_subscriber()
                        if row["email"] not in sent:
                            sent.add(row["email"])
                            yield row
                    partners.invalidate_recordset()

            if partner_ids:
                import_ids = SubscriberImporter(connector._client()).import_(list_id, rows())
                _logger.info(
                    "NewsMAN: %s contact(s) sent to list %s, import(s) %s.",
                    len(sent),
                    list_id,
                    ", ".join(import_ids),
                )
        connector._set_setting("contacts_synced_at", started)
        connector._set_setting("contacts_result", f"{started} UTC: {len(sent)} contact(s) sent")

        return len(sent)

    @api.model
    def _newsman_cron_sync(self):
        """The scheduled action: sends the changed contacts when the switch is on."""
        if self.env["newsman.connector"]._is_on("sync_contacts"):
            self._newsman_sync()
