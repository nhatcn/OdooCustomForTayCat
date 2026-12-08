import html
import json
import re
from datetime import date, datetime

from odoo import api, fields, models, _
from odoo.exceptions import AccessError
from odoo.osv import expression

_TAG_RE = re.compile(r"<[^>]+>")

BLOCKED_MODELS = {
    "ir.config_parameter",
    "ir.mail_server",
    "fetchmail.server",
    "res.users.apikeys",
    "res.users.apikeys.description",
    "res.users.apikeys.show",
    "auth.oauth.provider",
    "payment.provider",
    "payment.token",
    "base.import.import",
}

SECRET_FIELD_PATTERNS = (
    "password",
    "secret",
    "token",
    "api_key",
    "apikey",
    "private_key",
    "signing_key",
    "client_secret",
    "totp_",
    "webhook_secret",
)


def _strip_html(raw_html, limit=12000):
    if not raw_html:
        return ""
    text = re.sub(r"</(p|div|li|tr|h[1-6])>", "\n", str(raw_html), flags=re.IGNORECASE)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = _TAG_RE.sub(" ", text)
    text = html.unescape(text)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    cleaned = "\n".join(ln for ln in lines if ln)
    return cleaned[:limit]


def _is_secret_field(fname):
    low = (fname or "").lower()
    return any(p in low for p in SECRET_FIELD_PATTERNS)


def _json_safe(val):
    if isinstance(val, (datetime, date)):
        return val.isoformat()
    if isinstance(val, bytes):
        return "<binary>"
    if isinstance(val, (list, tuple)):
        return [_json_safe(x) for x in val]
    if isinstance(val, dict):
        return {str(k): _json_safe(v) for k, v in val.items()}
    return val


