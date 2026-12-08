from datetime import datetime, timedelta
import html
import json
import logging
import re

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError

_logger = logging.getLogger(__name__)
_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(raw_html):
    text = _TAG_RE.sub(" ", raw_html or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


class KnowledgeCover(models.Model):
    _name = "knowledge.cover"
    _description = "Knowledge Cover"
    _order = "id asc"

    attachment_id = fields.Many2one("ir.attachment", string="Cover attachment", required=True, ondelete="cascade")
    attachment_url = fields.Char("Cover URL")


class KnowledgeArticleTemplateCategory(models.Model):
    _name = "knowledge.article.template.category"
    _description = "Article Template Category"
    _order = "sequence asc, id asc"

    name = fields.Char("Category Name", required=True, translate=True)
    sequence = fields.Integer("Category Sequence", required=True, default=10)


class KnowledgeArticleStage(models.Model):
    _name = "knowledge.article.stage"
    _description = "Knowledge Stage"
    _order = "sequence asc, id asc"

    name = fields.Char("Stage Name", required=True, translate=True)
    sequence = fields.Integer("Sequence", default=10)
    parent_id = fields.Many2one("knowledge.article", string="Owner Article", required=True, ondelete="cascade")
    fold = fields.Boolean("Folded in Kanban", default=False)


class KnowledgeArticleFavorite(models.Model):
    _name = "knowledge.article.favorite"
    _description = "Favorite Article"
    _order = "sequence asc, id asc"

    article_id = fields.Many2one("knowledge.article", string="Article", required=True, ondelete="cascade")
    user_id = fields.Many2one("res.users", string="User", required=True, ondelete="cascade", default=lambda self: self.env.user)
    sequence = fields.Integer("Sequence", default=1)
    is_article_active = fields.Boolean("Is Article Active", related="article_id.active", store=True, readonly=True)


class KnowledgeArticleMember(models.Model):
    _name = "knowledge.article.member"
    _description = "Article Member"
    _order = "id asc"

    article_id = fields.Many2one("knowledge.article", string="Article", required=True, ondelete="cascade")
    partner_id = fields.Many2one("res.partner", string="Partner", required=True, ondelete="cascade")
    permission = fields.Selection(
        [
            ("write", "Can edit"),
            ("read", "Can read"),
            ("none", "No access"),
        ],
        string="Permission",
        required=True,
        default="read",
    )
    article_permission = fields.Selection(
        [
            ("write", "Can edit"),
            ("read", "Can read"),
            ("none", "No access"),
        ],
        string="Article Permission",
    )


class KnowledgeArticleThread(models.Model):
    _name = "knowledge.article.thread"
    _description = "Article Discussion Thread"
    _order = "id desc"

    article_id = fields.Many2one("knowledge.article", string="Article", required=True, ondelete="cascade")
    article_anchor_text = fields.Text("Anchor Text")
    is_resolved = fields.Boolean("Resolved", default=False)


class KnowledgeInvite(models.TransientModel):
    _name = "knowledge.invite"
    _description = "Knowledge Invite Wizard"

    article_id = fields.Many2one("knowledge.article", string="Article", required=True, ondelete="cascade")
    partner_ids = fields.Many2many(
        "res.partner",
        "knowledge_invite_res_partner_rel",
        "knowledge_invite_id",
        "res_partner_id",
        string="Recipients",
    )
    permission = fields.Selection(
        [
            ("write", "Can edit"),
            ("read", "Can read"),
        ],
        string="Permission",
        required=True,
        default="read",
    )
    message = fields.Text("Message")

    def action_invite_members(self):
        self.ensure_one()
        self.article_id.action_share_update(
            invite_partner_ids=self.partner_ids.ids,
            invite_permission=self.permission,
            message=self.message,
        )
        return {"type": "ir.actions.act_window_close"}


class KnowledgeArticle(models.Model):
    _name = "knowledge.article"
    _description = "Knowledge Article"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _parent_name = "parent_id"
    _parent_store = True
    _order = "sequence asc, id asc"

    name = fields.Char("Title", tracking=True)
    body = fields.Html("Body", sanitize=False)
    icon = fields.Char("Biểu tượng")

    cover_image_id = fields.Many2one("knowledge.cover", string="Article cover", ondelete="set null")
    cover_image_url = fields.Char("Cover Image URL", compute="_compute_cover_image_url")
    cover_image_position = fields.Float("Cover Image Position", default=50.0)

    parent_id = fields.Many2one("knowledge.article", string="Parent Article", ondelete="cascade", index=True)
    parent_path = fields.Char(index=True)
    child_ids = fields.One2many("knowledge.article", "parent_id", string="Child Articles")
    root_article_id = fields.Many2one(
        "knowledge.article",
        string="Menu Article",
        compute="_compute_root_article_id",
        store=True,
        recursive=True,
        ondelete="set null",
    )
    sequence = fields.Integer("Sequence", default=15)

    active = fields.Boolean("Active", default=True)
    to_delete = fields.Boolean("Trashed", default=False)
    is_locked = fields.Boolean("Locked", default=False)
    full_width = fields.Boolean("Full Width", default=False)
    is_desynchronized = fields.Boolean("Desynchronized Permissions", default=False)
    is_article_item = fields.Boolean("Is Article Item", default=False)
    is_article_visible_by_everyone = fields.Boolean(
        "Visible by Everyone",
        compute="_compute_inherited_permission",
        store=True,
        recursive=True,
    )

    stage_id = fields.Many2one("knowledge.article.stage", string="Item Stage", ondelete="set null")
    stage_ids = fields.One2many("knowledge.article.stage", "parent_id", string="Stages")

    category = fields.Selection(
        [
            ("workspace", "Workspace"),
            ("private", "Private"),
            ("shared", "Shared"),
        ],
        string="Category",
        compute="_compute_category",
        store=True,
        recursive=True,
    )
    internal_permission = fields.Selection(
        [
            ("write", "Can edit"),
            ("read", "Can read"),
            ("none", "No access"),
        ],
        string="Internal Permission",
    )
    inherited_permission = fields.Selection(
        [
            ("write", "Can edit"),
            ("read", "Can read"),
            ("none", "No access"),
        ],
        string="Inherited Permission",
        compute="_compute_inherited_permission",
        store=True,
        recursive=True,
    )
    inherited_permission_parent_id = fields.Many2one(
        "knowledge.article",
        string="Inherited Permission Parent Article",
        compute="_compute_inherited_permission",
        store=True,
        recursive=True,
        ondelete="set null",
    )

    article_member_ids = fields.One2many("knowledge.article.member", "article_id", string="Members")
    favorite_ids = fields.One2many("knowledge.article.favorite", "article_id", string="Favorites")
    favorite_count = fields.Integer("#Is Favorite", compute="_compute_favorite_count", store=True)
    is_user_favorite = fields.Boolean(
        "Is Favorite",
        compute="_compute_is_user_favorite",
        search="_search_is_user_favorite",
    )

    user_has_write_access = fields.Boolean("User Can Edit", compute="_compute_user_permissions")
    user_can_read = fields.Boolean("User Can Read", compute="_compute_user_permissions")
    child_count = fields.Integer("Child Count", compute="_compute_child_count")
    item_child_ids = fields.One2many(
        "knowledge.article",
        "parent_id",
        string="Article Items",
        domain=[("is_article_item", "=", True)],
    )

    last_edition_uid = fields.Many2one("res.users", string="Last Edited by")
    last_edition_date = fields.Datetime("Last Edited on")
    html_field_history = fields.Json("History")
    article_properties_definition = fields.PropertiesDefinition("Article Item Properties")
    article_properties = fields.Properties("Properties", definition="parent_id.article_properties_definition")

    is_template = fields.Boolean("Is Template", default=False)
    template_category_id = fields.Many2one("knowledge.article.template.category", string="Template Category", ondelete="set null")
    template_sequence = fields.Integer("Template Sequence", default=10)
    template_name = fields.Char("Template Name", translate=True)
    template_description = fields.Text("Template Description", translate=True)
    template_body = fields.Html("Template Body", translate=True, sanitize=False)

    @api.depends("name", "icon", "is_template", "template_name")
    def _compute_display_name(self):
        for rec in self:
            base = (rec.template_name if rec.is_template and not rec.name else rec.name) or _("Untitled")
            rec.display_name = f"{rec.icon} {base}" if rec.icon else base

    @api.depends("cover_image_id", "cover_image_id.attachment_url", "cover_image_id.attachment_id")
    def _compute_cover_image_url(self):
        for rec in self:
            cov = rec.cover_image_id
            if cov:
                rec.cover_image_url = cov.attachment_url or (f"/web/image/{cov.attachment_id.id}" if cov.attachment_id else False)
            else:
                rec.cover_image_url = False

    @api.depends("parent_id", "parent_id.root_article_id")
    def _compute_root_article_id(self):
        for rec in self:
            if rec.parent_id:
                rec.root_article_id = rec.parent_id.root_article_id or rec.parent_id
            else:
                rec.root_article_id = rec if isinstance(rec.id, int) else False

    @api.depends(
        "parent_id",
        "parent_id.inherited_permission",
        "parent_id.inherited_permission_parent_id",
        "is_desynchronized",
        "internal_permission",
    )
    def _compute_inherited_permission(self):
        for rec in self:
            if rec.parent_id and not rec.is_desynchronized:
                rec.inherited_permission = rec.parent_id.inherited_permission or "none"
                rec.inherited_permission_parent_id = rec.parent_id.inherited_permission_parent_id or rec.parent_id
            else:
                rec.inherited_permission = rec.internal_permission or "none"
                rec.inherited_permission_parent_id = rec if isinstance(rec.id, int) else False
            rec.is_article_visible_by_everyone = rec.inherited_permission in ("read", "write")

    @api.depends(
        "parent_id",
        "parent_id.category",
        "internal_permission",
        "inherited_permission",
        "article_member_ids",
        "article_member_ids.permission",
    )
    def _compute_category(self):
        for rec in self:
            if rec.parent_id:
                rec.category = rec.parent_id.category or "workspace"
            elif rec.internal_permission in ("read", "write"):
                rec.category = "workspace"
            else:
                active_members = rec.article_member_ids.filtered(lambda m: m.permission != "none")
                rec.category = "shared" if len(active_members) > 1 else "private"

    @api.depends("favorite_ids", "favorite_ids.is_article_active")
    def _compute_favorite_count(self):
        for rec in self:
            rec.favorite_count = len(rec.favorite_ids.filtered("is_article_active"))

    @api.depends("favorite_ids", "favorite_ids.user_id")
    def _compute_is_user_favorite(self):
        uid = self.env.uid
        real_ids = [i for i in self.ids if isinstance(i, int)]
        favs = (
            self.env["knowledge.article.favorite"].sudo().search(
                [("article_id", "in", real_ids), ("user_id", "=", uid)]
            )
            if real_ids
            else self.env["knowledge.article.favorite"]
        )
        fav_ids = set(favs.mapped("article_id").ids)
        for rec in self:
            rec.is_user_favorite = rec.id in fav_ids

    def _search_is_user_favorite(self, operator, value):
        favs = self.env["knowledge.article.favorite"].sudo().search([("user_id", "=", self.env.uid)])
        ids = favs.mapped("article_id").ids
        want_fav = (operator == "=" and bool(value)) or (operator == "!=" and not bool(value))
        return [("id", "in" if want_fav else "not in", ids)]

    @api.depends("child_ids", "child_ids.active")
    def _compute_child_count(self):
        for rec in self:
            rec.child_count = len(rec.child_ids.filtered("active"))

    def _get_effective_permission_for_user(self, user=None):
        """Return 'write', 'read', or 'none' for user on self."""
        self.ensure_one()
        user = user or self.env.user
        if self.is_template:
            return "write" if self.env.is_superuser() or user.has_group("base.group_system") else "read"
        holder = self.inherited_permission_parent_id or self
        member = holder.article_member_ids.filtered(lambda m: m.partner_id == user.partner_id)[:1]
        if member:
            return member.permission
        if holder.inherited_permission in ("read", "write"):
            return holder.inherited_permission
        return "none"

    @api.depends(
        "is_locked",
        "internal_permission",
        "inherited_permission",
        "inherited_permission_parent_id",
        "article_member_ids",
        "article_member_ids.permission",
    )
    def _compute_user_permissions(self):
        for rec in self:
            perm = rec._get_effective_permission_for_user()
            rec.user_can_read = perm in ("read", "write") or self.env.is_superuser()
            rec.user_has_write_access = (not rec.is_locked) and (
                perm == "write" or self.env.is_superuser() or (rec.category == "workspace" and self.env.user.has_group("base.group_system"))
            )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("parent_id"):
                vals["is_desynchronized"] = False
                if not vals.get("internal_permission"):
                    vals["internal_permission"] = "write"
            else:
                if vals.get("is_desynchronized") and not vals.get("internal_permission"):
                    vals["internal_permission"] = "write"
            if vals.get("to_delete"):
                vals["active"] = False
            if vals.get("active", True):
                vals["to_delete"] = False
            if vals.get("body") is not None and not vals.get("last_edition_uid"):
                vals["last_edition_uid"] = self.env.uid
                vals["last_edition_date"] = fields.Datetime.now()
        records = super().create(vals_list)
        for rec in records:
            if not rec.parent_id and not rec.root_article_id:
                rec.root_article_id = rec.id
            if not rec.parent_id and rec.internal_permission == "none" and not rec.article_member_ids:
                self.env["knowledge.article.member"].sudo().create(
                    {
                        "article_id": rec.id,
                        "partner_id": self.env.user.partner_id.id,
                        "permission": "write",
                    }
                )
        return records

    def write(self, vals):
        # Honor trash check constraint: active=True <-> to_delete=False
        vals = dict(vals)
        if vals.get("to_delete"):
            vals["active"] = False
        elif vals.get("active") is True:
            vals.setdefault("to_delete", False)

        # Prevent edits on locked articles unless unlocking
        unlocking = vals.get("is_locked") is False
        content_keys = {"name", "body", "icon", "cover_image_id"}
        if not unlocking and not self.env.su and content_keys & set(vals.keys()):
            locked = self.filtered("is_locked")
            if locked:
                raise AccessError(_("This article is locked. Unlock it before editing."))

        if "body" in vals or "name" in vals:
            vals.setdefault("last_edition_uid", self.env.uid)
            vals.setdefault("last_edition_date", fields.Datetime.now())

        if "body" in vals:
            for rec in self:
                if rec.body and vals["body"] != rec.body:
                    rec._append_history_snapshot(rec.body)

        return super().write(vals)

    def _append_history_snapshot(self, previous_body):
        """Append compact snapshot in html_field_history while preserving legacy keys."""
        self.ensure_one()
        hist = dict(self.html_field_history or {}) if isinstance(self.html_field_history, dict) else {}
        revs = list(hist.get("revisions") or [])
        now_iso = fields.Datetime.now().isoformat()
        # Throttle consecutive snapshots within 90 seconds by the same user
        if revs:
            last = revs[0]
            try:
                last_dt = datetime.fromisoformat(last.get("date", ""))
                if last.get("uid") == self.env.uid and (fields.Datetime.now() - last_dt) < timedelta(seconds=90):
                    return
            except Exception:
                pass
        revs.insert(
            0,
            {
                "uid": self.env.uid,
                "user_name": self.env.user.name,
                "date": now_iso,
                "title": self.name or _("Untitled"),
                "body": previous_body,
            },
        )
        hist["revisions"] = revs[:25]
        # Store via SQL to preserve legacy 'body' patches and avoid recursive write
        self.env.cr.execute(
            "UPDATE knowledge_article SET html_field_history = %s::jsonb WHERE id = %s",
            (json.dumps(hist), self.id),
        )
        self.invalidate_recordset(["html_field_history"])

    # ------------------------------------------------------------------
    # RPC APIs for the Modern Knowledge Workspace UI
    # ------------------------------------------------------------------

    @api.model
    def get_knowledge_home_data(self, active_id=False):
        """Return sidebar trees, favorite IDs, covers, and initial article ID."""
        uid = self.env.uid
        articles = self.search(
            [("active", "=", True), ("is_template", "!=", True)],
            order="sequence asc, id asc",
        )
        fav_recs = self.env["knowledge.article.favorite"].sudo().search(
            [("user_id", "=", uid), ("is_article_active", "=", True)],
            order="sequence asc, id asc",
        )
        fav_ids = [f.article_id.id for f in fav_recs if f.article_id in articles]

        node_map = {}
        for art in articles:
            node_map[art.id] = {
                "id": art.id,
                "name": art.name or _("Untitled"),
                "icon": art.icon or "",
                "parent_id": art.parent_id.id if art.parent_id and art.parent_id in articles else False,
                "category": art.category or "workspace",
                "is_article_item": bool(art.is_article_item),
                "is_locked": bool(art.is_locked),
                "sequence": art.sequence,
                "child_ids": [],
            }
        for art_id, node in node_map.items():
            pid = node["parent_id"]
            if pid and pid in node_map:
                node_map[pid]["child_ids"].append(art_id)

        roots = {
            "workspace": [n["id"] for n in node_map.values() if not n["parent_id"] and n["category"] == "workspace"],
            "shared": [n["id"] for n in node_map.values() if not n["parent_id"] and n["category"] == "shared"],
            "private": [n["id"] for n in node_map.values() if not n["parent_id"] and n["category"] == "private"],
        }

        default_id = False
        if active_id and active_id in node_map:
            default_id = active_id
        elif fav_ids:
            default_id = fav_ids[0]
        elif roots["workspace"]:
            default_id = roots["workspace"][0]
        elif roots["private"]:
            default_id = roots["private"][0]
        elif roots["shared"]:
            default_id = roots["shared"][0]

        trash_count = self.with_context(active_test=False).search_count(
            [("active", "=", False), ("is_template", "!=", True)]
        )
        template_count = self.search_count([("is_template", "=", True), ("parent_id", "=", False)])
        covers = [
            {
                "id": c.id,
                "url": c.attachment_url or (f"/web/image/{c.attachment_id.id}" if c.attachment_id else ""),
            }
            for c in self.env["knowledge.cover"].sudo().search([])
        ]

        return {
            "nodes": node_map,
            "roots": roots,
            "favorite_ids": fav_ids,
            "default_article_id": default_id,
            "trash_count": trash_count,
            "template_count": template_count,
            "covers": covers,
        }

    @api.model
    def search_articles_spotlight(self, query="", limit=30):
        """Fast search across titles and body text for the Ctrl+K command palette."""
        q = (query or "").strip()
        domain = [("active", "=", True), ("is_template", "!=", True)]
        if q:
            domain = ["&", *domain, "|", ("name", "ilike", q), ("body", "ilike", q)]
        recs = self.search(domain, order="write_date desc, id desc", limit=limit)
        results = []
        for rec in recs:
            crumbs = []
            cur = rec.parent_id
            while cur:
                crumbs.insert(0, cur.name or _("Untitled"))
                cur = cur.parent_id
            snippet = _strip_html(rec.body)[:150]
            results.append(
                {
                    "id": rec.id,
                    "name": rec.name or _("Untitled"),
                    "icon": rec.icon or "",
                    "category": rec.category or "workspace",
                    "breadcrumb": " / ".join(crumbs),
                    "snippet": snippet,
                    "is_favorite": rec.is_user_favorite,
                    "write_date": fields.Datetime.to_string(rec.write_date) if rec.write_date else "",
                }
            )
        return results

    @api.model
    def action_create_article(self, category="workspace", parent_id=False, title=False, is_article_item=False):
        """Create a workspace, private, or child article safely matching DB constraints."""
        vals = {
            "name": title or _("Untitled"),
            "body": "<h1><br/></h1><p><br/></p>",
            "is_article_item": bool(is_article_item and parent_id),
        }
        if parent_id:
            parent = self.browse(int(parent_id))
            parent.check_access("read")
            vals["parent_id"] = parent.id
        else:
            vals["internal_permission"] = "none" if category == "private" else "write"
        art = self.create(vals)
        return art.id

    def action_toggle_favorite(self):
        self.ensure_one()
        Fav = self.env["knowledge.article.favorite"].sudo()
        existing = Fav.search([("article_id", "=", self.id), ("user_id", "=", self.env.uid)])
        if existing:
            existing.unlink()
            is_fav = False
        else:
            Fav.create({"article_id": self.id, "user_id": self.env.uid})
            is_fav = True
        self.invalidate_recordset(["favorite_ids", "favorite_count", "is_user_favorite"])
        return {"is_user_favorite": is_fav, "favorite_count": self.favorite_count}

    def action_set_cover_from_attachment(self, attachment_id):
        """Create or reuse knowledge.cover for an uploaded attachment and bind it."""
        self.ensure_one()
        Cover = self.env["knowledge.cover"].sudo()
        cov = Cover.search([("attachment_id", "=", int(attachment_id))], limit=1)
        if not cov:
            cov = Cover.create(
                {
                    "attachment_id": int(attachment_id),
                    "attachment_url": f"/web/image/{int(attachment_id)}",
                }
            )
        self.cover_image_id = cov.id
        return {"cover_image_id": cov.id, "cover_image_url": self.cover_image_url}

    @api.model
    def get_templates_gallery(self):
        """Return template categories and root templates for the Template Picker modal."""
        cats = self.env["knowledge.article.template.category"].sudo().search([], order="sequence asc, id asc")
        tmpls = self.sudo().search(
            [("is_template", "=", True), ("parent_id", "=", False)],
            order="template_sequence asc, id asc",
        )
        cat_list = [{"id": c.id, "name": c.name} for c in cats]
        tmpl_list = []
        for t in tmpls:
            tmpl_list.append(
                {
                    "id": t.id,
                    "name": t.template_name or t.name or _("Untitled"),
                    "description": t.template_description or "",
                    "category_id": t.template_category_id.id if t.template_category_id else False,
                    "icon": t.icon or "📄",
                    "cover_image_url": t.cover_image_url or "",
                    "body": t.template_body or t.body or "",
                }
            )
        return {"categories": cat_list, "templates": tmpl_list}

    def action_use_template(self, target_category="private", parent_id=False):
        """Instantiate a template (with child items/stages) into a real article."""
        self.ensure_one()
        if not self.is_template:
            raise UserError(_("Selected record is not a template."))

        def _clone_tree(src, new_parent_id=False, stage_map=None):
            vals = {
                "name": src.template_name or src.name or _("Untitled"),
                "body": src.template_body or src.body or "<p><br/></p>",
                "icon": src.icon,
                "cover_image_id": src.cover_image_id.id if src.cover_image_id else False,
                "cover_image_position": src.cover_image_position or 50.0,
                "full_width": src.full_width,
                "is_template": False,
                "is_article_item": bool(src.is_article_item and new_parent_id),
                "article_properties_definition": src.article_properties_definition,
                "article_properties": src.article_properties,
            }
            if new_parent_id:
                vals["parent_id"] = new_parent_id
                if src.stage_id and stage_map and src.stage_id.id in stage_map:
                    vals["stage_id"] = stage_map[src.stage_id.id]
            else:
                vals["internal_permission"] = "none" if target_category == "private" else "write"

            created = self.create(vals)
            child_stage_map = {}
            for st in src.stage_ids:
                new_st = self.env["knowledge.article.stage"].sudo().create(
                    {
                        "name": st.name,
                        "sequence": st.sequence,
                        "parent_id": created.id,
                        "fold": st.fold,
                    }
                )
                child_stage_map[st.id] = new_st.id
            for child in src.child_ids.filtered("active"):
                _clone_tree(child, new_parent_id=created.id, stage_map=child_stage_map)
            return created

        new_art = _clone_tree(self, new_parent_id=parent_id or False)
        return new_art.id

    def get_share_data(self):
        """Return permissions, members, and candidate partners for Share popover."""
        self.ensure_one()
        holder = self.inherited_permission_parent_id or self
        members = [
            {
                "id": m.id,
                "partner_id": m.partner_id.id,
                "name": m.partner_id.name,
                "email": m.partner_id.email or "",
                "permission": m.permission,
            }
            for m in holder.article_member_ids
        ]
        internal_partners = self.env["res.users"].sudo().search([("share", "=", False), ("active", "=", True)]).mapped("partner_id")
        existing_pids = {m["partner_id"] for m in members}
        candidates = [
            {"id": p.id, "name": p.name, "email": p.email or ""}
            for p in internal_partners
            if p.id not in existing_pids
        ]
        return {
            "article_id": self.id,
            "holder_id": holder.id,
            "is_desynchronized": self.is_desynchronized,
            "internal_permission": holder.internal_permission or "none",
            "category": self.category,
            "members": members,
            "candidates": candidates,
        }

    def action_share_update(
        self,
        internal_permission=None,
        invite_partner_ids=None,
        invite_permission="read",
        member_updates=None,
        remove_member_id=None,
        message=None,
    ):
        """Update internal permission and explicit partner members cleanly."""
        self.ensure_one()
        Member = self.env["knowledge.article.member"].sudo()
        target = self if not self.parent_id or self.is_desynchronized else (self.inherited_permission_parent_id or self)

        if internal_permission in ("write", "read", "none"):
            target.internal_permission = internal_permission

        if invite_partner_ids:
            for pid in invite_partner_ids:
                existing = Member.search([("article_id", "=", target.id), ("partner_id", "=", int(pid))], limit=1)
                if existing:
                    existing.permission = invite_permission
                else:
                    Member.create(
                        {
                            "article_id": target.id,
                            "partner_id": int(pid),
                            "permission": invite_permission,
                        }
                    )
            if message:
                target.message_post(body=message, partner_ids=[int(p) for p in invite_partner_ids])

        if isinstance(member_updates, dict):
            for mid_str, perm in member_updates.items():
                if perm in ("write", "read", "none"):
                    m = Member.browse(int(mid_str))
                    if m.exists() and m.article_id == target:
                        m.permission = perm

        if remove_member_id:
            m = Member.browse(int(remove_member_id))
            if m.exists() and m.article_id == target:
                m.unlink()

        target._compute_category()
        return self.get_share_data()

    def action_move_article(self, parent_id=False, category=False):
        """Move article under another parent or change root category safely."""
        self.ensure_one()
        if parent_id:
            new_parent = self.browse(int(parent_id))
            if new_parent == self or str(self.id) in (new_parent.parent_path or "").split("/"):
                raise UserError(_("Cannot move an article into itself or one of its sub-articles."))
            self.write({"parent_id": new_parent.id, "is_desynchronized": False, "internal_permission": False})
        else:
            perm = "none" if category == "private" else "write"
            self.write({"parent_id": False, "is_desynchronized": False, "internal_permission": perm})
            if perm == "none" and not self.article_member_ids:
                self.env["knowledge.article.member"].sudo().create(
                    {"article_id": self.id, "partner_id": self.env.user.partner_id.id, "permission": "write"}
                )
        return True

    def action_duplicate_article(self):
        self.ensure_one()
        copy_art = self.copy(
            {
                "name": _("%s (copy)") % (self.name or _("Untitled")),
                "parent_id": self.parent_id.id if self.parent_id else False,
                "internal_permission": self.internal_permission if not self.parent_id else False,
                "is_locked": False,
            }
        )
        return copy_art.id

    def action_send_to_trash(self):
        for rec in self:
            descendants = rec.search([("id", "child_of", rec.id)])
            descendants.write({"active": False, "to_delete": True})
        return True

    def action_restore_from_trash(self):
        for rec in self.with_context(active_test=False):
            vals = {"to_delete": False, "active": True}
            if rec.parent_id and not rec.parent_id.active:
                vals["parent_id"] = False
                vals["is_desynchronized"] = False
                vals["internal_permission"] = "write" if rec.category == "workspace" else "none"
            rec.write(vals)
        return True

    def get_article_history(self):
        """Return stored revisions & last edition metadata for the History dialog."""
        self.ensure_one()
        hist = self.html_field_history if isinstance(self.html_field_history, dict) else {}
        revs = list(hist.get("revisions") or [])
        legacy_count = len(hist.get("body") or [])
        return {
            "last_edition_user": self.last_edition_uid.name if self.last_edition_uid else (self.write_uid.name if self.write_uid else ""),
            "last_edition_date": fields.Datetime.to_string(self.last_edition_date or self.write_date) if (self.last_edition_date or self.write_date) else "",
            "revisions": revs,
            "legacy_patch_count": legacy_count,
        }

    def action_restore_revision(self, rev_index):
        self.ensure_one()
        hist = self.html_field_history if isinstance(self.html_field_history, dict) else {}
        revs = list(hist.get("revisions") or [])
        idx = int(rev_index)
        if 0 <= idx < len(revs):
            target_body = revs[idx].get("body") or ""
            self.write({"body": target_body})
            return True
        return False

    @api.model
    def action_open_knowledge_home(self):
        """Server action entrypoint: open favorite or first accessible article."""
        data = self.get_knowledge_home_data()
        target_id = data.get("default_article_id")
        action = {
            "name": _("Kiến thức"),
            "type": "ir.actions.act_window",
            "res_model": "knowledge.article",
            "view_mode": "form",
            "views": [(self.env.ref("ngminhat_knowledge.knowledge_article_view_form").id, "form")],
            "target": "current",
        }
        if target_id:
            action["res_id"] = target_id
        return action

    def action_open_article_workspace(self):
        """Open this article inside the split-screen Knowledge Workspace form."""
        self.ensure_one()
        return {
            "name": self.display_name or _("Kiến thức"),
            "type": "ir.actions.act_window",
            "res_model": "knowledge.article",
            "res_id": self.id,
            "view_mode": "form",
            "views": [(self.env.ref("ngminhat_knowledge.knowledge_article_view_form").id, "form")],
            "target": "current",
        }

    @api.model
    def _cron_empty_trash(self):
        days = int(self.env["ir.config_parameter"].sudo().get_param("knowledge.knowledge_article_trash_limit_days", 30) or 30)
        cutoff = fields.Datetime.now() - timedelta(days=days)
        old_trashed = self.with_context(active_test=False).sudo().search(
            [("active", "=", False), ("to_delete", "=", True), ("write_date", "<", cutoff)]
        )
        if old_trashed:
            old_trashed.unlink()
        return True
