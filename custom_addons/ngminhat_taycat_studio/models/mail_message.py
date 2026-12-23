# -*- coding: utf-8 -*-
from collections import defaultdict

from odoo import api, models
from odoo.addons.mail.tools.discuss import Store
from odoo.tools import OrderedSet


class MailMessage(models.Model):
    _inherit = "mail.message"

    def _records_by_model_name(self):
        """Guard against EE->CE orphan models missing from self.env (e.g. approval.request, auto.backup)."""
        ids_by_model = defaultdict(OrderedSet)
        prefetch_ids_by_model = defaultdict(OrderedSet)
        prefetch_messages = self | self.browse(self._prefetch_ids)
        for message in prefetch_messages.filtered(lambda m: m.model and m.res_id and m.model in self.env):
            target = ids_by_model if message in self else prefetch_ids_by_model
            target[message.model].add(message.res_id)
        return {
            model_name: self.env[model_name]
            .browse(ids)
            .with_prefetch(tuple(ids_by_model[model_name] | prefetch_ids_by_model[model_name]))
            for model_name, ids in ids_by_model.items()
        }

    def _record_by_message(self):
        records_by_model_name = self._records_by_model_name()
        return {
            message: self.env[message.model]
            .browse(message.res_id)
            .with_prefetch(records_by_model_name[message.model]._prefetch_ids)
            for message in self.filtered(lambda m: m.model and m.res_id and m.model in self.env)
        }

    @api.model
    def _filter_records_for_message_operation(self, doc_model, doc_res_ids, operation):
        if not doc_model or doc_model not in self.env:
            return self.browse()
        return super()._filter_records_for_message_operation(doc_model, doc_res_ids, operation)

    @api.model
    def _get_with_access(self, message_id, operation, **kwargs):
        message = self.browse(message_id).exists()
        if message and message.model and message.model not in self.env:
            return message if message.sudo(False).has_access(operation) else self.browse()
        return super()._get_with_access(message_id, operation, **kwargs)

    def _message_notifications_to_store(self, store: Store):
        valid = self.filtered(lambda m: not m.model or m.model in self.env)
        orphan = self - valid
        if valid:
            super(MailMessage, valid)._message_notifications_to_store(store)
        for message in orphan:
            store.add(
                message,
                {
                    "author": Store.one(message.author_id, only_id=True),
                    "date": message.date,
                    "message_type": message.message_type,
                    "body": message.body,
                    "notifications": Store.many(message.notification_ids._filtered_for_web_client()),
                    "thread": False,
                },
            )


class MailTrackingValue(models.Model):
    _inherit = "mail.tracking.value"

    def _tracking_value_format_model(self, model):
        if model and model not in self.env:
            model = False
        return super()._tracking_value_format_model(model)


class IrAttachment(models.Model):
    _inherit = "ir.attachment"

    def _compute_res_name(self):
        valid = self.filtered(lambda a: not a.res_model or a.res_model in self.env)
        orphan = self - valid
        if valid:
            super(IrAttachment, valid)._compute_res_name()
        for attachment in orphan:
            attachment.res_name = False

    def _to_store(self, store: Store, /, *, fields=None, extra_fields=None):
        valid = self.filtered(lambda a: not a.res_model or a.res_model in self.env)
        orphan = self - valid
        if valid:
            super(IrAttachment, valid)._to_store(store, fields=fields, extra_fields=extra_fields)
        for attachment in orphan:
            req_fields = (
                list(fields)
                if fields is not None
                else [
                    "checksum",
                    "create_date",
                    "filename",
                    "mimetype",
                    "name",
                    "res_model",
                    "res_name",
                    "size",
                    "thread",
                    "type",
                    "url",
                ]
            )
            if extra_fields and fields is not None:
                req_fields.extend(extra_fields)
            data = attachment._read_format(
                [f for f in req_fields if f not in ("filename", "size", "thread")],
                load=False,
            )[0]
            if "filename" in req_fields:
                data["filename"] = attachment.name
            if "size" in req_fields:
                data["size"] = attachment.file_size
            if "thread" in req_fields:
                data["thread"] = False
            store.add(attachment, data)
