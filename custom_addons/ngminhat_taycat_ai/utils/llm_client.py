import json
import logging
import requests

_logger = logging.getLogger(__name__)

DEFAULT_ENDPOINTS = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "openai_compatible": "https://openrouter.ai/api/v1",
}

DEFAULT_MODELS = {
    "gemini": "gemini-3.5-flash-lite",
    "openai": "gpt-4o-mini",
    "anthropic": "claude-sonnet-4-5",
    "openai_compatible": "deepseek/deepseek-chat",
}


class LLMClientError(Exception):
    """Raised cleanly when external LLM API request fails or returns an error."""


def _safe_json_error(resp):
    try:
        data = resp.json()
        if isinstance(data, dict):
            err = data.get("error")
            if isinstance(err, dict):
                return err.get("message") or json.dumps(err, ensure_ascii=False)
            if isinstance(err, str):
                return err
            return json.dumps(data, ensure_ascii=False)[:400]
    except Exception:
        pass
    return (resp.text or "")[:400]


def _sanitize_gemini_schema(schema):
    """Strip JSON Schema keys rejected by Gemini functionDeclarations."""
    if not isinstance(schema, dict):
        return schema
    cleaned = {}
    for k, v in schema.items():
        if k in ("additionalProperties", "$schema", "default"):
            continue
        if k == "properties" and isinstance(v, dict):
            cleaned[k] = {pk: _sanitize_gemini_schema(pv) for pk, pv in v.items()}
        elif k == "items" and isinstance(v, dict):
            cleaned[k] = _sanitize_gemini_schema(v)
        elif k == "type" and isinstance(v, str):
            cleaned[k] = v.upper()
        else:
            cleaned[k] = v
    return cleaned


def _build_gemini_generation_config(model, temperature, fast_mode):
    cfg = {
        "temperature": float(temperature),
        "maxOutputTokens": 1600 if fast_mode else 3072,
    }
    low_model = (model or "").lower()
    if fast_mode:
        if "gemini-3" in low_model:
            cfg["thinkingConfig"] = {"thinkingLevel": "MINIMAL", "includeThoughts": False}
        elif "gemini-2.5" in low_model:
            cfg["thinkingConfig"] = {"thinkingBudget": 0}
    return cfg


def list_provider_models(provider, api_key, base_url=""):
    """Fetch currently available model names from Gemini, OpenAI, or compatible endpoints."""
    provider = (provider or "gemini").strip()
    endpoint = (base_url or DEFAULT_ENDPOINTS.get(provider, "")).strip().rstrip("/")
    api_key = (api_key or "").strip()

    if provider == "gemini":
        if not api_key:
            raise LLMClientError("Chưa nhập API Key.")
        try:
            resp = requests.get(f"{endpoint}/models", params={"key": api_key}, timeout=20)
        except requests.RequestException as exc:
            raise LLMClientError(f"Lỗi kết nối Gemini API: {exc}") from exc
        if resp.status_code >= 400:
            raise LLMClientError(f"Gemini API ({resp.status_code}): {_safe_json_error(resp)}")
        models = []
        for m in resp.json().get("models") or []:
            methods = m.get("supportedGenerationMethods") or []
            if "generateContent" in methods:
                name = (m.get("name") or "").replace("models/", "")
                if name:
                    models.append(name)
        return models

    if provider in ("openai", "openai_compatible"):
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        try:
            resp = requests.get(f"{endpoint}/models", headers=headers, timeout=20)
        except requests.RequestException as exc:
            raise LLMClientError(f"Lỗi kết nối API: {exc}") from exc
        if resp.status_code >= 400:
            raise LLMClientError(f"API ({resp.status_code}): {_safe_json_error(resp)}")
        return [m.get("id") for m in (resp.json().get("data") or []) if m.get("id")][:30]

    return ["claude-sonnet-4-5", "claude-3-7-sonnet-latest", "claude-3-5-haiku-latest"]


