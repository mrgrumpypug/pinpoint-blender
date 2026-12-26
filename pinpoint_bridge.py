# Copyright (c) 2026 Filip Pfeifer, grumpypug.dev
# SPDX-License-Identifier: GPL-3.0-or-later

"""Pinpoint 0.2. Run once in Blender's Text Editor or with --python."""

import http.client
import json
import math
import os
from pathlib import Path
import re
import uuid
from urllib.parse import quote

import bpy
from bpy.props import EnumProperty, PointerProperty, StringProperty
from bpy_extras import view3d_utils as view3d
from mathutils import Quaternion, Vector


_KEY = "pinpoint_uuid"
_COLORS = {
    "vermilion": "D94E2A", "cobalt": "2563EB", "ochre": "C88A1E",
    "sage": "2E7D5B", "slate": "525866",
}
_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_pins = {}  # Only JSON survives file loads and undo. Never cache bpy objects.
_draw_handle = None


class BridgeError(Exception):
    pass


def _http(record=None, *, health=False):
    """Direct loopback only. No proxy lookup, redirects or user-provided URLs."""
    if not bpy.app.online_access:
        raise BridgeError("Blender network access is off. See the Pinpoint bridge README.")
    client = http.client.HTTPConnection("127.0.0.1", 47821, timeout=0.5)
    try:
        if record is None:
            client.request("GET", "/health" if health else "/pins")
        else:
            body = json.dumps(record, allow_nan=False).encode("utf-8")
            client.request("POST", "/pins", body, {"Content-Type": "application/json"})
        response = client.getresponse()
        if response.status == 409:
            raise BridgeError("Pin slug already in use. Choose another slug.")
        if not 200 <= response.status < 300:
            raise BridgeError(f"Pinpoint returned HTTP {response.status}")
        return json.loads(response.read())
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise BridgeError("Cannot reach Pinpoint. Start the local daemon and retry.") from exc
    finally:
        client.close()


def request(record=None, *, health=False):
    workspace = os.environ.get("PINPOINT_WORKSPACE")
    if health or workspace:
        info = _http(health=True)
        if workspace:
            # Only resolve the launcher's local path. Never stat a path supplied by a service.
            reported = info.get("workspace") if isinstance(info, dict) and info.get("ok") is True else None
            if not isinstance(reported, str) or Path(reported) != Path(workspace).resolve():
                raise BridgeError("Workspace mismatch. Restart Pinpoint in the matching workspace.")
        if health:
            return info
    return _http(record)


