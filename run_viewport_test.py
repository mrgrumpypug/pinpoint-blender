# Copyright (c) 2026 Filip Pfeifer, grumpypug.dev
# SPDX-License-Identifier: GPL-3.0-or-later

"""Launch the viewport smoke test in its own Blender process and temporary profile."""

import os
from pathlib import Path
import subprocess
import tempfile


def main():
    script = Path(__file__).resolve().with_name("test_viewport.py")
    command = [
        os.environ.get("BLENDER_BIN") or "blender",
        "--factory-startup", "--offline-mode", "--no-window-focus",
        "--enable-event-simulate", "--python-exit-code", "1", "--python", str(script),
    ]
    with tempfile.TemporaryDirectory(prefix="pinpoint-viewport-") as directory:
        env = dict(os.environ, PINPOINT_VIEWPORT_TEST="1", PYTHONDONTWRITEBYTECODE="1",
                   TMP=directory, TEMP=directory, TMPDIR=directory)
        # Isolate Blender preferences, extensions and its automatic quit.blend.
        for key in ("RESOURCES", "CONFIG", "DATAFILES", "SCRIPTS", "EXTENSIONS"):
            path = Path(directory) / key.lower()
            path.mkdir()
            env["BLENDER_USER_" + key] = str(path)
        result = subprocess.run(command, env=env, cwd=directory, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=120, text=True, errors="replace")
        print(result.stdout)
        result.check_returncode()
        if "PINPOINT_VIEWPORT_OK" not in result.stdout or "Traceback (" in result.stdout:
            raise RuntimeError("The viewport test did not complete cleanly")


if __name__ == "__main__":
    main()
