import json
import time

from odoo import api, fields, models, _

from ..utils.llm_client import DEFAULT_MODELS, LLMClientError, run_agent_loop

SYSTEM_PROMPT_BASE = """Bạn là **Trợ lý AI Tây Cát** bên trong Odoo 18 (Công ty TNHH Tây Cát).

Quy tắc:
1. Trả lời tiếng Việt ngắn gọn, rõ ràng, ưu tiên bảng Markdown hoặc gạch đầu dòng.
2. Mọi số liệu PHẢI tra từ tool (chỉ đọc theo quyền user), không tự bịa.
3. Gọi thẳng tool ở lượt đầu (có thể gọi song song nhiều tool cùng lúc). Dùng tham số `query` trong `search_records` khi tìm theo tên có dấu cách (VD: `query="khóm đòn"`). KHÔNG gọi `list_models`/`describe_model` cho các model phổ biến bên dưới.

Model phổ biến trong hệ thống:
- `sale.order`: Đơn bán (`name`, `order_type`='odoo'|'tiktok'|'shopee', `partner_id`, `state`='draft'|'sent'|'sale'|'cancel', `date_order`, `amount_total`, `tiktok_order_status`, `shopee_status`)
- `sale.order.line`: Chi tiết đơn (`order_id`, `product_id`, `product_uom_qty`, `price_subtotal`)
- `product.template` / `product.product`: Sản phẩm (`name`, `default_code`, `list_price`, `qty_available`, `virtual_available`, `categ_id`, `uom_id`)
- `stock.quant`: Tồn kho (`product_id`, `location_id`, `quantity`, `reserved_quantity`, `lot_id`)
- `stock.picking`: Phiếu nhập/xuất (`name`, `picking_type_id`, `partner_id`, `state`, `scheduled_date`)
- `mrp.production`: Lệnh sản xuất (`name`, `product_id`, `product_qty`, `state`, `date_start`)
- `purchase.order`: Đơn mua (`name`, `partner_id`, `state`, `amount_total`, `date_order`)
- `account.move`: Hóa đơn (`name`, `move_type`, `partner_id`, `state`, `amount_total`, `amount_residual`)
- `res.partner`: Khách hàng/NCC (`name`, `phone`, `email`, `city`)
- `knowledge.article`: Bài viết Kiến thức (dùng `search_knowledge` / `read_knowledge_article`)
- `tiktok.shop`, `shopee.shop`: Cấu hình shop TMĐT"""