def run_agent_loop(
    provider,
    api_key,
    model,
    base_url,
    system_prompt,
    history_messages,
    tools,
    tool_executor,
    temperature=0.2,
    max_steps=6,
    fast_mode=True,
):
    """
    Execute multi-turn tool-calling loop with persistent HTTP Keep-Alive session.
    Returns (assistant_text, tool_traces).
    """
    provider = (provider or "gemini").strip()
    model = (model or DEFAULT_MODELS.get(provider, "gemini-3.5-flash-lite")).strip()
    endpoint = (base_url or DEFAULT_ENDPOINTS.get(provider, "")).strip().rstrip("/")
    api_key = (api_key or "").strip()

    if provider != "openai_compatible" and not api_key:
        raise LLMClientError("Chưa cấu hình API Key. Vui lòng vào Cài đặt -> Trợ lý AI để nhập API Key.")
    if not endpoint:
        raise LLMClientError("Chưa cấu hình Base URL cho nhà cung cấp Custom API.")

    with requests.Session() as session:
        if provider == "gemini":
            return _run_gemini_loop(
                session, api_key, model, endpoint, system_prompt, history_messages,
                tools, tool_executor, temperature, max_steps, fast_mode
            )
        if provider == "anthropic":
            return _run_anthropic_loop(
                session, api_key, model, endpoint, system_prompt, history_messages,
                tools, tool_executor, temperature, max_steps, fast_mode
            )
        return _run_openai_loop(
            session, api_key, model, endpoint, system_prompt, history_messages,
            tools, tool_executor, temperature, max_steps, fast_mode
        )


def _run_gemini_loop(session, api_key, model, endpoint, system_prompt, history_messages, tools, tool_executor, temperature, max_steps, fast_mode):
    url = f"{endpoint}/models/{model}:generateContent"
    contents = []
    for msg in history_messages:
        role = "model" if msg["role"] == "assistant" else "user"
        contents.append({"role": role, "parts": [{"text": msg["content"] or ""}]})

    gemini_decls = [
        {
            "name": t["name"],
            "description": t["description"],
            "parameters": _sanitize_gemini_schema(t["parameters"]),
        }
        for t in tools
    ]

    gen_cfg = _build_gemini_generation_config(model, temperature, fast_mode)
    traces = []

    for _step in range(max_steps + 1):
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": dict(gen_cfg),
        }
        if gemini_decls:
            payload["tools"] = [{"functionDeclarations": gemini_decls}]

        try:
            resp = session.post(url, params={"key": api_key}, json=payload, timeout=45)
        except requests.RequestException as exc:
            raise LLMClientError(f"Lỗi kết nối Gemini API: {exc}") from exc

        # Fallback if a specific model alias rejects thinkingConfig
        if resp.status_code == 400 and "thinking" in (resp.text or "").lower() and "thinkingConfig" in gen_cfg:
            gen_cfg.pop("thinkingConfig", None)
            payload["generationConfig"] = dict(gen_cfg)
            resp = session.post(url, params={"key": api_key}, json=payload, timeout=45)

        if resp.status_code >= 400:
            raise LLMClientError(f"Gemini API ({resp.status_code}): {_safe_json_error(resp)}")

        data = resp.json()
        candidates = data.get("candidates") or []
        if not candidates:
            prompt_fb = data.get("promptFeedback") or {}
            raise LLMClientError(f"Gemini không trả về nội dung ({prompt_fb.get('blockReason') or 'empty'}).")

        cand_content = candidates[0].get("content") or {}
        parts = cand_content.get("parts") or []
        contents.append({"role": "model", "parts": parts})

        fn_calls = [p["functionCall"] for p in parts if isinstance(p, dict) and p.get("functionCall")]
        if not fn_calls:
            text_chunks = [p.get("text", "") for p in parts if isinstance(p, dict) and p.get("text") and not p.get("thought")]
            if not text_chunks:
                text_chunks = [p.get("text", "") for p in parts if isinstance(p, dict) and p.get("text")]
            return "\n".join(text_chunks).strip() or "Không có nội dung phản hồi.", traces

        fn_response_parts = []
        for fc in fn_calls:
            fname = fc.get("name", "")
            fargs = fc.get("args") or {}
            result, summary = tool_executor(fname, fargs)
            traces.append({"tool": fname, "args": fargs, "summary": summary})
            fn_response_parts.append(
                {
                    "functionResponse": {
                        "name": fname,
                        "response": {"result": result},
                    }
                }
            )
        contents.append({"role": "user", "parts": fn_response_parts})

    return "Đã đạt giới hạn bước tra cứu cho câu hỏi này. Vui lòng hỏi thu hẹp phạm vi hơn.", traces


