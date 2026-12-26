# Pinpoint for Blender

Pin a note to a mesh face, orbit the model and find the same spot again. Review a proposed scale or rotation in the 3D Viewport, apply it with one click and undo it with Ctrl+Z.

[Setup](#setup) · [Pick a surface](#pick-a-surface) · [Review a change](#review-a-change) · [Tests](#tests)

This is a session script for an existing Blender installation. It talks to the [Pinpoint v0.2 local host](https://github.com/mrgrumpypug/pinpoint) over loopback. Tested with Blender 5.3 on Windows. The panel works without an AI account, MCP client or additional Python packages.

## Setup

Place the two checkouts side by side as `pinpoint/` and `pinpoint-blender/`. Follow the [Pinpoint setup instructions](https://github.com/mrgrumpypug/pinpoint#readme) to install its dependencies. From the **Pinpoint** checkout, run

```sh
pnpm blender --online-mode
```

The launcher opens the panel script in Blender and starts the local host if needed. If a matching host is already running, it reuses that workspace. For other locations set `PINPOINT_BLENDER_BRIDGE` to the absolute path of `pinpoint_bridge.py`. Set `BLENDER_BIN` to the Blender executable if the launcher cannot find it.

Blender's `--online-mode` permits network access for the entire Blender session. With network access already enabled, use `pnpm blender` to keep your current preference. The panel itself only calls `127.0.0.1:47821`. It never follows redirects or uses a proxy. Opening the script does not trigger a network request.

### Start manually

Start `pnpm desktop` or `pnpm playground` from the Pinpoint checkout. From this checkout run

```sh
blender --online-mode --python pinpoint_bridge.py
```

Alternatively, open `pinpoint_bridge.py` in Blender's **Text Editor** and choose **Run Script**. In an existing session Blender must already allow network access for the panel to connect. Start Blender with `PINPOINT_WORKSPACE` set to the absolute project directory to make the panel verify the host's workspace before each read or write. Without this variable the active local host determines where your notes go.

## Pick a surface

1. In a single 3D Viewport, press **N** and open the **Pinpoint** tab. Try a local cube in Object Mode first.
2. Name your note `rim-clearance` or leave the slug blank for a generated name. Choose a color, add tags such as `#3d #fit` and write a comment.
3. Choose **Pick surface** and left-click a visible mesh face. Right-click or Esc cancels. A colored marker and `@rim-clearance` appear at the hit.
4. Orbit or move the object. **Focus** centers the current view on the anchor. **Restore view** recalls the recorded view location, orientation, distance, lens and projection. The copy button puts the mention on your clipboard.
5. Save your scene in Blender to retain its new IDs. In another session load the script again, open the scene and choose **Refresh**.

The host saves the note as soon as the pick succeeds. The panel assigns a `pinpoint_uuid` custom property to the local scene and object only after the host accepts the record. It never saves your .blend file. Blender Undo affects local edits, including newly assigned IDs. It cannot remove a note already saved by the host.

## Review a change

Choose **Pins → @rim-clearance → Properties** in Pinpoint. For a local mesh captured in Object Mode using **XYZ Euler**, edit scale or rotation and save the pin. The editor displays degrees. The stored absolute object-local rotation and the Blender proposal readout use radians.

In Blender choose **Refresh**, review the numbers and select **Apply transform**. Refresh only loads records. Apply changes the matching object in memory and leaves the file unsaved. **Matches proposal** confirms the current transform already agrees. Use Ctrl+Z to undo. Save in Blender when ready.

The panel checks the original scale and rotation before applying. Changed transforms, locked axes that would change, linked objects, library overrides, missing snapshots and ambiguous IDs block edits. Capture a fresh pin after intentional changes. There is no remote command execution, material editing or automatic file write.

## What stays attached

| Situation | Behavior |
| --- | --- |
| Orbit, object rename, parent transform or scene reload with saved IDs | The anchor uses its object-local point and current evaluated world matrix. |
| Different scene | The panel shows only pins for the current scene ID. |
| Object missing, mesh data renamed or duplicated IDs | The note can become detached. Restore the original IDs and mesh data name. After duplicating an object or scene, remove `pinpoint_uuid` from the **copy** in its custom properties before picking a new point. |
| Changed topology or deforming mesh | A local point tracks a rigid object transform. Pick again if the actual surface moves relative to its local coordinates. Markers do not perform occlusion tests. |
| Instances or quad view | Pick a directly visible mesh in a single view. Camera projection uses the currently available camera. |

The host stores names and IDs, parent path, mesh and face, world and local hit coordinates, surface normal, viewport bounds, view bookmark, available transform snapshot and note fields. This is semantic scene data. No screenshot or mesh file is sent. **Refresh** retrieves the workspace pin list and retains Blender records for display. Review the host and workspace before opening sensitive projects.

## Tests

Run the first two commands from this checkout. The background test uses a disposable factory scene and temporary files. The viewport test opens a separate offline Blender window, simulates a click inside that window and verifies drawing, orbit, view restoration, Apply and Undo. Its settings and session recovery files use a temporary directory. Set `BLENDER_BIN` for the viewport test if Blender is outside your PATH.

```sh
blender --background --factory-startup --offline-mode --python-exit-code 1 --python test_bridge.py
python run_viewport_test.py
```

To check the real local host, stop other Pinpoint instances and run `pnpm test:blender` from the adjacent Pinpoint checkout. It opens a temporary workspace, posts a pin and a transform proposal, checks persisted JSON, refreshes the panel and exercises Apply and scene reload. Look for `PINPOINT_BLENDER_OK` or `PINPOINT_VIEWPORT_OK` and a successful exit.

## License

Copyright © 2026 Filip Pfeifer, grumpypug.dev. This panel and its tests are licensed under [GPL-3.0-or-later](LICENSE). The separately installed [Pinpoint host has its own license](https://github.com/mrgrumpypug/pinpoint/blob/main/LICENSE.md).
