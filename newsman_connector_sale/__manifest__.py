{
    "name": "NewsMAN Connector - Sales",
    "summary": "Send confirmed sales orders to NewsMAN remarketing",
    "version": "18.0.1.0.0",
    "category": "Marketing/Email Marketing",
    "author": "NewsMAN",
    "website": "https://www.newsman.com",
    "license": "Other OSI approved licence",
    "depends": ["newsman_connector", "sale"],
    "data": [
        "data/ir_cron.xml",
        "views/res_config_settings_views.xml",
    ],
    "installable": True,
    "auto_install": True,
}
