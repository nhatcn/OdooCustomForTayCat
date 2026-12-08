import html
import os
import re

from odoo import http, _
from odoo.http import content_disposition, request
from odoo.tools.misc import file_open

_TAG_RE = re.compile(r"<[^>]+>")


def _html_to_markdown(title, body_html):
    """Convert article HTML body into readable Markdown text for clean offline export."""
    text = body_html or ""
    replacements = [
        (r"<h1[^>]*>(.*?)</h1>", r"\n# \1\n"),
        (r"<h2[^>]*>(.*?)</h2>", r"\n## \1\n"),
        (r"<h3[^>]*>(.*?)</h3>", r"\n### \1\n"),
        (r"<h4[^>]*>(.*?)</h4>", r"\n#### \1\n"),
        (r"<li[^>]*>(.*?)</li>", r"\n- \1"),
        (r"<tr[^>]*>(.*?)</tr>", r"\n| \1 |"),
        (r"<t[hd][^>]*>(.*?)</t[hd]>", r" \1 |"),
        (r"<br\s*/?>", "\n"),
        (r"</p>|</div>", "\n\n"),
        (r"<hr[^>]*>", "\n---\n"),
    ]
    for pattern, repl in replacements:
        text = re.sub(pattern, repl, text, flags=re.IGNORECASE | re.DOTALL)
    text = _TAG_RE.sub("", text)
    text = html.unescape(text)
    lines = [line.rstrip() for line in text.splitlines()]
    cleaned = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return f"# {title or _('Untitled')}\n\n{cleaned}\n"


class NgminhatKnowledgeController(http.Controller):
    @http.route(
        "/knowledge/static/src/img/<string:filename>",
        type="http",
        auth="public",
        readonly=True,
    )
    def legacy_knowledge_cover_asset(self, filename):
        """Serve bundled cover images at legacy /knowledge/static/src/img/ URLs."""
        safe_name = os.path.basename(filename or "")
        if not safe_name or not re.match(r"^[A-Za-z0-9_.-]+$", safe_name):
            return request.not_found()
        rel_path = f"ngminhat_knowledge/static/src/img/{safe_name}"
        try:
            with file_open(rel_path, "rb") as fp:
                data = fp.read()
        except FileNotFoundError:
            return request.not_found()
        ctype = "image/jpeg" if safe_name.lower().endswith((".jpg", ".jpeg")) else "image/png"
        return request.make_response(
            data,
            headers=[
                ("Content-Type", ctype),
                ("Cache-Control", "public, max-age=86400"),
            ],
        )

    @http.route("/knowledge/static/src/demo/Onboarding.pdf", type="http", auth="user")
    def legacy_onboarding_placeholder(self):
        """Redirect legacy demo PDF links gracefully instead of returning 404."""
        return request.redirect("/odoo/knowledge.article")

    @http.route("/ngminhat_knowledge/export/<int:article_id>", type="http", auth="user")
    def export_article(self, article_id, fmt="md", **kwargs):
        """Download an accessible Knowledge article as Markdown or HTML."""
        article = request.env["knowledge.article"].browse(article_id)
        if not article.exists():
            return request.not_found()
        article.check_access("read")

        slug = re.sub(r"[^A-Za-z0-9_-]+", "_", (article.name or "article")).strip("_") or f"article_{article.id}"
        if fmt == "html":
            doc = (
                "<!DOCTYPE html><html><head><meta charset='utf-8'>"
                f"<title>{html.escape(article.name or 'Untitled')}</title>"
                "<style>body{font-family:system-ui,sans-serif;max-width:860px;margin:40px auto;padding:0 20px;line-height:1.65;color:#1e293b;}"
                "table{border-collapse:collapse;width:100%;margin:16px 0;}th,td{border:1px solid #cbd5e1;padding:8px 10px;text-align:left;}"
                "</style></head><body>"
                f"<h1>{html.escape((article.icon + ' ') if article.icon else '')}{html.escape(article.name or 'Untitled')}</h1>"
                f"{article.body or ''}</body></html>"
            )
            return request.make_response(
                doc.encode("utf-8"),
                headers=[
                    ("Content-Type", "text/html; charset=utf-8"),
                    ("Content-Disposition", content_disposition(f"{slug}.html")),
                ],
            )

        md_content = _html_to_markdown(article.name, article.body)
        return request.make_response(
            md_content.encode("utf-8"),
            headers=[
                ("Content-Type", "text/markdown; charset=utf-8"),
                ("Content-Disposition", content_disposition(f"{slug}.md")),
            ],
        )
