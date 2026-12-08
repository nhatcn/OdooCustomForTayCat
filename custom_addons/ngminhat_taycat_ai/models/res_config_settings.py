from odoo import api, fields, models, _
from odoo.exceptions import UserError

from ..utils.llm_client import DEFAULT_ENDPOINTS, DEFAULT_MODELS, LLMClientError, run_agent_loop


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    ai_provider = fields.Selection(
        [
            ("gemini", "Google Gemini (AI Studio)"),
            ("openai", "OpenAI (ChatGPT)"),
            ("anthropic", "Anthropic (Claude)"),
            ("openai_compatible", "OpenAI-Compatible (OpenRouter / DeepSeek / Groq / Ollama)"),
        ],
        string="Nhà cung cấp AI",
        default="gemini",
        config_parameter="ngminhat_taycat_ai.provider",
    )
    ai_api_key = fields.Char(
        string="API Key",
        config_parameter="ngminhat_taycat_ai.api_key",
    )
    ai_model = fields.Char(
        string="Tên Model",
        default="gemini-2.5-flash",
        config_parameter="ngminhat_taycat_ai.model",
    )
    ai_base_url = fields.Char(
        string="Base URL (tùy chọn)",
        config_parameter="ngminhat_taycat_ai.base_url",
    )
    ai_temperature = fields.Float(
        string="Độ sáng tạo (Temperature)",
        default=0.2,
        config_parameter="ngminhat_taycat_ai.temperature",
    )
    ai_max_tool_steps = fields.Integer(
        string="Số bước tra cứu tối đa",
        default=8,
        config_parameter="ngminhat_taycat_ai.max_tool_steps",
    )
    ai_system_prompt_extra = fields.Char(
        string="Ghi chú riêng cho AI công ty",
        config_parameter="ngminhat_taycat_ai.system_prompt_extra",
    )

    @api.onchange("ai_provider")
    def _onchange_ai_provider(self):
        if self.ai_provider:
            if not self.ai_model or self.ai_model in DEFAULT_MODELS.values():
                self.ai_model = DEFAULT_MODELS.get(self.ai_provider, "gemini-2.5-flash")
            if self.ai_provider != "openai_compatible" and self.ai_base_url in DEFAULT_ENDPOINTS.values():
                self.ai_base_url = ""

    def action_test_ai_connection(self):
        self.ensure_one()
        self.execute()
        provider = self.ai_provider or "gemini"
        model = self.ai_model or DEFAULT_MODELS.get(provider)
        try:
            reply, _traces = run_agent_loop(
                provider=provider,
                api_key=self.ai_api_key,
                model=model,
                base_url=self.ai_base_url,
                system_prompt="You are a concise connection check assistant.",
                history_messages=[{"role": "user", "content": "Trả lời ngắn gọn: Kết nối API thành công!"}],
                tools=[],
                tool_executor=lambda _n, _a: ({}, ""),
                temperature=0.0,
                max_steps=1,
            )
        except LLMClientError as exc:
            raise UserError(_("Kiểm tra kết nối thất bại:\n%s") % exc) from exc

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Kết nối Trợ lý AI thành công!"),
                "message": f"[{provider} / {model}] {reply[:180]}",
                "type": "success",
                "sticky": False,
            },
        }
