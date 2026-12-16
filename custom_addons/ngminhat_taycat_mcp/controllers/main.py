import json
import logging
import time
import uuid

from odoo import http
from odoo.exceptions import AccessError
from odoo.http import request

_logger = logging.getLogger(__name__)

_SUPPORTED_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
_DEFAULT_PROTOCOL = "2025-03-26"


def _cors_headers(session_id=None, extra=None):
    headers = {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "POST, GET, OPTIONS",
        "Access-Control-Allow-Headers": (
            "Content-Type, Authorization, Accept, Mcp-Session-Id, MCP-Protocol-Version, X-MCP-Token"
        ),
        "Access-Control-Expose-Headers": "Mcp-Session-Id, MCP-Protocol-Version",
    }
    if session_id:
        headers["Mcp-Session-Id"] = session_id
    if extra:
        headers.update(extra)
    return headers


def _jsonrpc_response(req_id, result=None, error=None):
    payload = {"jsonrpc": "2.0", "id": req_id}
    if error is not None:
        payload["error"] = error
    else:
        payload["result"] = result if result is not None else {}
    return payload


def _extract_bearer_token(httprequest):
    auth = (httprequest.headers.get("Authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    alt = (httprequest.headers.get("X-MCP-Token") or "").strip()
    return alt


def _client_ip(httprequest):
    fwd = (httprequest.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
    return fwd or (httprequest.remote_addr or "")


class NgminhatTaycatMcpController(http.Controller):
    @http.route(
        "/ngminhat_taycat_mcp/health",
        type="http",
        auth="none",
        methods=["GET"],
        csrf=False,
        website=False,
    )
    def mcp_health(self, **kwargs):
        return request.make_json_response(
            {
                "ok": True,
                "service": "ngminhat_taycat_mcp",
                "protocolVersion": _DEFAULT_PROTOCOL,
            },
            headers=_cors_headers(),
        )

    @http.route(
        "/ngminhat_taycat_mcp/mcp",
        type="http",
        auth="public",
        methods=["POST", "GET", "OPTIONS"],
        csrf=False,
        website=False,
    )
    def mcp_endpoint(self, **kwargs):
        httpreq = request.httprequest
        session_id = (httpreq.headers.get("Mcp-Session-Id") or "").strip() or uuid.uuid4().hex

        if httpreq.method == "OPTIONS":
            return request.make_response("", status=204, headers=_cors_headers(session_id))

        if httpreq.method == "GET":
            return request.make_json_response(
                {"error": "Method Not Allowed. Send MCP JSON-RPC requests via HTTP POST."},
                status=405,
                headers=_cors_headers(session_id, {"Allow": "POST, OPTIONS"}),
            )

        raw_token = _extract_bearer_token(httpreq)
        token, err_code, err_msg = request.env["ngminhat.taycat.mcp.token"].authenticate_bearer(raw_token)
        if not token:
            status = 429 if err_code == "rate_limited" else 401
            extra = {"Retry-After": "60"} if status == 429 else {"WWW-Authenticate": 'Bearer realm="taycat-mcp"'}
            rpc_code = -32002 if status == 429 else -32001
            return request.make_json_response(
                _jsonrpc_response(None, error={"code": rpc_code, "message": err_msg or "Unauthorized"}),
                status=status,
                headers=_cors_headers(session_id, extra),
            )

        raw_body = httpreq.get_data(as_text=True) or ""
        try:
            body = json.loads(raw_body)
        except Exception:
            return request.make_json_response(
                _jsonrpc_response(None, error={"code": -32700, "message": "Parse error: invalid JSON"}),
                status=400,
                headers=_cors_headers(session_id),
            )

        client_ip = _client_ip(httpreq)
        if isinstance(body, list):
            if not body:
                return request.make_json_response(
                    _jsonrpc_response(None, error={"code": -32600, "message": "Invalid Request: empty batch"}),
                    status=400,
                    headers=_cors_headers(session_id),
                )
            responses = []
            for item in body:
                resp = self._handle_rpc_item(item, token, client_ip)
                if resp is not None:
                    responses.append(resp)
            if not responses:
                return request.make_response("", status=202, headers=_cors_headers(session_id))
            return request.make_json_response(responses, headers=_cors_headers(session_id))

        if not isinstance(body, dict):
            return request.make_json_response(
                _jsonrpc_response(None, error={"code": -32600, "message": "Invalid Request"}),
                status=400,
                headers=_cors_headers(session_id),
            )

        resp = self._handle_rpc_item(body, token, client_ip)
        if resp is None:
            return request.make_response("", status=202, headers=_cors_headers(session_id))
        return request.make_json_response(resp, headers=_cors_headers(session_id))

    def _handle_rpc_item(self, item, token, client_ip):
        if not isinstance(item, dict):
            return _jsonrpc_response(None, error={"code": -32600, "message": "Invalid Request object"})

        req_id = item.get("id")
        method = item.get("method")
        params = item.get("params") or {}
        has_id = "id" in item and req_id is not None

        if not method or not isinstance(method, str):
            return _jsonrpc_response(req_id, error={"code": -32600, "message": "Invalid Request: missing method"})

        # Notifications do not expect a JSON-RPC response body
        if method.startswith("notifications/") or not has_id:
            return None

        if method == "initialize":
            client_proto = params.get("protocolVersion") if isinstance(params, dict) else None
            negotiated = client_proto if client_proto in _SUPPORTED_PROTOCOLS else _DEFAULT_PROTOCOL
            return _jsonrpc_response(
                req_id,
                result={
                    "protocolVersion": negotiated,
                    "capabilities": {
                        "tools": {"listChanged": False},
                        "resources": {"listChanged": False},
                        "prompts": {"listChanged": False},
                    },
                    "serverInfo": {
                        "name": "ngminhat-taycat-odoo-mcp",
                        "title": "Odoo 18 Tây Cát MCP Server",
                        "version": "1.0.0",
                    },
                    "instructions": (
                        "Server MCP chỉ đọc (Read-only) kết nối trực tiếp vào Odoo 18 Tây Cát theo quyền của User gắn với Token. "
                        "Luôn gọi list_models và describe_model trước khi viết domain cho search_records hoặc aggregate_records. "
                        "Trên sale.order, kênh bán được phân loại bằng order_type ('odoo', 'tiktok', 'shopee'). "
                        "Dùng search_knowledge và read_knowledge_article để tra cứu tài liệu nội bộ Tây Cát."
                    ),
                },
            )

        if method == "ping":
            return _jsonrpc_response(req_id, result={})

        if method == "tools/list":
            tools = token.get_allowed_tools()
            return _jsonrpc_response(
                req_id,
                result={"tools": [t.to_mcp_schema() for t in tools]},
            )

        if method == "tools/call":
            return self._handle_tool_call(req_id, params, token, client_ip)

        if method == "resources/list":
            return self._handle_resources_list(req_id, token)

        if method == "resources/read":
            return self._handle_resources_read(req_id, params, token, client_ip)

        if method == "prompts/list":
            return _jsonrpc_response(req_id, result={"prompts": []})

        return _jsonrpc_response(
            req_id,
            error={"code": -32601, "message": f"Method not found: {method}"},
        )

    def _handle_tool_call(self, req_id, params, token, client_ip):
        if not isinstance(params, dict):
            return _jsonrpc_response(req_id, error={"code": -32602, "message": "Invalid params"})

        tool_name = (params.get("name") or "").strip()
        arguments = params.get("arguments") or {}
        if not tool_name:
            return _jsonrpc_response(req_id, error={"code": -32602, "message": "Missing tool name"})
        if not isinstance(arguments, dict):
            return _jsonrpc_response(req_id, error={"code": -32602, "message": "Tool arguments must be an object"})

        allowed_names = set(token.get_allowed_tools().mapped("name"))
        if tool_name not in allowed_names:
            request.env["ngminhat.taycat.mcp.log"].record_call(
                token=token,
                method="tools/call",
                tool_name=tool_name,
                arguments=arguments,
                status="denied",
                summary="Tool disabled or not permitted for this token",
                error_message=f"Tool '{tool_name}' is not allowed for token '{token.name}'.",
                client_ip=client_ip,
            )
            return _jsonrpc_response(
                req_id,
                result={
                    "content": [{"type": "text", "text": json.dumps({"error": f"Tool '{tool_name}' is disabled or not permitted."}, ensure_ascii=False)}],
                    "isError": True,
                },
            )

        t0 = time.perf_counter()
        Engine = request.env["ngminhat.taycat.ai.engine"].with_user(token.user_id)
        try:
            with request.env.cr.savepoint():
                result_data, summary = Engine.execute_tool(
                    tool_name,
                    arguments,
                    context_info={"channel": "mcp", "token_name": token.name, "user": token.user_id.login},
                )
        except AccessError as exc:
            ms = int((time.perf_counter() - t0) * 1000)
            msg = str(exc)
            request.env["ngminhat.taycat.mcp.log"].record_call(
                token=token,
                method="tools/call",
                tool_name=tool_name,
                arguments=arguments,
                status="denied",
                duration_ms=ms,
                summary="AccessError",
                error_message=msg,
                client_ip=client_ip,
            )
            return _jsonrpc_response(
                req_id,
                result={
                    "content": [{"type": "text", "text": json.dumps({"error": msg}, ensure_ascii=False)}],
                    "isError": True,
                },
            )
        except Exception as exc:
            ms = int((time.perf_counter() - t0) * 1000)
            _logger.exception("MCP tool '%s' failed for token %s", tool_name, token.name)
            msg = str(exc)
            request.env["ngminhat.taycat.mcp.log"].record_call(
                token=token,
                method="tools/call",
                tool_name=tool_name,
                arguments=arguments,
                status="error",
                duration_ms=ms,
                summary="Execution error",
                error_message=msg,
                client_ip=client_ip,
            )
            return _jsonrpc_response(
                req_id,
                result={
                    "content": [{"type": "text", "text": json.dumps({"error": msg}, ensure_ascii=False)}],
                    "isError": True,
                },
            )

        ms = int((time.perf_counter() - t0) * 1000)
        has_err = isinstance(result_data, dict) and bool(result_data.get("error"))
        request.env.cr.execute(
            """
            UPDATE ngminhat_taycat_mcp_token
               SET last_used_at = NOW(),
                   call_count = COALESCE(call_count, 0) + 1
             WHERE id = %s
            """,
            (token.id,),
        )
        request.env["ngminhat.taycat.mcp.log"].record_call(
            token=token,
            method="tools/call",
            tool_name=tool_name,
            arguments=arguments,
            status="error" if has_err else "ok",
            duration_ms=ms,
            summary=summary or "",
            error_message=result_data.get("error", "") if has_err else "",
            client_ip=client_ip,
        )
        return _jsonrpc_response(
            req_id,
            result={
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(result_data, ensure_ascii=False, indent=2),
                    }
                ],
                "isError": has_err,
            },
        )

    def _handle_resources_list(self, req_id, token):
        resources = [
            {
                "uri": "odoo://taycat/business-snapshot",
                "name": "Tay Cat Odoo Business Snapshot",
                "description": "Tổng quan số liệu hiện tại trên Odoo (Đơn hàng, TikTok, Shopee, Kho, Sản xuất, Kiến thức).",
                "mimeType": "application/json",
            }
        ]
        if "knowledge.article" in request.env:
            try:
                Art = request.env["knowledge.article"].with_user(token.user_id)
                Art.check_access("read")
                articles = Art.search([("active", "=", True), ("is_template", "=", False)], order="write_date desc, id desc", limit=20)
                for a in articles:
                    resources.append(
                        {
                            "uri": f"odoo://taycat/knowledge/{a.id}",
                            "name": a.name or f"Article #{a.id}",
                            "description": f"Bài viết Kiến thức ({a.category or 'workspace'})",
                            "mimeType": "text/plain",
                        }
                    )
            except Exception:
                pass
        return _jsonrpc_response(req_id, result={"resources": resources})

    def _handle_resources_read(self, req_id, params, token, client_ip):
        uri = (params.get("uri") or "").strip() if isinstance(params, dict) else ""
        if not uri:
            return _jsonrpc_response(req_id, error={"code": -32602, "message": "Missing resource uri"})
        t0 = time.perf_counter()
        Engine = request.env["ngminhat.taycat.ai.engine"].with_user(token.user_id)
        if uri == "odoo://taycat/business-snapshot":
            data, summary = Engine.execute_tool("get_business_snapshot", {})
            ms = int((time.perf_counter() - t0) * 1000)
            request.env["ngminhat.taycat.mcp.log"].record_call(
                token=token,
                method="resources/read",
                tool_name="business-snapshot",
                arguments={"uri": uri},
                status="ok",
                duration_ms=ms,
                summary=summary,
                client_ip=client_ip,
            )
            return _jsonrpc_response(
                req_id,
                result={
                    "contents": [
                        {
                            "uri": uri,
                            "mimeType": "application/json",
                            "text": json.dumps(data, ensure_ascii=False, indent=2),
                        }
                    ]
                },
            )
        if uri.startswith("odoo://taycat/knowledge/"):
            aid_str = uri.rsplit("/", 1)[-1]
            if not aid_str.isdigit():
                return _jsonrpc_response(req_id, error={"code": -32602, "message": "Invalid knowledge article URI"})
            data, summary = Engine.execute_tool("read_knowledge_article", {"article_id": int(aid_str)})
            ms = int((time.perf_counter() - t0) * 1000)
            if isinstance(data, dict) and data.get("error"):
                return _jsonrpc_response(req_id, error={"code": -32004, "message": data["error"]})
            request.env["ngminhat.taycat.mcp.log"].record_call(
                token=token,
                method="resources/read",
                tool_name="read_knowledge_article",
                arguments={"uri": uri},
                status="ok",
                duration_ms=ms,
                summary=summary,
                client_ip=client_ip,
            )
            title = data.get("name") or ""
            body = data.get("content") or ""
            return _jsonrpc_response(
                req_id,
                result={
                    "contents": [
                        {
                            "uri": uri,
                            "mimeType": "text/plain",
                            "text": f"# {title}\n\n{body}".strip(),
                        }
                    ]
                },
            )
        return _jsonrpc_response(req_id, error={"code": -32602, "message": f"Unknown resource URI: {uri}"})
