# -*- coding: utf-8 -*-
{
    "name": "Ngminhat Tay Cat Cloud Backup",
    "summary": "Sao lưu Database & Filestore tự động lên Google Drive và Microsoft OneDrive",
    "version": "18.0.1.0.0",
    "category": "Technical",
    "license": "LGPL-3",
    "author": "ngminhat",
    "depends": ["base", "mail"],
    "data": [
        "security/ir.model.access.csv",
        "data/ir_cron_data.xml",
        "views/backup_views.xml",
    ],
    "installable": True,
    "application": False,
    "auto_install": False,
}