def _run_openai_loop(session, api_key, model, endpoint, system_prompt, history_messages, tools, tool_executor, temperature, max_steps, fast_mode):
    url = f"{endpoint}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    messages = [{"role": "system", "content": system_prompt}]
    for msg in history_messages:
        messages.append({"role": msg["role"], "content": msg["content"] or ""})

    oa_tools = [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["parameters"],
            },
        }
        for t in tools
    ]

    traces = []
    use_tools = bool(oa_tools)
    for _step in range(max_steps + 1):
        payload = {
            "model": model,
            "messages": messages,
            "temperature": float(temperature),
            "max_tokens": 1600 if fast_mode else 3072,
        }
        if use_tools:
            payload["tools"] = oa_tools
            payload["tool_choice"] = "auto"

        try:
            resp = session.post(url, headers=headers, json=payload, timeout=45)
        except requests.RequestException as exc:
            raise LLMClientError(f"Lỗi kết nối API ({endpoint}): {exc}") from exc

        if resp.status_code == 400 and use_tools and "tool" in (resp.text or "").lower():
            use_tools = False
            payload.pop("tools", None)
            payload.pop("tool_choice", None)
            resp = session.post(url, headers=headers, json=payload, timeout=45)

        if resp.status_code >= 400:
            raise LLMClientError(f"API ({resp.status_code}): {_safe_json_error(resp)}")

        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            raise LLMClientError("API không trả về choices.")

        message = choices[0].get("message") or {}
        tool_calls = message.get("tool_calls") or []
        messages.append(message)

        if not tool_calls:
            return (message.get("content") or "").strip() or "Không có nội dung phản hồi.", traces

        for tc in tool_calls:
            fn = tc.get("function") or {}
            fname = fn.get("name", "")
            raw_args = fn.get("arguments") or "{}"
            try:
                fargs = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except Exception:
                fargs = {}
            result, summary = tool_executor(fname, fargs)
            traces.append({"tool": fname, "args": fargs, "summary": summary})
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.get("id") or fname,
                    "content": json.dumps(result, ensure_ascii=False, default=str),
                }
            )

    return "Đã đạt giới hạn bước tra cứu cho câu hỏi này. Vui lòng hỏi cụ thể hơn.", traces


def _run_anthropic_loop(session, api_key, model, endpoint, system_prompt, history_messages, tools, tool_executor, temperature, max_steps, fast_mode):
    url = f"{endpoint}/messages"
    headers = {
        "Content-Type": "application/json",
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
    }

    messages = [{"role": m["role"], "content": m["content"] or ""} for m in history_messages]
    ant_tools = [
        {
            "name": t["name"],
            "description": t["description"],
            "input_schema": t["parameters"],
        }
        for t in tools
    ]

    traces = []
    for _step in range(max_steps + 1):
        payload = {
            "model": model,
            "system": system_prompt,
            "messages": messages,
            "max_tokens": 1600 if fast_mode else 3072,
            "temperature": float(temperature),
        }
        if ant_tools:
            payload["tools"] = ant_tools

        try:
            resp = session.post(url, headers=headers, json=payload, timeout=45)
        except requests.RequestException as exc:
            raise LLMClientError(f"Lỗi kết nối Claude API: {exc}") from exc

        if resp.status_code >= 400:
            raise LLMClientError(f"Anthropic API ({resp.status_code}): {_safe_json_error(resp)}")

        data = resp.json()
        content_blocks = data.get("content") or []
        messages.append({"role": "assistant", "content": content_blocks})

        tool_uses = [b for b in content_blocks if isinstance(b, dict) and b.get("type") == "tool_use"]
        if not tool_uses:
            texts = [b.get("text", "") for b in content_blocks if isinstance(b, dict) and b.get("type") == "text"]
            return "\n".join(texts).strip() or "Không có nội dung phản hồi.", traces

        tool_results = []
        for tu in tool_uses:
            fname = tu.get("name", "")
            fargs = tu.get("input") or {}
            result, summary = tool_executor(fname, fargs)
            traces.append({"tool": fname, "args": fargs, "summary": summary})
            tool_results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": tu.get("id"),
                    "content": json.dumps(result, ensure_ascii=False, default=str),
                }
            )
        messages.append({"role": "user", "content": tool_results})

    return "Đã đạt giới hạn bước tra cứu cho câu hỏi này.", traces
