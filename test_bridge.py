# Copyright (c) 2026 Filip Pfeifer, grumpypug.dev
# SPDX-License-Identifier: GPL-3.0-or-later

"""Run with a fresh, isolated Blender factory scene. See README.md."""

import json
import os
import sys
import tempfile
import types
import uuid
from pathlib import Path
from unittest.mock import patch

import bpy
from mathutils import Matrix, Quaternion, Vector


path = Path(__file__).with_name("pinpoint_bridge.py")
bridge = types.ModuleType("pinpoint_bridge")
exec(compile(path.read_bytes(), str(path), "exec"), bridge.__dict__)


def expect_error(message, fn, *args):
    try:
        fn(*args)
    except bridge.BridgeError as error:
        assert message.lower() in str(error).lower(), str(error)
    else:
        raise AssertionError("Expected bridge error containing " + message)


def viewport():
    context = bpy.context
    area = next(a for a in context.screen.areas if a.type == "VIEW_3D")
    region = next(r for r in area.regions if r.type == "WINDOW")
    return area, region, area.spaces.active, area.spaces.active.region_3d


def run(workspace):
    if not bpy.app.background or bpy.data.filepath or "--factory-startup" not in sys.argv:
        raise RuntimeError("Run this only in background mode with factory startup")
    bridge.register()
    bridge.register()  # Running the script again replaces its previous registration.
    with patch.dict(os.environ, {"PINPOINT_WORKSPACE": str(path.parent)}), patch.object(
            bridge, "_http", return_value={"ok": True, "workspace": str(path.parent.parent)}) as http:
        expect_error("workspace mismatch", bridge.request, {})
        http.assert_called_once_with(health=True)
    if workspace:
        health = bridge.request(health=True)
        if not health["ok"] or not Path(health["workspace"]).samefile(workspace):
            raise RuntimeError("Pinpoint is serving another workspace")
    elif not bpy.app.online_access:
        expect_error("network access", bridge.request)

    scene = bpy.context.scene
    area, region, space, view = viewport()
    cube = scene.objects["Cube"]
    parent = bpy.data.objects.new("Stand/01", None)
    scene.collection.objects.link(parent)
    cube.parent = parent
    cube.name = "Rotor head"
    cube.scale = (1.2, 0.8, 1)
    cube.rotation_euler.z = 0.23
    graph = bpy.context.evaluated_depsgraph_get()
    center = (region.width / 2, region.height / 2)
    settings = bpy.context.window_manager.pinpoint
    settings.slug = "@invalid/slug"
    settings.tags = "#3d, #metal   3d"
    settings.comment = "Check rotor clearance"
    settings.color = "ochre"
    args = (scene, graph, space, region, view, center, settings)
    expect_error("slug", bridge.capture, *args)
    slug = "blender-test-" + uuid.uuid4().hex[:8]
    settings.slug = "@" + slug
    obj, record = bridge.capture(*args)
    assert obj == cube
    assert record["slug"] == slug
    assert record["tags"] == ["3d", "metal"]
    assert record["color"] == "ochre" and record["comment"] == "Check rotor clearance"
    assert record["geometry"]["before"] == record["geometry"]["after"]
    assert record["geometry"]["before"]["width"] > 0
    target = record["target"]
    assert target["objectPath"] == "/Stand%2F01/Rotor%20head", target
    assert target["faceIndex"] >= 0
    snapshot = target["objectTransform"]
    assert snapshot == {"scale": list(cube.scale), "rotation": list(cube.rotation_euler)}
    assert abs(Vector(target["normal"]).length - 1) < 1e-5
    assert (bridge.anchor(obj, target, graph) - Vector(target["worldPoint"])).length < 1e-4
    assert json.loads(json.dumps(record, allow_nan=False)) == record
    with patch.object(bridge, "request", return_value=[record]):
        bridge.refresh()
    before_invalid = bridge._pins.copy()
    malformed = {**record, "target": {**target, "localPoint": [1, False, 2]}}
    with patch.object(bridge, "request", return_value=[malformed]):
        expect_error("coordinates", bridge.refresh)
    assert bridge._pins == before_invalid
    assert bridge._KEY not in scene and bridge._KEY not in obj
    with patch.object(bridge, "request", side_effect=bridge.BridgeError("refused")):
        expect_error("refused", bridge.publish, scene, obj, record)
    assert bridge._KEY not in scene and bridge._KEY not in obj

    if workspace:
        bridge.publish(scene, obj, record)
        bridge.refresh()
    else:
        with patch.object(bridge, "request", side_effect=[record, [record]]):
            bridge.publish(scene, obj, record)
            bridge.refresh()
    assert bridge._pins[slug]["id"] == record["id"]
    assert scene[bridge._KEY] == target["sceneId"] and obj[bridge._KEY] == target["objectId"]
    assert dict((pin["slug"], item) for pin, item in bridge.scene_pins(scene))[slug] == cube

    # A proposal is data until the user explicitly applies it. Invalid or stale
    # requests are checked before changing either vector.
    proposal = {"scale": [1.25, 1, 0.75], "rotation": [0.125, 0, 0.25]}
    proposed = {**record, "propertyDiff": {"transform3d": proposal}}
    if workspace:
        # Simulate the HUD updating the same record. Check both persisted JSON
        # and a fresh GET through the panel operator before applying anything.
        saved = bridge.request(proposed)
        assert saved["id"] == record["id"] and saved["propertyDiff"] == proposed["propertyDiff"]
        pins = json.loads((workspace / ".pinpoint" / "pins.json").read_text(encoding="utf-8"))
        assert [p for p in pins if p["id"] == record["id"]] == [saved]
        assert bpy.ops.pinpoint.refresh() == {"FINISHED"}
    else:
        with patch.object(bridge, "request", return_value=[proposed]):
            assert bpy.ops.pinpoint.refresh() == {"FINISHED"}
    assert bridge._pins[slug]["propertyDiff"] == proposed["propertyDiff"]
    assert list(cube.scale) == snapshot["scale"]
    assert list(cube.rotation_euler) == snapshot["rotation"]
    invalid = {**record, "propertyDiff": {"transform3d": {"scale": [1, float("inf"), 1]}}}
    expect_error("finite", bridge.proposed_changes, scene, cube, invalid)
    invalid = {**record, "propertyDiff": {"transform3d": {"wireframe": True}}}
    expect_error("only scale", bridge.proposed_changes, scene, cube, invalid)
    anchored = {**proposed, "target": {k: v for k, v in target.items() if k != "objectTransform"}}
    expect_error("missing", bridge.proposed_changes, scene, cube, anchored)
    cube.lock_rotation[0] = True
    assert bpy.ops.pinpoint.apply_transform(slug=slug) == {"CANCELLED"}
    assert list(cube.scale) == snapshot["scale"]
    cube.lock_rotation[0] = False
    cube.rotation_mode = "QUATERNION"
    assert bpy.ops.pinpoint.apply_transform(slug=slug) == {"CANCELLED"}
    assert "objectTransform" not in bridge.capture(*args)[1]["target"]
    cube.rotation_mode = "XYZ"
    cube.rotation_euler = snapshot["rotation"]
    assert bpy.ops.pinpoint.apply_transform(slug=slug) == {"FINISHED"}
    assert list(cube.scale) == proposal["scale"] and list(cube.rotation_euler) == proposal["rotation"]
    assert bridge.proposed_changes(scene, cube, bridge._pins[slug]) == {}
    assert bpy.ops.pinpoint.apply_transform(slug=slug) == {"CANCELLED"}
    cube.scale.x += 1
    assert bpy.ops.pinpoint.apply_transform(slug=slug) == {"CANCELLED"}
    assert cube.scale.x == 2.25
    cube.scale = snapshot["scale"]
    cube.rotation_euler = snapshot["rotation"]
    bpy.context.view_layer.update()

    # Background Blender has a real projection but no GPU for RegionView3D.update().
    # Compose an orbital camera transform with that projection for the reprojection check.
    point = bridge.anchor(obj, target, graph)
    initial = bridge.projected(region, view, point)
    assert (initial - Vector(center)).length < 0.5
    orbit = types.SimpleNamespace(perspective_matrix=view.perspective_matrix @ Matrix.Rotation(0.7, 4, "Z"))
    assert (bridge.projected(region, orbit, point) - initial).length > 1
    cube.name = "Renamed"
    parent.location = (1.5, 0.4, -0.5)
    cube.rotation_euler.x = 0.5
    bpy.context.view_layer.update()
    moved = bridge.anchor(cube, target, graph)
    assert (moved - point).length > 0.5
    assert (bridge.projected(region, view, moved) - initial).length > 1
    view.view_rotation = Quaternion((1, 0, 0), 0.7)
    with bpy.context.temp_override(area=area, region=region):
        assert bpy.ops.pinpoint.view(action="FOCUS", slug=slug) == {"FINISHED"}
        assert (view.view_location - moved).length < 1e-4
        assert bpy.ops.pinpoint.view(action="RESTORE", slug=slug) == {"FINISHED"}
        expected = target["viewBookmark"]
        assert (view.view_location - Vector(expected["location"])).length < 1e-4
        assert abs(view.view_rotation.dot(Quaternion(expected["rotation"]))) > 0.99999

    other = cube.copy()
    scene.collection.objects.link(other)
    assert all(obj is None for pin, obj in bridge.scene_pins(scene) if pin["slug"] == slug)
    assert bpy.ops.pinpoint.apply_transform(slug=slug) == {"CANCELLED"}
    assert other[bridge._KEY] == target["objectId"]
    bpy.data.objects.remove(other, do_unlink=True)

    with tempfile.TemporaryDirectory(prefix="pinpoint-blender-") as directory:
        # A linked ID and its editable local override both stay outside the
        # bridge's mutation boundary even if they have matching UUIDs.
        library = str(Path(directory) / "library.blend")
        bpy.data.libraries.write(library, {cube})
        with bpy.data.libraries.load(library, link=True) as (_, data):
            data.objects = [cube.name]
        linked = data.objects[0]
        scene.collection.objects.link(linked)
        bpy.context.view_layer.update()
        override = linked.override_hierarchy_create(scene, bpy.context.view_layer, do_fully_editable=True)
        assert linked.library and override.override_library
        for item in (linked, override):
            expect_error("local", bridge._identity, item, {item[bridge._KEY]: item})
            expect_error("local", bridge.proposed_changes, scene, item, proposed)
        bpy.data.objects.remove(override, do_unlink=True)
        bpy.data.objects.remove(linked, do_unlink=True)

        file = str(Path(directory) / "fixture.blend")
        bpy.ops.wm.save_as_mainfile(filepath=file, copy=True)
        bpy.ops.wm.open_mainfile(filepath=file, load_ui=False)
        scene = bpy.context.scene
        pin, loaded = next((pin, item) for pin, item in bridge.scene_pins(scene) if pin["slug"] == slug)
        assert loaded.name == "Renamed" and loaded[bridge._KEY] == target["objectId"]
        assert (bridge.anchor(loaded, pin["target"], bpy.context.evaluated_depsgraph_get()) - moved).length < 1e-4
        bpy.data.objects.remove(loaded, do_unlink=True)
        assert next(obj for pin, obj in bridge.scene_pins(scene) if pin["slug"] == slug) is None

    bridge.unregister()
    assert not hasattr(bpy.types.WindowManager, "pinpoint")
    assert not bridge._pins
    print("PINPOINT_BLENDER_OK", slug, "live" if workspace else "isolated")


if __name__ == "__main__":
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if args and (len(args) != 2 or args[0] != "--live"):
        raise RuntimeError("Expected -- --live <temporary daemon workspace>")
    run(Path(args[1]).resolve(strict=True) if args else None)
