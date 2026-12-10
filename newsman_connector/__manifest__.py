{
    "name": "NewsMAN Connector",
    "summary": "Send contacts to a NewsMAN list and keep unsubscribes in step",
    "description": """
Connects Odoo with NewsMAN (email and SMS marketing).

* Contacts with an email address are sent to a NewsMAN list.
* Unsubscribes, spam complaints and hard bounces reported by NewsMAN are added to the
  email blacklist of Odoo.
* Odoo can send its email through the NewsMAN transactional API: an outgoing mail server
  of the kind "NewsMAN API".
* With Sales installed, confirmed orders are sent to NewsMAN remarketing.
* With Website installed, the NewsMAN tracking script is added to the pages.
""",
    "version": "18.0.1.0.0",
    "category": "Marketing/Email Marketing",
    "author": "NewsMAN",
    "website": "https://www.newsman.com",
    "license": "Other OSI approved licence",
    "depends": ["base_setup", "mail"],
    "external_dependencies": {"python": ["newsman-sdk"]},
    "data": [
        "data/ir_cron.xml",
        "views/ir_mail_server_views.xml",
        "views/res_config_settings_views.xml",
    ],
    "installable": True,
    "application": False,
}
