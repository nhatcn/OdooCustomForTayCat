import json
import mimetypes
import os
import re
import unicodedata

from lxml import etree

from odoo import http, _
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.http import request

SUPPORTED_VIEW_TYPES = {"form", "list", "search"}
STUDIO_KEY_PREFIX = "ngminhat_taycat_studio.view_"


def _slugify(text):
    norm = unicodedata.normalize("NFKD", text or "field").encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "_", norm.lower()).strip("_")
    return slug or "field"


class NgminhatTaycatStudioController(http.Controller):
    def _check_system(self):
        if not request.env.user.has_group("base.group_system"):
            raise AccessError(_("Only System Administrators can use Tay Cat Studio."))

    def _compute_xpath(self, el, tree):
        if el.getparent() is None:
            return f"//{el.tag}[1]"
        name_attr = el.get("name")
        if name_attr and "'" not in name_attr and '"' not in name_attr:
            expr = f"//{el.tag}[@name='{name_attr}']"
            if len(tree.xpath(expr)) == 1:
                return expr
        parts = []
        curr = el
        while curr is not None:
            parent = curr.getparent()
            if parent is None:
                parts.append(f"/{curr.tag}[1]")
                break
            same_tag_siblings = [c for c in parent if isinstance(c.tag, str) and c.tag == curr.tag]
            idx = same_tag_siblings.index(curr) + 1
            parts.append(f"{curr.tag}[{idx}]")
            curr = parent
        parts.reverse()
        return "/".join(parts)

    def _serialize_arch(self, arch_str, model_fields):
        tree = etree.fromstring(arch_str.encode("utf-8"))
        counter = [0]

        def walk(el):
            counter[0] += 1
            node = {
                "node_id": counter[0],
                "tag": el.tag,
                "attrs": {k: v for k, v in el.attrib.items()},
                "xpath": self._compute_xpath(el, tree),
                "text": (el.text or "").strip(),
                "children": [],
            }
            if el.tag == "field":
                fname = el.get("name")
                fmeta = model_fields.get(fname)
                if fmeta:
                    node["field_info"] = {
                        "name": fname,
                        "string": fmeta.get("string") or fname,
                        "type": fmeta.get("type"),
                        "relation": fmeta.get("relation") or "",
                        "readonly": bool(fmeta.get("readonly")),
                        "required": bool(fmeta.get("required")),
                        "manual": fname.startswith("x_"),
                        "selection": fmeta.get("selection") or [],
                    }
            for child in el:
                if isinstance(child.tag, str):
                    node["children"].append(walk(child))
            return node

        return walk(tree)

    def _get_studio_view(self, base_view_id):
        key = f"{STUDIO_KEY_PREFIX}{base_view_id}"
        return request.env["ir.ui.view"].with_context(active_test=False).search([("key", "=", key)], limit=1)

    def _get_or_create_studio_view(self, model, base_view_id, view_type):
        studio_view = self._get_studio_view(base_view_id)
        if studio_view:
            if not studio_view.active:
                studio_view.active = True
            return studio_view
        return request.env["ir.ui.view"].create(
            {
                "name": f"Tay Cat Studio: {model}.{view_type} ({base_view_id})",
                "model": model,
                "type": view_type,
                "inherit_id": base_view_id,
                "mode": "extension",
                "priority": 999,
                "key": f"{STUDIO_KEY_PREFIX}{base_view_id}",
                "arch_db": "<data/>",
            }
        )

    def _snapshot_history(self, base_view_id, studio_view):
        request.env["ngminhat.taycat.studio.history"].create(
            {
                "view_id": base_view_id,
                "studio_view_id": studio_view.id,
                "arch_db": studio_view.arch_db or "<data/>",
            }
        )

    def _parse_studio_arch(self, studio_view):
        raw = (studio_view.arch_db or "<data/>").strip()
        if not raw:
            raw = "<data/>"
        root = etree.fromstring(raw.encode("utf-8"))
        if root.tag != "data":
            wrapper = etree.Element("data")
            wrapper.append(root)
            return wrapper
        return root

    def _write_arch_all_langs(self, view_rec, xml_str):
        langs = request.env["res.lang"].sudo().search([])
        if langs:
            for lang in langs:
                view_rec.with_context(lang=lang.code).arch_db = xml_str
        else:
            view_rec.arch_db = xml_str

    def _save_and_validate(self, model, base_view_id, view_type, studio_view, studio_root):
        xml_str = etree.tostring(studio_root, encoding="unicode", pretty_print=True)
        self._write_arch_all_langs(studio_view, xml_str)
        request.env.registry.clear_cache()
        request.env[model].get_view(base_view_id, view_type)

    def _build_view_payload(self, model, view_id, view_type):
        if model not in request.env:
            raise UserError(_("Model '%s' does not exist.", model))
        if view_type not in SUPPORTED_VIEW_TYPES:
            raise UserError(_("Tay Cat Studio supports Form, List, and Search views."))

        res = request.env[model].get_view(view_id or False, view_type)
        resolved_view_id = res["id"]
        model_fields = request.env[model].fields_get()
        arch_tree = self._serialize_arch(res["arch"], model_fields)

        # Gather all model fields from ir.model.fields for sidebar
        ir_model = request.env["ir.model"].sudo().search([("model", "=", model)], limit=1)
        ir_fields = request.env["ir.model.fields"].sudo().search([("model_id", "=", ir_model.id)]) if ir_model else request.env["ir.model.fields"]
        ir_field_map = {f.name: f.id for f in ir_fields}
        manual_fields = {f.name for f in ir_fields if f.state == "manual"}

        all_fields = []
        for fname, fmeta in sorted(model_fields.items(), key=lambda kv: (kv[1].get("string") or kv[0]).lower()):
            all_fields.append(
                {
                    "name": fname,
                    "string": fmeta.get("string") or fname,
                    "type": fmeta.get("type"),
                    "relation": fmeta.get("relation") or "",
                    "manual": fname in manual_fields or fname.startswith("x_"),
                    "ir_field_id": ir_field_map.get(fname, False),
                    "readonly": bool(fmeta.get("readonly")),
                    "required": bool(fmeta.get("required")),
                }
            )

        studio_view = self._get_studio_view(resolved_view_id)
        history_count = request.env["ngminhat.taycat.studio.history"].search_count([("view_id", "=", resolved_view_id)])

        # Target models for M2O/M2M/O2M creation
        target_models = request.env["ir.model"].sudo().search_read(
            [("transient", "=", False)],
            ["model", "name"],
            order="name asc",
        )
        groups = request.env["res.groups"].sudo().search_read(
            [],
            ["id", "full_name"],
            order="full_name asc",
        )

        return {
            "model": model,
            "model_label": ir_model.name if ir_model else model,
            "view_id": resolved_view_id,
            "view_type": view_type,
            "arch_tree": arch_tree,
            "all_fields": all_fields,
            "has_studio_view": bool(studio_view and studio_view.active and studio_view.arch_db not in ("<data/>", "<data></data>")),
            "history_count": history_count,
            "target_models": target_models,
            "groups": groups,
        }

    @http.route("/ngminhat_taycat_studio/get_view_data", type="json", auth="user")
    def get_view_data(self, model, view_id=False, view_type="form"):
        self._check_system()
        return self._build_view_payload(model, view_id, view_type)

    @http.route("/ngminhat_taycat_studio/get_model_fields", type="json", auth="user")
    def get_model_fields(self, model):
        self._check_system()
        if model not in request.env:
            return []
        fget = request.env[model].fields_get()
        return [
            {
                "name": k,
                "string": v.get("string") or k,
                "type": v.get("type"),
                "relation": v.get("relation") or "",
            }
            for k, v in sorted(fget.items(), key=lambda kv: (kv[1].get("string") or kv[0]).lower())
        ]

    def _apply_attr_to_studio_root(self, studio_root, xpath, attr_name, attr_val):
        # If targeting a node added directly inside studio_root, edit its attributes directly
        if xpath.startswith("//field[@name='") and xpath.endswith("']"):
            fname = xpath[len("//field[@name='") : -2]
            for node in studio_root.xpath(f".//field[@name='{fname}']"):
                if node.getparent() is not None and node.getparent().tag == "xpath" and node.getparent().get("position") != "attributes":
                    if attr_val in ("__reset__", "__remove__", None):
                        node.attrib.pop(attr_name, None)
                    else:
                        node.set(attr_name, str(attr_val))
                    return

        target_xp = None
        for xp in studio_root.findall("xpath"):
            if xp.get("expr") == xpath and xp.get("position") == "attributes":
                target_xp = xp
                break

        if attr_val == "__reset__":
            if target_xp is not None:
                for attr_el in list(target_xp.findall("attribute")):
                    if attr_el.get("name") == attr_name:
                        target_xp.remove(attr_el)
                if len(target_xp) == 0:
                    studio_root.remove(target_xp)
            return

        if target_xp is None:
            target_xp = etree.SubElement(studio_root, "xpath", expr=xpath, position="attributes")

        attr_el = None
        for existing in target_xp.findall("attribute"):
            if existing.get("name") == attr_name:
                attr_el = existing
                break
        if attr_el is None:
            attr_el = etree.SubElement(target_xp, "attribute", name=attr_name)

        if attr_val == "__remove__":
            attr_el.text = None
        else:
            attr_el.text = str(attr_val)

    def _create_custom_field(self, model, spec):
        ir_model = request.env["ir.model"].sudo().search([("model", "=", model)], limit=1)
        if not ir_model:
            raise UserError(_("Model '%s' not found.", model))

        label = (spec.get("label") or "").strip() or "New Field"
        ttype = spec.get("ttype") or "char"
        base_slug = _slugify(label)[:45]
        fname = f"x_studio_{base_slug}"
        idx = 1
        Fields = request.env["ir.model.fields"].sudo()
        while Fields.search_count([("model_id", "=", ir_model.id), ("name", "=", fname)]):
            idx += 1
            fname = f"x_studio_{base_slug}_{idx}"

        vals = {
            "name": fname,
            "model_id": ir_model.id,
            "field_description": label,
            "state": "manual",
            "readonly": bool(spec.get("field_readonly")),
            "required": bool(spec.get("field_required")),
        }

        related_path = (spec.get("related") or "").strip()
        if ttype == "related" or related_path:
            if not related_path:
                raise UserError(_("Related field path is required (e.g. partner_id.phone)."))
            # Resolve target leaf field type
            curr_model = request.env[model]
            parts = related_path.split(".")
            leaf_field = None
            for i, part in enumerate(parts):
                if part not in curr_model._fields:
                    raise UserError(_("Invalid related field '%s' on %s.", part, curr_model._name))
                fld = curr_model._fields[part]
                if i < len(parts) - 1:
                    if not fld.comodel_name:
                        raise UserError(_("Field '%s' is not relational.", part))
                    curr_model = request.env[fld.comodel_name]
                else:
                    leaf_field = fld
            vals["ttype"] = leaf_field.type
            vals["related"] = related_path
            vals["store"] = bool(spec.get("store", False))
            vals["readonly"] = True
            if leaf_field.comodel_name:
                vals["relation"] = leaf_field.comodel_name
            if leaf_field.type == "selection":
                sel_list = leaf_field.selection(curr_model) if callable(leaf_field.selection) else (leaf_field.selection or [])
                vals["selection_ids"] = [
                    (0, 0, {"value": str(k), "name": str(v), "sequence": idx_s * 10})
                    for idx_s, (k, v) in enumerate(sel_list, 1)
                ]
        elif ttype == "selection":
            vals["ttype"] = "selection"
            raw_opts = spec.get("selection_options") or ""
            sel_cmds = []
            for s_idx, line in enumerate(raw_opts.splitlines(), 1):
                line = line.strip()
                if not line:
                    continue
                if ":" in line:
                    k, v = line.split(":", 1)
                    k, v = k.strip(), v.strip()
                else:
                    k, v = _slugify(line), line
                sel_cmds.append((0, 0, {"value": k, "name": v, "sequence": s_idx * 10}))
            if not sel_cmds:
                sel_cmds = [(0, 0, {"value": "option_1", "name": "Option 1", "sequence": 10})]
            vals["selection_ids"] = sel_cmds
        elif ttype in ("many2one", "many2many", "one2many"):
            relation = (spec.get("relation") or "").strip()
            if not relation or relation not in request.env:
                raise UserError(_("Target model '%s' does not exist.", relation))
            vals["ttype"] = ttype
            vals["relation"] = relation
            if ttype == "many2one":
                vals["on_delete"] = "set null"
            elif ttype == "many2many":
                m1 = model.replace(".", "_")[:18]
                m2 = relation.replace(".", "_")[:18]
                rel_tbl = f"x_{m1}_{m2}_{_slugify(base_slug)[:12]}_rel"
                vals["relation_table"] = rel_tbl[:63]
                vals["column1"] = f"{m1}_id"[:63]
                vals["column2"] = f"{m2}_id"[:63]
            elif ttype == "one2many":
                inv = (spec.get("relation_field") or "").strip()
                if not inv or inv not in request.env[relation]._fields:
                    raise UserError(_("Inverse Many2one field '%s' not found on %s.", inv, relation))
                vals["relation_field"] = inv
        elif ttype == "monetary":
            vals["ttype"] = "monetary"
            if "currency_id" in request.env[model]._fields:
                vals["currency_field"] = "currency_id"
            elif "company_currency_id" in request.env[model]._fields:
                vals["currency_field"] = "company_currency_id"
            else:
                # Fallback to float if model has no currency field
                vals["ttype"] = "float"
        else:
            vals["ttype"] = ttype

        field_rec = Fields.create(vals)
        return field_rec

    def _build_field_element(self, field_name, attrs=None):
        el = etree.Element("field", name=field_name)
        for k, v in (attrs or {}).items():
            if v not in (None, "", "__reset__", "__remove__"):
                el.set(k, str(v))
        return el

    @http.route("/ngminhat_taycat_studio/apply_edit", type="json", auth="user")
    def apply_edit(self, model, view_id, view_type, operation, payload=None):
        self._check_system()
        payload = payload or {}
        if model not in request.env:
            return {"error": _("Model '%s' does not exist.", model)}

        try:
            with request.env.cr.savepoint():
                res = request.env[model].get_view(view_id or False, view_type)
                base_view_id = res["id"]

                if operation == "undo":
                    hist = request.env["ngminhat.taycat.studio.history"].search(
                        [("view_id", "=", base_view_id)], order="id desc", limit=1
                    )
                    if not hist:
                        return {"error": _("Nothing to undo.")}
                    studio_view = hist.studio_view_id
                    self._write_arch_all_langs(studio_view, hist.arch_db)
                    hist.unlink()
                    request.env.registry.clear_cache()
                    request.env[model].get_view(base_view_id, view_type)
                    return self._build_view_payload(model, base_view_id, view_type)

                if operation == "reset_view":
                    studio_view = self._get_studio_view(base_view_id)
                    if studio_view:
                        request.env["ngminhat.taycat.studio.history"].search([("view_id", "=", base_view_id)]).unlink()
                        studio_view.unlink()
                    request.env.registry.clear_cache()
                    return self._build_view_payload(model, base_view_id, view_type)

                studio_view = self._get_or_create_studio_view(model, base_view_id, view_type)
                self._snapshot_history(base_view_id, studio_view)
                studio_root = self._parse_studio_arch(studio_view)

                if operation == "set_attributes":
                    xpath = payload["xpath"]
                    for attr_name, attr_val in (payload.get("attrs") or {}).items():
                        self._apply_attr_to_studio_root(studio_root, xpath, attr_name, attr_val)

                elif operation == "add_new_field":
                    target_xpath = payload["target_xpath"]
                    position = payload.get("position", "after")
                    field_spec = payload.get("field_spec") or {}
                    field_rec = self._create_custom_field(model, field_spec)
                    field_attrs = {}
                    for k in ("string", "readonly", "required", "invisible", "column_invisible", "optional", "widget", "sum", "force_save"):
                        if field_spec.get(k) not in (None, "", False):
                            field_attrs[k] = field_spec[k]
                    if field_spec.get("ttype") == "many2many" and "widget" not in field_attrs:
                        field_attrs["widget"] = "many2many_tags"
                    if view_type == "list" and "optional" not in field_attrs:
                        field_attrs["optional"] = "show"
                    xp = etree.SubElement(studio_root, "xpath", expr=target_xpath, position=position)
                    xp.append(self._build_field_element(field_rec.name, field_attrs))

                elif operation == "add_existing_field":
                    target_xpath = payload["target_xpath"]
                    position = payload.get("position", "after")
                    field_name = payload["field_name"]
                    if field_name not in request.env[model]._fields:
                        raise UserError(_("Field '%s' does not exist on %s.", field_name, model))
                    field_attrs = dict(payload.get("attrs") or {})
                    if view_type == "list" and "optional" not in field_attrs:
                        field_attrs["optional"] = "show"
                    xp = etree.SubElement(studio_root, "xpath", expr=target_xpath, position=position)
                    xp.append(self._build_field_element(field_name, field_attrs))

                elif operation == "add_page":
                    target_xpath = payload["target_xpath"]
                    position = payload.get("position", "inside")
                    title = (payload.get("string") or "New Tab").strip()
                    slug = _slugify(title)[:20]
                    xp = etree.SubElement(studio_root, "xpath", expr=target_xpath, position=position)
                    page = etree.SubElement(xp, "page", string=title, name=f"studio_page_{slug}")
                    etree.SubElement(page, "group")

                elif operation == "add_group":
                    target_xpath = payload["target_xpath"]
                    position = payload.get("position", "inside")
                    title = (payload.get("string") or "").strip()
                    xp = etree.SubElement(studio_root, "xpath", expr=target_xpath, position=position)
                    attrs = {"name": f"studio_group_{_slugify(title)[:20]}"}
                    if title:
                        attrs["string"] = title
                    etree.SubElement(xp, "group", **attrs)

                elif operation == "move_node":
                    source_xpath = payload["source_xpath"]
                    target_xpath = payload["target_xpath"]
                    position = payload.get("position", "after")
                    if source_xpath == target_xpath:
                        raise UserError(_("Cannot move an element onto itself."))
                    xp = etree.SubElement(studio_root, "xpath", expr=target_xpath, position=position)
                    etree.SubElement(xp, "xpath", expr=source_xpath, position="move")

                elif operation == "remove_node":
                    xpath = payload["xpath"]
                    removed_local = False
                    if xpath.startswith("//field[@name='") and xpath.endswith("']"):
                        fname = xpath[len("//field[@name='") : -2]
                        for node in list(studio_root.xpath(f".//field[@name='{fname}']")):
                            parent = node.getparent()
                            if parent is not None and parent.tag == "xpath" and parent.get("position") != "attributes":
                                parent.remove(node)
                                if len(parent) == 0 and parent.getparent() is not None:
                                    parent.getparent().remove(parent)
                                removed_local = True
                    if not removed_local:
                        etree.SubElement(studio_root, "xpath", expr=xpath, position="replace")

                elif operation == "delete_custom_field":
                    field_id = int(payload["field_id"])
                    fld = request.env["ir.model.fields"].sudo().browse(field_id)
                    if not fld.exists() or fld.state != "manual":
                        raise UserError(_("Only manual custom fields can be deleted."))
                    fname = fld.name
                    # Clean all ngminhat_taycat_studio / __custom__ views referencing this field
                    studio_views = request.env["ir.ui.view"].with_context(active_test=False).search([
                        ("model", "=", model),
                        ("key", "like", STUDIO_KEY_PREFIX + "%"),
                    ])
                    custom_view_ids = request.env["ir.model.data"].sudo().search([
                        ("model", "=", "ir.ui.view"),
                        ("module", "=", "__custom__"),
                    ]).mapped("res_id")
                    if custom_view_ids:
                        studio_views |= request.env["ir.ui.view"].with_context(active_test=False).browse(custom_view_ids).filtered(
                            lambda v: v.exists() and v.model == model
                        )
                    for sv in studio_views:
                        sroot = self._parse_studio_arch(sv)
                        for n in list(sroot.xpath(f".//field[@name='{fname}']")):
                            p = n.getparent()
                            if p is not None:
                                p.remove(n)
                                if p.tag == "xpath" and len(p) == 0 and p.getparent() is not None:
                                    p.getparent().remove(p)
                        for xp in list(sroot.findall("xpath")):
                            if f"@name='{fname}'" in (xp.get("expr") or ""):
                                sroot.remove(xp)
                        self._write_arch_all_langs(sv, etree.tostring(sroot, encoding="unicode", pretty_print=True))
                    # Clear history snapshots that still reference the deleted field
                    request.env["ngminhat.taycat.studio.history"].search([("view_id", "=", base_view_id)]).unlink()
                    fld.unlink()
                    request.env.registry.clear_cache()
                    request.env[model].get_view(base_view_id, view_type)
                    return self._build_view_payload(model, base_view_id, view_type)

                else:
                    raise UserError(_("Unknown Studio operation: %s", operation))

                self._save_and_validate(model, base_view_id, view_type, studio_view, studio_root)
                return self._build_view_payload(model, base_view_id, view_type)
        except (UserError, ValidationError, AccessError) as e:
            return {"error": str(e)}
        except Exception as e:
            return {"error": str(e)}

    # ------------------------------------------------------------------
    # Home Menu & App Builder endpoints
    # ------------------------------------------------------------------
    @http.route("/ngminhat_taycat_studio/get_home_data", type="json", auth="user")
    def get_home_data(self):
        is_system = request.env.user.has_group("base.group_system")
        ICP = request.env["ir.config_parameter"].sudo()
        bg_style = ICP.get_param("ngminhat_taycat_studio.home_bg_style", "linear-gradient(135deg, #2b2640 0%, #4b3b6b 50%, #714b67 100%)")
        bg_image = ICP.get_param("ngminhat_taycat_studio.home_bg_image", "")

        apps = []
        if is_system:
            # Show all root menus including inactive ones when in Studio management
            root_menus = request.env["ir.ui.menu"].with_context(active_test=False).sudo().search(
                [("parent_id", "=", False)], order="sequence, id"
            )
            web_menus = request.env["ir.ui.menu"].load_web_menus(request.session.debug)
            for m in root_menus:
                wm = web_menus.get(m.id, {})
                apps.append(
                    {
                        "id": m.id,
                        "name": m.name,
                        "sequence": m.sequence,
                        "active": m.active,
                        "actionID": wm.get("actionID") or False,
                        "webIcon": m.web_icon or "",
                        "webIconData": wm.get("webIconData") or "/web/static/img/default_icon_app.png",
                        "child_count": len(m.child_id),
                        "has_action": bool(wm.get("actionID") or m.action),
                    }
                )
        else:
            web_menus = request.env["ir.ui.menu"].load_web_menus(request.session.debug)
            root = web_menus.get("root", {})
            for mid in root.get("children", []):
                wm = web_menus.get(mid)
                if wm:
                    apps.append(
                        {
                            "id": wm["id"],
                            "name": wm["name"],
                            "sequence": 10,
                            "active": True,
                            "actionID": wm.get("actionID") or False,
                            "webIcon": wm.get("webIcon") or "",
                            "webIconData": wm.get("webIconData") or "/web/static/img/default_icon_app.png",
                            "child_count": len(wm.get("children", [])),
                            "has_action": bool(wm.get("actionID")),
                        }
                    )

        return {
            "is_system": is_system,
            "apps": apps,
            "bg_style": bg_style,
            "bg_image": bg_image,
        }

    @http.route("/ngminhat_taycat_studio/save_home_bg", type="json", auth="user")
    def save_home_bg(self, bg_style="", bg_image=""):
        self._check_system()
        ICP = request.env["ir.config_parameter"].sudo()
        ICP.set_param("ngminhat_taycat_studio.home_bg_style", bg_style or "")
        ICP.set_param("ngminhat_taycat_studio.home_bg_image", bg_image or "")
        return {"ok": True}

    @http.route("/ngminhat_taycat_studio/update_app_menu", type="json", auth="user")
    def update_app_menu(self, menu_id, name=None, sequence=None, active=None, web_icon=None, web_icon_data=None):
        self._check_system()
        menu = request.env["ir.ui.menu"].with_context(active_test=False).sudo().browse(int(menu_id))
        if not menu.exists():
            return {"error": _("Menu not found.")}
        vals = {}
        if name is not None and name.strip():
            vals["name"] = name.strip()
        if sequence is not None:
            vals["sequence"] = int(sequence)
        if active is not None:
            vals["active"] = bool(active)
        if web_icon_data:
            vals["web_icon_data"] = web_icon_data
            vals["web_icon"] = False
        elif web_icon is not None:
            vals["web_icon"] = web_icon
            if len(web_icon.split(",")) == 3:
                vals["web_icon_data"] = False
        if vals:
            menu.write(vals)
        request.env.registry.clear_cache()
        return self.get_home_data()

    @http.route("/ngminhat_taycat_studio/create_app", type="json", auth="user")
    def create_app(self, app_name, model_name="", icon_class="fa fa-cubes", icon_color="#FFFFFF", bg_color="#714B67", enable_multi_edit=True):
        self._check_system()
        app_name = (app_name or "").strip()
        if not app_name:
            return {"error": _("App name is required.")}

        try:
            with request.env.cr.savepoint():
                IrModel = request.env["ir.model"].sudo()
                if model_name and model_name in request.env:
                    ir_model = IrModel.search([("model", "=", model_name)], limit=1)
                else:
                    slug = _slugify(app_name)[:35]
                    mname = f"x_{slug}"
                    idx = 1
                    while IrModel.search_count([("model", "=", mname)]):
                        idx += 1
                        mname = f"x_{slug}_{idx}"
                    ir_model = IrModel.create(
                        {
                            "name": app_name,
                            "model": mname,
                            "state": "manual",
                        }
                    )
                    if not request.env["ir.model.fields"].sudo().search_count([("model_id", "=", ir_model.id), ("name", "=", "x_name")]):
                        request.env["ir.model.fields"].sudo().create(
                            {
                                "name": "x_name",
                                "model_id": ir_model.id,
                                "field_description": "Name",
                                "ttype": "char",
                                "state": "manual",
                                "required": True,
                            }
                        )
                    group_user = request.env.ref("base.group_user")
                    request.env["ir.model.access"].sudo().create(
                        {
                            "name": f"access_{mname.replace('.', '_')}_user",
                            "model_id": ir_model.id,
                            "group_id": group_user.id,
                            "perm_read": True,
                            "perm_write": True,
                            "perm_create": True,
                            "perm_unlink": True,
                        }
                    )
                    model_name = mname

                    multi_attr = ' multi_edit="1"' if enable_multi_edit else ""
                    request.env["ir.ui.view"].sudo().create(
                        [
                            {
                                "name": f"{model_name}.list",
                                "model": model_name,
                                "type": "list",
                                "arch_db": f'<list string="{app_name}"{multi_attr}><field name="x_name"/></list>',
                            },
                            {
                                "name": f"{model_name}.form",
                                "model": model_name,
                                "type": "form",
                                "arch_db": f'<form string="{app_name}"><sheet><group><field name="x_name"/></group></sheet></form>',
                            },
                        ]
                    )

                action = request.env["ir.actions.act_window"].sudo().create(
                    {
                        "name": app_name,
                        "res_model": model_name,
                        "view_mode": "list,form",
                    }
                )
                root_menu = request.env["ir.ui.menu"].sudo().create(
                    {
                        "name": app_name,
                        "sequence": 90,
                        "web_icon": f"{icon_class},{icon_color},{bg_color}",
                    }
                )
                request.env["ir.ui.menu"].sudo().create(
                    {
                        "name": app_name,
                        "parent_id": root_menu.id,
                        "action": f"ir.actions.act_window,{action.id}",
                        "sequence": 10,
                    }
                )
                request.env.registry.clear_cache()
                return self.get_home_data()
        except Exception as e:
            return {"error": str(e)}

    @http.route("/ngminhat_taycat_studio/login_bg", type="http", auth="public", readonly=True)
    def login_bg(self):
        img_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static", "src", "img")
        for fname in (
            "login_bg.jpg", "login_bg.jpeg", "login_bg.png", "login_bg.webp",
            "login-bg.jpg", "login-bg.jpeg", "login-bg.png", "login-bg.webp",
        ):
            fpath = os.path.join(img_dir, fname)
            if os.path.isfile(fpath):
                mime, _ = mimetypes.guess_type(fpath)
                with open(fpath, "rb") as f:
                    data = f.read()
                return request.make_response(
                    data,
                    headers=[
                        ("Content-Type", mime or "image/jpeg"),
                        ("Cache-Control", "no-cache, must-revalidate"),
                    ],
                )
        fallback_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 900" preserveAspectRatio="none">'
            '<defs><linearGradient id="g" x1="0%" y1="0%" x2="100%" y2="100%">'
            '<stop offset="0%" stop-color="#0b2618"/>'
            '<stop offset="50%" stop-color="#114228"/>'
            '<stop offset="100%" stop-color="#091e13"/>'
            '</linearGradient></defs>'
            '<rect width="1600" height="900" fill="url(#g)"/>'
            '</svg>'
        )
        return request.make_response(
            fallback_svg.encode("utf-8"),
            headers=[
                ("Content-Type", "image/svg+xml"),
                ("Cache-Control", "no-cache, must-revalidate"),
            ],
        )