class NgminhatTaycatAiConversation(models.Model):
    _name = "ngminhat.taycat.ai.conversation"
    _description = "Tay Cat AI Conversation"
    _order = "is_pinned desc, last_message_at desc, id desc"

    name = fields.Char("Tiêu đề", default="Cuộc trò chuyện mới", required=True)
    user_id = fields.Many2one(
        "res.users",
        string="Người dùng",
        default=lambda self: self.env.user,
        required=True,
        ondelete="cascade",
        index=True,
    )
    company_id = fields.Many2one(
        "res.company",
        string="Công ty",
        default=lambda self: self.env.company,
        required=True,
    )
    context_model = fields.Char("Model ngữ cảnh")
    context_res_id = fields.Integer("ID ngữ cảnh")
    context_label = fields.Char("Tên ngữ cảnh")
    is_pinned = fields.Boolean("Ghim", default=False)
    last_message_at = fields.Datetime("Tin nhắn cuối", default=fields.Datetime.now)
    message_ids = fields.One2many(
        "ngminhat.taycat.ai.message",
        "conversation_id",
        string="Tin nhắn",
    )

    def _serialize_message(self, msg):
        try:
            traces = json.loads(msg.tool_trace or "[]")
        except Exception:
            traces = []
        try:
            refs = json.loads(msg.record_refs or "[]")
        except Exception:
            refs = []
        return {
            "id": msg.id,
            "role": msg.role,
            "content": msg.content or "",
            "tool_trace": traces,
            "record_refs": refs,
            "provider": msg.provider or "",
            "model_name": msg.model_name or "",
            "latency_ms": msg.latency_ms or 0,
            "error_message": msg.error_message or "",
            "create_date": fields.Datetime.to_string(msg.create_date) if msg.create_date else "",
        }

    def _serialize_conversation(self, include_messages=False):
        self.ensure_one()
        res = {
            "id": self.id,
            "name": self.name or "Cuộc trò chuyện mới",
            "is_pinned": bool(self.is_pinned),
            "context_model": self.context_model or "",
            "context_res_id": self.context_res_id or 0,
            "context_label": self.context_label or "",
            "last_message_at": fields.Datetime.to_string(self.last_message_at) if self.last_message_at else "",
            "message_count": len(self.message_ids),
        }
        if include_messages:
            res["messages"] = [self._serialize_message(m) for m in self.message_ids]
        return res

    @api.model
    def get_quick_status(self):
        icp = self.env["ir.config_parameter"].sudo()
        provider = icp.get_param("ngminhat_taycat_ai.provider", "gemini")
        api_key = (icp.get_param("ngminhat_taycat_ai.api_key", "") or "").strip()
        model = icp.get_param("ngminhat_taycat_ai.model") or DEFAULT_MODELS.get(provider, "gemini-3.5-flash-lite")
        fast_mode_raw = str(icp.get_param("ngminhat_taycat_ai.fast_mode", "True")).lower()
        return {
            "configured": bool(api_key or provider == "openai_compatible"),
            "provider": provider,
            "model": model,
            "fast_mode": fast_mode_raw in ("1", "true", "yes"),
            "is_system": self.env.user.has_group("base.group_system"),
            "user_name": self.env.user.name,
            "company_name": self.env.company.name,
        }

    @api.model
    def get_sidebar_conversations(self, limit=40):
        convs = self.search([("user_id", "=", self.env.uid)], limit=limit)
        return [c._serialize_conversation(include_messages=False) for c in convs]

    def get_conversation_detail(self):
        self.ensure_one()
        return self._serialize_conversation(include_messages=True)

    @api.model
    def create_new_conversation(self, title=False, context_model=False, context_res_id=False, context_label=False):
        conv = self.create(
            {
                "name": title or "Cuộc trò chuyện mới",
                "user_id": self.env.uid,
                "company_id": self.env.company.id,
                "context_model": context_model or False,
                "context_res_id": int(context_res_id or 0),
                "context_label": context_label or False,
            }
        )
        return conv._serialize_conversation(include_messages=True)

    def action_toggle_pin(self):
        self.ensure_one()
        self.is_pinned = not self.is_pinned
        return {"is_pinned": self.is_pinned}

    def action_rename(self, new_name):
        self.ensure_one()
        clean = (new_name or "").strip()
        if clean:
            self.name = clean[:120]
        return {"name": self.name}

    @api.model
    def resolve_active_record_label(self, model_name, res_id):
        """Return safe display_name for the user's open screen context pill."""
        if not model_name or model_name not in self.env:
            return ""
        try:
            Model = self.env[model_name]
            Model.check_access("read")
            if res_id:
                rec = Model.browse(int(res_id)).exists()
                if rec:
                    return f"{Model._description}: {rec.display_name}"
            return str(Model._description or model_name)
        except Exception:
            return ""

    def send_user_message(self, prompt, context_model=False, context_res_id=False, context_label=False, fast_mode=None):
        """Append user prompt, run external AI + read-only tool loop, persist & return updated thread."""
        self.ensure_one()
        text = (prompt or "").strip()
        if not text:
            return self._serialize_conversation(include_messages=True)

        Msg = self.env["ngminhat.taycat.ai.message"]
        Msg.create(
            {
                "conversation_id": self.id,
                "role": "user",
                "content": text,
            }
        )

        # Auto-title new conversations from first user message
        if self.name == "Cuộc trò chuyện mới" or not self.name:
            self.name = (text[:64] + ("..." if len(text) > 64 else ""))

        if context_model:
            self.context_model = context_model
            self.context_res_id = int(context_res_id or 0)
            self.context_label = context_label or self.resolve_active_record_label(context_model, context_res_id)

        icp = self.env["ir.config_parameter"].sudo()
        provider = icp.get_param("ngminhat_taycat_ai.provider", "gemini")
        api_key = icp.get_param("ngminhat_taycat_ai.api_key", "")
        model_name = icp.get_param("ngminhat_taycat_ai.model") or DEFAULT_MODELS.get(provider, "gemini-3.5-flash-lite")
        base_url = icp.get_param("ngminhat_taycat_ai.base_url", "")
        temperature = float(icp.get_param("ngminhat_taycat_ai.temperature", 0.2) or 0.2)
        if fast_mode is None:
            fast_mode = str(icp.get_param("ngminhat_taycat_ai.fast_mode", "True")).lower() in ("1", "true", "yes")
        else:
            fast_mode = bool(fast_mode)
        default_steps = 5 if fast_mode else 8
        max_steps = int(icp.get_param("ngminhat_taycat_ai.max_tool_steps", default_steps) or default_steps)
        if fast_mode:
            max_steps = min(max_steps, 5)
        extra_prompt = (icp.get_param("ngminhat_taycat_ai.system_prompt_extra", "") or "").strip()

        Engine = self.env["ngminhat.taycat.ai.engine"]
        collected_refs = []
        context_info = {"model": context_model or self.context_model, "res_id": context_res_id or self.context_res_id}

        system_prompt = SYSTEM_PROMPT_BASE
        if extra_prompt:
            system_prompt += f"\n\nGhi chú riêng:\n{extra_prompt}"
        system_prompt += f"\nUser: {self.env.user.name} | Công ty: {self.env.company.name}"
        if context_info.get("model"):
            # Pre-attach active screen context so LLM doesn't spend a round-trip calling get_current_context
            ctx_payload, _ = Engine.execute_tool("get_current_context", {}, context_info=context_info, collected_refs=collected_refs)
            system_prompt += f"\nNgữ cảnh màn hình đang mở: {json.dumps(ctx_payload, ensure_ascii=False, default=str)[:1500]}"

        # Keep recent 8 messages to keep prompt compact and fast
        recent_msgs = self.message_ids[-8:]
        history = [{"role": m.role, "content": m.content} for m in recent_msgs]
        tools = Engine.get_tool_definitions()

        t0 = time.monotonic()
        traces = []
        err_msg = ""
        try:
            reply_text, traces = run_agent_loop(
                provider=provider,
                api_key=api_key,
                model=model_name,
                base_url=base_url,
                system_prompt=system_prompt,
                history_messages=history,
                tools=tools,
                tool_executor=lambda fname, fargs: Engine.execute_tool(
                    fname, fargs, context_info=context_info, collected_refs=collected_refs
                ),
                temperature=temperature,
                max_steps=max_steps,
                fast_mode=fast_mode,
            )
        except LLMClientError as exc:
            err_msg = str(exc)
            reply_text = f"⚠️ **Không thể kết nối API AI**: {err_msg}"
        except Exception as exc:
            err_msg = str(exc)
            reply_text = f"⚠️ **Đã xảy ra lỗi khi xử lý**: {err_msg}"

        latency_ms = int((time.monotonic() - t0) * 1000)

        Msg.create(
            {
                "conversation_id": self.id,
                "role": "assistant",
                "content": reply_text,
                "tool_trace": json.dumps(traces, ensure_ascii=False, default=str),
                "record_refs": json.dumps(collected_refs, ensure_ascii=False, default=str),
                "provider": provider,
                "model_name": model_name,
                "latency_ms": latency_ms,
                "error_message": err_msg[:300] if err_msg else False,
            }
        )
        self.last_message_at = fields.Datetime.now()
        self.invalidate_recordset(["message_ids"])
        return self._serialize_conversation(include_messages=True)


class NgminhatTaycatAiMessage(models.Model):
    _name = "ngminhat.taycat.ai.message"
    _description = "Tay Cat AI Message"
    _order = "id asc"

    conversation_id = fields.Many2one(
        "ngminhat.taycat.ai.conversation",
        string="Cuộc trò chuyện",
        required=True,
        ondelete="cascade",
        index=True,
    )
    role = fields.Selection(
        [("user", "Người dùng"), ("assistant", "Trợ lý AI")],
        string="Vai trò",
        required=True,
    )
    content = fields.Text("Nội dung")
    tool_trace = fields.Text("Chi tiết tra cứu (JSON)")
    record_refs = fields.Text("Liên kết bản ghi (JSON)")
    provider = fields.Char("Provider")
    model_name = fields.Char("Model")
    latency_ms = fields.Integer("Thời gian phản hồi (ms)")
    error_message = fields.Char("Lỗi")