class NgminhatTaycatAiEngine(models.AbstractModel):
    _name = "ngminhat.taycat.ai.engine"
    _description = "Tay Cat AI Read-Only Odoo Tool Engine"

    @api.model
    def get_tool_definitions(self):
        """Return JSON schemas for read-only Odoo exploration & Q&A tools."""
        return [
            {
                "name": "get_current_context",
                "description": (
                    "Đọc thông tin bản ghi/màn hình Odoo người dùng đang mở hiện tại "
                    "(nếu có) cùng thông tin công ty, tiền tệ và thời gian hiện tại."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {},
                },
            },
            {
                "name": "get_business_snapshot",
                "description": (
                    "Lấy bức tranh tổng quan nhanh về hệ thống Odoo hiện tại mà user có quyền xem "
                    "(số đơn Bán hàng/TikTok/Shopee, giao nhận kho, sản xuất MRP, mua hàng, hóa đơn, Kiến thức)."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {},
                },
            },
            {
                "name": "list_models",
                "description": (
                    "Tìm tên kỹ thuật (model_name) của các bảng/module đã cài trong Odoo theo từ khóa "
                    "(VD: 'sale', 'stock', 'mrp', 'tiktok', 'shopee', 'knowledge', 'account', 'hr', 'crm')."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "keyword": {
                            "type": "string",
                            "description": "Từ khóa tìm tên model hoặc tên hiển thị, để trống để lấy các model phổ biến.",
                        }
                    },
                },
            },
            {
                "name": "describe_model",
                "description": (
                    "Xem danh sách field quan trọng, kiểu dữ liệu, và các giá trị Selection của một model Odoo "
                    "trước khi viết domain truy vấn."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "model_name": {
                            "type": "string",
                            "description": "Tên kỹ thuật model Odoo (VD: sale.order, stock.quant, mrp.production).",
                        }
                    },
                    "required": ["model_name"],
                },
            },
            {
                "name": "search_records",
                "description": (
                    "Tìm và đọc bản ghi từ model Odoo (chỉ đọc theo quyền user). "
                    "Ưu tiên dùng tham số query cho tìm kiếm theo từ khóa nhiều từ (VD: query='khóm đòn')."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "model_name": {
                            "type": "string",
                            "description": "Tên kỹ thuật model Odoo (VD: sale.order, product.template, product.product).",
                        },
                        "query": {
                            "type": "string",
                            "description": "Từ khóa tìm kiếm thông minh theo từng từ trong tên/mã (VD: 'khóm đòn' tự khớp 'Khóm cuộn đòn').",
                        },
                        "domain_json": {
                            "type": "string",
                            "description": "Chuỗi JSON mảng domain Odoo bổ sung, VD: '[[\"state\",\"=\",\"sale\"]]' hoặc '[]'.",
                        },
                        "fields": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Danh sách field gọn nhẹ cần lấy.",
                        },
                        "order": {
                            "type": "string",
                            "description": "Chuỗi sắp xếp, VD: 'id desc' hoặc 'name asc'.",
                        },
                        "limit": {
                            "type": "integer",
                            "description": "Số bản ghi tối đa (mặc định 25, tối đa 40).",
                        },
                    },
                    "required": ["model_name"],
                },
            },
            {
                "name": "aggregate_records",
                "description": (
                    "Thống kê / tổng hợp / đếm / tính tổng dữ liệu Odoo bằng read_group "
                    "(VD: doanh thu theo order_type, đếm đơn theo state, tồn kho theo kho)."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "model_name": {
                            "type": "string",
                            "description": "Tên kỹ thuật model Odoo (VD: sale.order, stock.quant, account.move).",
                        },
                        "domain_json": {
                            "type": "string",
                            "description": "Chuỗi JSON mảng domain lọc Odoo, VD: '[]'.",
                        },
                        "groupby": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Danh sách field nhóm theo (VD: ['order_type', 'state'] hoặc ['date_order:month']).",
                        },
                        "fields": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Các field số cần tính tổng/giá trị (VD: ['amount_total', 'qty_available']).",
                        },
                        "limit": {
                            "type": "integer",
                            "description": "Số nhóm tối đa (mặc định 20).",
                        },
                    },
                    "required": ["model_name"],
                },
            },
            {
                "name": "search_knowledge",
                "description": (
                    "Tìm kiếm bài viết quy trình, hướng dẫn, tài liệu nội bộ trong module Kiến thức (ngminhat_knowledge) "
                    "theo đúng quyền của người dùng hiện tại."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Từ khóa cần tìm trong tiêu đề hoặc nội dung bài viết Kiến thức.",
                        },
                        "limit": {
                            "type": "integer",
                            "description": "Số bài viết trả về (mặc định 8).",
                        },
                    },
                    "required": ["query"],
                },
            },
            {
                "name": "read_knowledge_article",
                "description": "Đọc nội dung đầy đủ của một bài viết Kiến thức theo ID.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "article_id": {
                            "type": "integer",
                            "description": "ID của bài viết trong knowledge.article.",
                        }
                    },
                    "required": ["article_id"],
                },
            },
        ]

    @api.model
    def execute_tool(self, tool_name, args, context_info=None, collected_refs=None):
        """Dispatch read-only tool cleanly under current user's ACLs. Returns (result_dict, summary_str)."""
        args = args or {}
        context_info = context_info or {}
        if collected_refs is None:
            collected_refs = []

        dispatch = {
            "get_current_context": lambda: self._tool_get_current_context(context_info, collected_refs),
            "get_business_snapshot": lambda: self._tool_get_business_snapshot(),
            "list_models": lambda: self._tool_list_models(args),
            "describe_model": lambda: self._tool_describe_model(args),
            "search_records": lambda: self._tool_search_records(args, collected_refs),
            "aggregate_records": lambda: self._tool_aggregate_records(args),
            "search_knowledge": lambda: self._tool_search_knowledge(args, collected_refs),
            "read_knowledge_article": lambda: self._tool_read_knowledge_article(args, collected_refs),
        }
        fn = dispatch.get(tool_name)
        if not fn:
            return {"error": f"Unknown tool: {tool_name}"}, f"Tool không hợp lệ ({tool_name})"
        try:
            return fn()
        except AccessError as ae:
            return {"error": f"Bạn không có quyền đọc dữ liệu này: {ae}"}, "Không đủ quyền truy cập"
        except Exception as exc:
            return {"error": str(exc)}, f"Lỗi truy vấn: {str(exc)[:80]}"

    def _validate_model(self, model_name):
        mname = (model_name or "").strip()
        if not mname or mname not in self.env:
            raise ValueError(f"Model '{mname}' không tồn tại trong hệ thống.")
        if mname in BLOCKED_MODELS or mname.startswith("ngminhat.taycat.ai."):
            raise AccessError(f"Model '{mname}' chứa thông tin hệ thống nhạy cảm và bị khóa đối với Trợ lý AI.")
        Model = self.env[mname]
        Model.check_access("read")
        return Model

    def _safe_fields_for_model(self, Model, requested=None):
        fields_meta = Model._fields
        if requested:
            picked = []
            for f in requested:
                if f in fields_meta and not _is_secret_field(f) and fields_meta[f].type != "binary":
                    picked.append(f)
            if "id" not in picked:
                picked.insert(0, "id")
            return picked[:16]

        priority = [
            "name", "display_name", "code", "default_code", "state", "status",
            "order_type", "partner_id", "user_id", "company_id", "product_id",
            "location_id", "warehouse_id", "date_order", "date", "scheduled_date",
            "amount_total", "amount_residual", "qty_available", "quantity",
            "product_qty", "category", "parent_id", "active", "write_date",
        ]
        picked = ["id"]
        for fname in priority:
            if fname in fields_meta and fname not in picked and not _is_secret_field(fname):
                picked.append(fname)
        for fname, field in fields_meta.items():
            if len(picked) >= 12:
                break
            if fname in picked or fname.startswith("_") or _is_secret_field(fname):
                continue
            if field.type in ("char", "float", "integer", "monetary", "boolean", "selection", "date", "datetime", "many2one"):
                if field.store:
                    picked.append(fname)
        return picked

    def _parse_domain(self, domain_raw):
        if not domain_raw:
            return []
        if isinstance(domain_raw, list):
            return domain_raw
        if isinstance(domain_raw, str):
            raw = domain_raw.strip()
            if not raw:
                return []
            parsed = json.loads(raw)
            if not isinstance(parsed, list):
                raise ValueError("domain_json phải là một mảng JSON.")
            return parsed
        return []

    def _format_record_row(self, rec, fields_list):
        row = {"id": rec.id}
        fdict = rec._fields
        for fname in fields_list:
            if fname == "id" or fname not in fdict or _is_secret_field(fname):
                continue
            field = fdict[fname]
            val = rec[fname]
            if field.type == "many2one":
                row[fname] = f"{val.display_name} (#{val.id})" if val else False
            elif field.type in ("one2many", "many2many"):
                row[fname] = f"[{len(val)} mục: {', '.join(x.display_name for x in val[:5])}]" if val else "[]"
            elif field.type == "selection":
                sel_fn = field.selection(rec) if callable(field.selection) else field.selection
                sel_map = dict(sel_fn or [])
                row[fname] = sel_map.get(val, val)
            elif field.type == "html":
                row[fname] = _strip_html(val, limit=450)
            elif field.type == "text":
                row[fname] = (val or "")[:450]
            else:
                row[fname] = _json_safe(val)
        return row

    def _add_ref(self, collected_refs, model_name, res_id, label):
        if not model_name or not res_id:
            return
        for existing in collected_refs:
            if existing["model"] == model_name and existing["res_id"] == res_id:
                return
        if len(collected_refs) < 12:
            collected_refs.append({"model": model_name, "res_id": int(res_id), "name": str(label or f"#{res_id}")})

    def _tool_get_current_context(self, context_info, collected_refs):
        info = {
            "user_name": self.env.user.name,
            "user_id": self.env.uid,
            "company_name": self.env.company.name,
            "currency": self.env.company.currency_id.name,
            "now_utc": fields.Datetime.now().isoformat(),
            "active_model": context_info.get("model") or False,
            "active_res_id": context_info.get("res_id") or False,
        }
        c_model = context_info.get("model")
        c_id = context_info.get("res_id")
        if c_model and c_id and c_model in self.env and c_model not in BLOCKED_MODELS:
            try:
                Model = self._validate_model(c_model)
                rec = Model.browse(int(c_id)).exists()
                if rec:
                    rec.check_access("read")
                    flist = self._safe_fields_for_model(Model)
                    info["active_record"] = self._format_record_row(rec, flist)
                    self._add_ref(collected_refs, c_model, rec.id, rec.display_name)
            except Exception as exc:
                info["active_record_error"] = str(exc)
        return info, "Đọc ngữ cảnh màn hình hiện tại"

    def _tool_get_business_snapshot(self):
        snapshot = {"company": self.env.company.name, "modules": {}}
        checks = [
            ("sale.order", "orders_total", []),
            ("sale.order", "orders_odoo", ["|", ("order_type", "=", "odoo"), ("order_type", "=", False)]),
            ("sale.order", "orders_tiktok", [("order_type", "=", "tiktok")]),
            ("sale.order", "orders_shopee", [("order_type", "=", "shopee")]),
            ("product.template", "products", [("active", "=", True)]),
            ("stock.picking", "pickings_pending", [("state", "in", ("confirmed", "assigned"))]),
            ("mrp.production", "manufacturing_open", [("state", "in", ("confirmed", "progress", "to_close"))]),
            ("purchase.order", "purchase_orders", [("state", "in", ("purchase", "done"))]),
            ("account.move", "invoices_posted", [("move_type", "in", ("out_invoice", "in_invoice")), ("state", "=", "posted")]),
            ("knowledge.article", "knowledge_articles", [("active", "=", True), ("is_template", "=", False)]),
        ]
        for mname, key, dom in checks:
            if mname not in self.env:
                continue
            try:
                Model = self.env[mname]
                Model.check_access("read")
                if key == "orders_tiktok" and "order_type" not in Model._fields:
                    continue
                if key == "orders_shopee" and "order_type" not in Model._fields:
                    continue
                snapshot["modules"][key] = Model.search_count(dom)
            except AccessError:
                continue
            except Exception:
                continue
        return snapshot, f"Tổng quan {len(snapshot['modules'])} phân hệ Odoo"

    def _tool_list_models(self, args):
        kw = (args.get("keyword") or "").strip()
        IrModel = self.env["ir.model"].sudo()
        dom = [("transient", "=", False)]
        if kw:
            dom = ["&", *dom, "|", ("model", "ilike", kw), ("name", "ilike", kw)]
        else:
            dom.append(("model", "in", [
                "sale.order", "purchase.order", "account.move", "product.template",
                "product.product", "stock.quant", "stock.picking", "stock.lot",
                "mrp.production", "mrp.bom", "crm.lead", "project.task",
                "hr.employee", "res.partner", "knowledge.article",
                "tiktok.shop", "shopee.shop", "ecommerce.shop",
            ]))
        rows = IrModel.search(dom, order="model asc", limit=40)
        accessible = []
        for r in rows:
            if r.model in BLOCKED_MODELS or r.model not in self.env:
                continue
            if self.env[r.model].has_access("read"):
                accessible.append({"model": r.model, "name": r.name})
        return {"models": accessible}, f"Tìm thấy {len(accessible)} model phù hợp"

    def _tool_describe_model(self, args):
        Model = self._validate_model(args.get("model_name"))
        fields_info = []
        for fname, field in sorted(Model._fields.items()):
            if fname.startswith("_") or _is_secret_field(fname):
                continue
            item = {
                "name": fname,
                "string": str(field.string or fname),
                "type": field.type,
                "stored": bool(field.store),
            }
            if field.comodel_name:
                item["relation"] = field.comodel_name
            if field.type == "selection":
                try:
                    sel = field.selection(Model) if callable(field.selection) else field.selection
                    item["selection"] = [[k, str(v)] for k, v in (sel or [])[:25]]
                except Exception:
                    pass
            fields_info.append(item)
            if len(fields_info) >= 85:
                break
        return {
            "model": Model._name,
            "description": Model._description,
            "fields": fields_info,
        }, f"Mô tả {len(fields_info)} trường của {Model._name}"

    def _build_word_query_domain(self, Model, query_str):
        tokens = [t.strip() for t in re.split(r"\s+", (query_str or "").strip()) if t.strip()]
        if not tokens:
            return []
        search_fields = [
            f for f in ("name", "default_code", "barcode", "ref")
            if f in Model._fields and (Model._fields[f].store or Model._fields[f].inherited or Model._fields[f].search)
        ]
        if not search_fields:
            return []
        dom = []
        for tok in tokens[:6]:
            if len(search_fields) == 1:
                tok_dom = [(search_fields[0], "ilike", tok)]
            else:
                tok_dom = expression.OR([[(sf, "ilike", tok)] for sf in search_fields[:2]])
            dom = expression.AND([dom, tok_dom]) if dom else tok_dom
        return dom

    def _relax_domain_ilike(self, Model, domain):
        """Split multi-word ilike clauses so 'khóm đòn' automatically finds 'Khóm cuộn đòn'."""
        relaxed = []
        changed = False
        for leaf in domain:
            if isinstance(leaf, (list, tuple)) and len(leaf) == 3 and leaf[1] == "ilike" and isinstance(leaf[2], str) and " " in leaf[2].strip():
                fld = leaf[0]
                words = [w for w in leaf[2].strip().split() if w]
                if len(words) > 1:
                    changed = True
                    for w in words[:6]:
                        relaxed.append((fld, "ilike", w))
                    continue
            relaxed.append(leaf)
        return relaxed if changed else None

    def _tool_search_records(self, args, collected_refs):
        Model = self._validate_model(args.get("model_name"))
        domain = self._parse_domain(args.get("domain_json") or args.get("domain"))
        query_str = (args.get("query") or "").strip()
        if query_str:
            q_dom = self._build_word_query_domain(Model, query_str)
            if q_dom:
                domain = expression.AND([domain, q_dom]) if domain else q_dom

        fields_list = self._safe_fields_for_model(Model, args.get("fields"))
        limit = min(max(int(args.get("limit") or 25), 1), 40)
        order = (args.get("order") or "id desc").strip()

        total = Model.search_count(domain)
        if total == 0 and domain:
            relaxed = self._relax_domain_ilike(Model, domain)
            if relaxed:
                total_relaxed = Model.search_count(relaxed)
                if total_relaxed > 0:
                    domain = relaxed
                    total = total_relaxed

        recs = Model.search(domain, order=order, limit=limit)
        records_data = []
        for rec in recs:
            records_data.append(self._format_record_row(rec, fields_list))
            self._add_ref(collected_refs, Model._name, rec.id, rec.display_name)
        return {
            "model": Model._name,
            "total_matching": total,
            "returned": len(records_data),
            "records": records_data,
        }, f"Tra cứu {Model._name}: {len(records_data)}/{total} bản ghi"

    def _tool_aggregate_records(self, args):
        Model = self._validate_model(args.get("model_name"))
        domain = self._parse_domain(args.get("domain_json") or args.get("domain"))
        groupby = [g for g in (args.get("groupby") or []) if not _is_secret_field(g.split(":")[0])]
        fields_req = [f for f in (args.get("fields") or []) if f in Model._fields and not _is_secret_field(f)]
        limit = min(max(int(args.get("limit") or 20), 1), 50)

        rows = Model.read_group(domain, fields=fields_req, groupby=groupby, limit=limit, lazy=False)
        cleaned = []
        for row in rows:
            cleaned_row = {}
            for k, v in row.items():
                if k == "__domain":
                    continue
                cleaned_row[k] = _json_safe(v)
            cleaned.append(cleaned_row)
        return {
            "model": Model._name,
            "groups": cleaned,
        }, f"Thống kê {Model._name}: {len(cleaned)} nhóm"

    def _tool_search_knowledge(self, args, collected_refs):
        if "knowledge.article" not in self.env:
            return {"error": "Module Kiến thức (knowledge.article) chưa được cài."}, "Chưa cài Kiến thức"
        Art = self.env["knowledge.article"]
        Art.check_access("read")
        query = (args.get("query") or "").strip()
        limit = min(max(int(args.get("limit") or 8), 1), 20)
        dom = [("active", "=", True), ("is_template", "=", False)]
        if query:
            dom = ["&", *dom, "|", ("name", "ilike", query), ("body", "ilike", query)]
        recs = Art.search(dom, order="write_date desc, id desc", limit=limit)
        items = []
        for r in recs:
            self._add_ref(collected_refs, "knowledge.article", r.id, r.name or f"Bài #{r.id}")
            items.append(
                {
                    "id": r.id,
                    "name": r.name or "Không có tiêu đề",
                    "icon": r.icon or "",
                    "category": r.category,
                    "parent": r.parent_id.name if r.parent_id else False,
                    "snippet": _strip_html(r.body, limit=400),
                }
            )
        return {"articles": items}, f"Tìm Kiến thức '{query}': {len(items)} bài"

    def _tool_read_knowledge_article(self, args, collected_refs):
        if "knowledge.article" not in self.env:
            return {"error": "Module Kiến thức (knowledge.article) chưa được cài."}, "Chưa cài Kiến thức"
        Art = self.env["knowledge.article"]
        Art.check_access("read")
        aid = int(args.get("article_id") or 0)
        rec = Art.browse(aid).exists()
        if not rec:
            return {"error": f"Không tìm thấy bài viết Kiến thức ID {aid}."}, "Không thấy bài viết"
        rec.check_access("read")
        self._add_ref(collected_refs, "knowledge.article", rec.id, rec.name or f"Bài #{rec.id}")
        return {
            "id": rec.id,
            "name": rec.name,
            "category": rec.category,
            "parent": rec.parent_id.name if rec.parent_id else False,
            "children": [{"id": c.id, "name": c.name} for c in rec.child_ids[:20]],
            "content": _strip_html(rec.body, limit=12000),
        }, f"Đọc bài Kiến thức: {rec.name}"
