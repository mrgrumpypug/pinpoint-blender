# Copyright (c) 2026 Filip Pfeifer, grumpypug.dev
# SPDX-License-Identifier: GPL-3.0-or-later

"""Optional interactive Blender smoke test. Launch via run_viewport_test.py."""

import os
import sys
import traceback
import types
from pathlib import Path

import bpy
from mathutils import Quaternion


if (bpy.app.background or bpy.data.filepath or not os.environ.get("PINPOINT_VIEWPORT_TEST") or
        not {"--factory-startup", "--enable-event-simulate", "--offline-mode"} <= set(sys.argv)):
    raise RuntimeError("Use a fresh interactive factory session with simulated events and offline mode")

path = Path(__file__).with_name("pinpoint_bridge.py")
bridge = types.ModuleType("pinpoint_bridge")
exec(compile(path.read_bytes(), str(path), "exec"), bridge.__dict__)
bridge.request = lambda record: record  # No daemon or real workspace in this smoke test.
draws = []
draw = bridge._draw


def track_draw():
    draw()
    if bridge._pins:
        draws.append(True)


bridge._draw = track_draw
bridge.register()
bpy.context.preferences.view.show_splash = False


def steps():
    win = bpy.context.window
    area = next(a for a in win.screen.areas if a.type == "VIEW_3D")
    region = next(r for r in area.regions if r.type == "WINDOW")
    space = area.spaces.active
    view = space.region_3d
    space.show_region_ui = True
    yield 0.4
    panel = next(r for r in area.regions if r.type == "UI")
    panel.active_panel_category = "Pinpoint"
    settings = bpy.context.window_manager.pinpoint
    settings.slug = "viewport-test"
    settings.comment = "Viewport smoke test"
    xy = {"x": region.x + region.width // 2, "y": region.y + region.height // 2}
    win.event_simulate(type="MOUSEMOVE", value="NOTHING", **xy)
    yield 0.2
    with bpy.context.temp_override(window=win, area=area, region=panel):
        assert bpy.ops.pinpoint.pick("INVOKE_DEFAULT") == {"RUNNING_MODAL"}
    win.event_simulate(type="LEFTMOUSE", value="PRESS", **xy)
    win.event_simulate(type="LEFTMOUSE", value="RELEASE", **xy)
    yield 0.8
    pin = bridge._pins["viewport-test"]
    assert draws and pin["target"]["objectName"] == "Cube"
    graph = bpy.context.evaluated_depsgraph_get()
    point = bridge.anchor(bpy.context.scene.objects["Cube"], pin["target"], graph)
    initial = bridge.projected(region, view, point)
    view.view_rotation = Quaternion((0, 0, 1), 0.7) @ view.view_rotation
    area.tag_redraw()
    yield 0.4
    current = bridge.projected(region, view, point)
    assert (initial - current).length > 1
    with bpy.context.temp_override(window=win, area=area, region=panel):
        assert bpy.ops.pinpoint.view(action="RESTORE", slug="viewport-test") == {"FINISHED"}
    yield 0.4
    assert (initial - bridge.projected(region, view, point)).length < 0.5
    pin["propertyDiff"] = {"transform3d": {"scale": [1.25, 1, 1]}}
    area.tag_redraw()
    yield 0.3
    with bpy.context.temp_override(window=win, area=area, region=panel):
        assert bpy.ops.pinpoint.apply_transform("EXEC_DEFAULT", True, slug="viewport-test") == {"FINISHED"}
    yield 0.4
    assert bpy.context.scene.objects["Cube"].scale.x == 1.25
    with bpy.context.temp_override(window=win, area=area, region=region):
        assert bpy.ops.ed.undo() == {"FINISHED"}
    yield 0.4
    assert bpy.context.scene.objects["Cube"].scale.x == 1
    bridge.unregister()
    assert bridge._draw_handle is None
    print("PINPOINT_VIEWPORT_OK", flush=True)


test = steps()


def tick():
    try:
        return next(test)
    except StopIteration:
        bpy.ops.wm.quit_blender()
        return None
    except Exception:
        traceback.print_exc()
        sys.stderr.flush()
        os._exit(1)  # Test process only. Timer exceptions do not set Blender's exit code.


bpy.app.timers.register(tick, first_interval=0.8)