def _vector(value, size=3):
    if (not isinstance(value, (list, tuple)) or len(value) != size or
            any(type(n) not in (int, float) for n in value)):
        raise BridgeError("Invalid pin coordinates")
    try:
        vector = Vector(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise BridgeError("Invalid pin coordinates") from exc
    if not all(math.isfinite(n) for n in vector):
        raise BridgeError("Coordinates must fit Blender's finite float components")
    return vector


def refresh():
    records = request()
    if not isinstance(records, list):
        raise BridgeError("Invalid response from Pinpoint")
    updated = {}
    for pin in records:
        if not isinstance(pin, dict) or not isinstance(pin.get("target"), dict):
            raise BridgeError("Invalid pin in response")
        target = pin["target"]
        if target.get("kind") != "blender-3d" or target.get("version") != 1:
            continue
        if (not isinstance(pin.get("slug"), str) or not _SLUG.fullmatch(pin["slug"]) or
                not all(isinstance(target.get(k), str) and target[k]
                        for k in ("sceneId", "objectId", "objectName", "meshName")) or
                not isinstance(pin.get("color"), str) or pin["color"] not in _COLORS or
                not isinstance(pin.get("comment"), str) or not isinstance(pin.get("tags"), list) or
                not all(isinstance(t, str) for t in pin["tags"]) or not isinstance(pin.get("propertyDiff"), dict) or
                pin.get("status") not in ("open", "resolved")):
            raise BridgeError("Invalid Blender pin in response")
        _vector(target.get("localPoint"))
        updated[pin["slug"]] = pin
    _pins.clear()
    _pins.update(updated)


def _unique(items):
    """An ID copied by Duplicate or Make Single User is ambiguous."""
    result = {}
    for item in items:
        key = item.get(_KEY)
        if isinstance(key, str) and key:
            result[key] = None if key in result else item
    return result


def _identity(item, identifiers):
    if not item.is_editable or item.library or item.override_library:
        raise BridgeError("Pick a local, editable scene and mesh")
    if _KEY not in item:
        return str(uuid.uuid4())
    key = item[_KEY]
    if not isinstance(key, str) or identifiers.get(key) != item:
        raise BridgeError(f"Ambiguous {_KEY} on {item.name}. Remove it from the duplicate.")
    return key


def scene_pins(scene):
    """Resolve by UUID only, including after a rename, file reload or undo."""
    key = scene.get(_KEY)
    if not isinstance(key, str) or not key or not _pins:
        return
    unique_scene = _unique(bpy.data.scenes).get(key) == scene
    objects = _unique(scene.objects) if unique_scene else {}
    for pin in _pins.values():
        target = pin["target"]
        if target["sceneId"] != key:
            continue
        obj = objects.get(target["objectId"])
        if obj and (obj.type != "MESH" or obj.data.name != target["meshName"]):
            obj = None
        yield pin, obj


def anchor(obj, target, depsgraph):
    return obj.evaluated_get(depsgraph).matrix_world @ _vector(target["localPoint"])


def projected(region, view, point):
    xy = view3d.location_3d_to_region_2d(region, view, point)
    if xy is None or not (0 <= xy.x < region.width and 0 <= xy.y < region.height):
        return None
    return xy


def bookmark(space, view):
    return {
        "location": list(view.view_location), "rotation": list(view.view_rotation),
        "distance": view.view_distance, "lens": space.lens,
        "perspective": view.view_perspective,
    }


def restore(space, view, saved):
    location = _vector(saved["location"])
    rotation = Quaternion(_vector(saved["rotation"], 4))
    mode = saved["perspective"]
    if (mode not in {"PERSP", "ORTHO", "CAMERA"} or not rotation.magnitude or
            not all(math.isfinite(saved[k]) for k in ("distance", "lens")) or
            saved["distance"] < 0 or saved["lens"] <= 0):
        raise BridgeError("Invalid view bookmark")
    if mode == "CAMERA" and space.camera is None:
        raise BridgeError("The camera is unavailable")
    view.view_perspective = "PERSP"
    space.lens = saved["lens"]
    view.view_location = location
    view.view_rotation = rotation.normalized()
    view.view_distance = saved["distance"]
    view.view_perspective = mode


def _geometry(region, view, obj, xy):
    # Blender pixels have a bottom-left origin. PinRecord has a top-left origin.
    points = [view3d.location_3d_to_region_2d(region, view, obj.matrix_world @ Vector(v))
              for v in obj.bound_box]
    if any(p is None for p in points):
        # A box crossing the camera plane has no finite projection. Anchor at the hit.
        points = [Vector(xy)]
    x0, x1 = min(p.x for p in points), max(p.x for p in points)
    y0, y1 = min(p.y for p in points), max(p.y for p in points)
    rect = {"x": x0, "y": region.height - y1, "width": x1 - x0, "height": y1 - y0}
    return {
        "before": rect, "after": rect.copy(), "delta": dict.fromkeys(rect, 0),
        "handlesUsed": [],
        "viewport": {"width": region.width, "height": region.height, "scrollX": 0, "scrollY": 0},
    }


def capture(scene, depsgraph, space, region, view, xy, settings):
    """Raycast without writing IDs or changing Blender's active object."""
    slug = settings.slug.strip().removeprefix("@")
    tags = list(dict.fromkeys(t.removeprefix("#") for t in re.split(r"[,\s]+", settings.tags.strip()) if t))
    if (slug and not _SLUG.fullmatch(slug)) or any(not _SLUG.fullmatch(t) for t in tags):
        raise BridgeError("Use lowercase letters, digits and internal hyphens for slugs and tags")
    origin = view3d.region_2d_to_origin_3d(region, view, xy)
    direction = view3d.region_2d_to_vector_3d(region, view, xy)
    hit, world, normal, face, obj, matrix = scene.ray_cast(depsgraph, origin, direction)
    if not hit or obj.type != "MESH" or face < 0 or not normal.length:
        raise BridgeError("Pick a visible mesh face")
    evaluated = obj.evaluated_get(depsgraph)
    if (scene.objects.get(obj.name) != obj or not obj.visible_get(viewport=space)
            or evaluated.matrix_world != matrix):
        raise BridgeError("Choose a visible mesh directly, outside an instance")
    try:
        local = matrix.inverted() @ world
    except ValueError as exc:
        raise BridgeError("Mesh transform is singular") from exc
    pin_id = str(uuid.uuid4())
    chain = []
    current = obj
    while current:
        chain.append(quote(current.name, safe=""))
        current = current.parent
    target = {
        "kind": "blender-3d", "version": 1,
        "sceneName": scene.name, "sceneId": _identity(scene, _unique(bpy.data.scenes)),
        "objectName": obj.name, "objectId": _identity(obj, _unique(scene.objects)),
        "objectPath": "/" + "/".join(reversed(chain)), "meshName": obj.data.name,
        "faceIndex": face, "worldPoint": list(world), "localPoint": list(local),
        "normal": list(normal.normalized()), "viewBookmark": bookmark(space, view),
    }
    if obj.mode == "OBJECT" and obj.rotation_mode == "XYZ":
        target["objectTransform"] = {"scale": list(obj.scale), "rotation": list(obj.rotation_euler)}
    return obj, {
        "id": pin_id, "slug": slug or "blender-" + pin_id[:8], "status": "open",
        "color": settings.color, "tags": tags, "comment": settings.comment,
        "target": target, "geometry": _geometry(region, view, evaluated, xy), "propertyDiff": {},
    }


def publish(scene, obj, record):
    target = record["target"]
    saved = request(record)
    if not isinstance(saved, dict) or saved.get("id") != record["id"] or saved.get("slug") != record["slug"]:
        raise BridgeError("The daemon did not confirm the saved pin")
    if _KEY not in scene:
        scene[_KEY] = target["sceneId"]
    if _KEY not in obj:
        obj[_KEY] = target["objectId"]
    _pins[record["slug"]] = record


def _proposal(pin):
    values = pin.get("propertyDiff", {}).get("transform3d", {})
    if not isinstance(values, dict) or set(values) - {"scale", "rotation"}:
        raise BridgeError("Only scale and XYZ rotation are supported")
    return {name: _vector(vector) for name, vector in values.items()}


def proposed_changes(scene, obj, pin):
    """Only apply to the original snapshot. A matching result needs no change."""
    snapshot = pin["target"].get("objectTransform")
    if obj is None or not isinstance(snapshot, dict):
        raise BridgeError("Detached pin or missing XYZ transform snapshot")
    if (obj.mode != "OBJECT" or obj.rotation_mode != "XYZ"
            or any(not item.is_editable or item.library or item.override_library for item in (scene, obj))):
        raise BridgeError("Requires a local mesh in Object Mode using XYZ Euler")
    proposal = _proposal(pin)
    fields = {"scale": ("scale", obj.lock_scale), "rotation": ("rotation_euler", obj.lock_rotation)}
    original = {key: _vector(snapshot.get(key)) for key in fields}
    if all(tuple(getattr(obj, prop)) == tuple(proposal.get(key, original[key]))
           for key, (prop, _) in fields.items()):
        return {}
    changes = {}
    for key, (prop, locks) in fields.items():
        current = tuple(getattr(obj, prop))
        if current != tuple(original[key]):
            raise BridgeError("Transform changed since capture. Pick a fresh pin.")
        if key in proposal and current != tuple(proposal[key]):
            if obj.is_property_readonly(prop) or any(
                lock and current[i] != proposal[key][i] for i, lock in enumerate(locks)
            ):
                raise BridgeError("A proposed axis is locked")
            changes[prop] = proposal[key]
    return changes


class PINPOINT_OT_apply(bpy.types.Operator):
    bl_idname = "pinpoint.apply_transform"
    bl_label = "Apply transform"
    bl_description = "Apply the proposed local transform to this mesh. Undo with Ctrl Z"
    bl_options = {"UNDO"}
    slug: StringProperty()

    def execute(self, context):
        if context.mode != "OBJECT":
            self.report({"WARNING"}, "Switch to Object Mode first")
            return {"CANCELLED"}
        for pin, obj in scene_pins(context.scene):
            if pin["slug"] != self.slug:
                continue
            try:
                changes = proposed_changes(context.scene, obj, pin)
            except BridgeError as exc:
                self.report({"WARNING"}, str(exc))
                return {"CANCELLED"}
            if not changes:
                return {"CANCELLED"}
            for name, values in changes.items():
                setattr(obj, name, tuple(values))
            _redraw(context)
            return {"FINISHED"}
        self.report({"WARNING"}, "Pin is no longer available")
        return {"CANCELLED"}


def _draw():
    import blf
    context = bpy.context
    if not _pins or not context.scene or not context.region_data:
        return
    graph = context.evaluated_depsgraph_get()
    font = 0
    blf.size(font, 14)
    blf.enable(font, blf.SHADOW)
    blf.shadow(font, 5, 0.0, 0.0, 0.0, 1.0)
    try:
        for pin, obj in scene_pins(context.scene):
            if obj is None or not obj.visible_get(viewport=context.space_data):
                continue
            xy = projected(context.region, context.region_data, anchor(obj, pin["target"], graph))
            if xy is None:
                continue
            rgb = bytes.fromhex(_COLORS[pin["color"]])
            blf.color(font, *(n / 255 for n in rgb), 1.0)
            blf.position(font, xy.x - 6, xy.y - 5, 0)
            blf.draw(font, "●")
            blf.color(font, 0.95, 0.945, 0.925, 1.0)
            blf.position(font, xy.x + 7, xy.y - 5, 0)
            blf.draw(font, "@" + pin["slug"])
    finally:
        blf.disable(font, blf.SHADOW)


def _redraw(context):
    for window in context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


class PINPOINT_PG_settings(bpy.types.PropertyGroup):
    slug: StringProperty(name="Slug", description="Leave blank for a unique slug")
    color: EnumProperty(name="Color", items=[(k, k.title(), "") for k in _COLORS])
    tags: StringProperty(name="Tags", default="3d", description="Separate tags with commas or spaces")
    comment: StringProperty(name="Comment")


class PINPOINT_OT_pick(bpy.types.Operator):
    bl_idname = "pinpoint.pick"
    bl_label = "Pick surface"
    bl_description = "Click a mesh to save a pin and assign persistent scene and object IDs"
    bl_options = {"UNDO"}

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == "VIEW_3D"

    def invoke(self, context, event):
        if context.space_data.region_quadviews:
            self.report({"WARNING"}, "Switch to a single 3D view before picking")
            return {"CANCELLED"}
        context.window_manager.modal_handler_add(self)
        context.area.header_text_set("Pinpoint    Click a mesh to pin    Esc to cancel")
        context.window.cursor_modal_set("CROSSHAIR")
        return {"RUNNING_MODAL"}

    def cancel(self, context):
        context.window.cursor_modal_restore()
        if context.area:
            context.area.header_text_set(None)

    def modal(self, context, event):
        if event.type in {"ESC", "RIGHTMOUSE", "WINDOW_DEACTIVATE"} or not self.poll(context):
            self.cancel(context)
            return {"CANCELLED"}
        if event.type != "LEFTMOUSE" or event.value != "PRESS":
            return {"PASS_THROUGH"}
        self.cancel(context)
        region = next((r for r in context.area.regions if r.type == "WINDOW"), None)
        # A floating toolbar or sidebar can overlap the WINDOW rectangle.
        if region is None or any(
            r.type in {"TOOLS", "UI", "HEADER", "TOOL_HEADER", "ASSET_SHELF"}
            and r.width > 1 and r.height > 1
            and r.x <= event.mouse_x < r.x + r.width and r.y <= event.mouse_y < r.y + r.height
            for r in context.area.regions
        ):
            return {"CANCELLED"}
        xy = event.mouse_x - region.x, event.mouse_y - region.y
        if not (0 <= xy[0] < region.width and 0 <= xy[1] < region.height):
            return {"CANCELLED"}
        settings = context.window_manager.pinpoint
        try:
            space = context.space_data
            obj, pin = capture(context.scene, context.evaluated_depsgraph_get(), space,
                               region, space.region_3d, xy, settings)
            publish(context.scene, obj, pin)
        except BridgeError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        settings.slug = ""
        settings.comment = ""
        _redraw(context)
        self.report({"INFO"}, "Saved @" + pin["slug"])
        return {"FINISHED"}


class PINPOINT_OT_refresh(bpy.types.Operator):
    bl_idname = "pinpoint.refresh"
    bl_label = "Refresh"
    bl_description = "Read pins from the local Pinpoint workspace"

    def execute(self, context):
        try:
            refresh()
        except BridgeError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        _redraw(context)
        self.report({"INFO"}, f"Loaded {len(_pins)} Blender pins")
        return {"FINISHED"}


class PINPOINT_OT_view(bpy.types.Operator):
    bl_idname = "pinpoint.view"
    bl_label = "View pin"
    slug: StringProperty()
    action: EnumProperty(items=[("FOCUS", "Focus", ""), ("RESTORE", "Restore view", ""),
                                ("COPY", "Copy mention", "")])

    def execute(self, context):
        for pin, obj in scene_pins(context.scene):
            if pin["slug"] != self.slug:
                continue
            if self.action == "COPY":
                context.window_manager.clipboard = "@" + self.slug
                return {"FINISHED"}
            if obj is None:
                break
            if not context.area or context.area.type != "VIEW_3D" or context.space_data.region_quadviews:
                self.report({"WARNING"}, "Switch to a single 3D view first")
                return {"CANCELLED"}
            space = context.space_data
            view = space.region_3d
            if self.action == "RESTORE":
                try:
                    restore(space, view, pin["target"]["viewBookmark"])
                except (KeyError, TypeError, ValueError, BridgeError) as exc:
                    self.report({"ERROR"}, str(exc))
                    return {"CANCELLED"}
            else:
                if view.view_perspective == "CAMERA":
                    view.view_perspective = "PERSP"
                view.view_location = anchor(obj, pin["target"], context.evaluated_depsgraph_get())
            _redraw(context)
            return {"FINISHED"}
        self.report({"WARNING"}, "Detached pin. Check the original scene and mesh.")
        return {"CANCELLED"}


class PINPOINT_PT_panel(bpy.types.Panel):
    bl_label = "Pinpoint"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Pinpoint"

    def draw(self, context):
        layout = self.layout
        settings = context.window_manager.pinpoint
        if not bpy.app.online_access:
            layout.label_multiline(text="Network access is off. Pinpoint uses a local connection.", icon="INFO")
        for name in ("slug", "color", "tags", "comment"):
            layout.prop(settings, name)
        pick = layout.row()
        pick.enabled = bpy.app.online_access
        pick.operator("pinpoint.pick", icon="EYEDROPPER")
        layout.separator()
        refresh_row = layout.row()
        refresh_row.enabled = bpy.app.online_access
        refresh_row.operator("pinpoint.refresh", icon="FILE_REFRESH")
        pins = list(scene_pins(context.scene))
        if not pins:
            layout.label(text="No pins in this scene")
        for pin, obj in pins:
            box = layout.box()
            row = box.row(align=True)
            row.label(text="@" + pin["slug"], icon="CHECKMARK" if pin["status"] == "resolved" else "PINNED")
            copy = row.operator("pinpoint.view", text="", icon="COPYDOWN")
            copy.slug, copy.action = pin["slug"], "COPY"
            if obj is None:
                box.label(text="Detached · " + pin["target"]["objectName"], icon="ERROR")
            else:
                box.label(text=obj.name, icon="MESH_DATA")
            if pin["comment"]:
                box.label_multiline(text=pin["comment"])
            if pin["tags"]:
                box.label(text=" ".join("#" + tag for tag in pin["tags"]))
            actions = box.row(align=True)
            actions.enabled = obj is not None
            for action, text in (("FOCUS", "Focus"), ("RESTORE", "Restore view")):
                button = actions.operator("pinpoint.view", text=text)
                button.slug, button.action = pin["slug"], action
            if obj is not None and pin.get("propertyDiff", {}).get("transform3d"):
                try:
                    changes = proposed_changes(context.scene, obj, pin)
                except BridgeError as exc:
                    box.label_multiline(text=str(exc), icon="INFO")
                    continue
                for field, values in changes.items():
                    label = "Scale" if field == "scale" else "XYZ (rad)"
                    box.label(text=label + "  " + "   ".join(f"{n:.4g}" for n in values))
                if changes:
                    box.operator("pinpoint.apply_transform").slug = pin["slug"]
                else:
                    box.label(text="Matches proposal", icon="CHECKMARK")


_CLASSES = (PINPOINT_PG_settings, PINPOINT_OT_pick, PINPOINT_OT_refresh, PINPOINT_OT_apply,
            PINPOINT_OT_view, PINPOINT_PT_panel)


def unregister():
    global _draw_handle
    if getattr(bpy, "_pinpoint_unregister", None) is not unregister:
        return
    if _draw_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_draw_handle, "WINDOW")
        _draw_handle = None
    del bpy.types.WindowManager.pinpoint
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
    del bpy._pinpoint_unregister
    _pins.clear()


def register():
    global _draw_handle
    previous = getattr(bpy, "_pinpoint_unregister", None)
    if previous:
        previous()
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.WindowManager.pinpoint = PointerProperty(type=PINPOINT_PG_settings)
    if not bpy.app.background:
        _draw_handle = bpy.types.SpaceView3D.draw_handler_add(_draw, (), "WINDOW", "POST_PIXEL")
    bpy._pinpoint_unregister = unregister


if __name__ == "__main__":
    register()
