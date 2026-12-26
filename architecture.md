# Blender panel architecture

Blender owns its scene, hit testing, view state and Undo. The session script sends a versioned surface anchor via loopback HTTP to the independently installed Pinpoint host, which owns note storage. See the [wire contract](https://github.com/mrgrumpypug/pinpoint/blob/main/schema-and-mcp.md). Never import an application implementation from the host or persist references to live Blender objects across file loads.

Each explicit pick records the evaluated world intersection and object-local point. Only a successful save assigns the scene and object UUIDs. Draw callbacks project the local point, skip missing identities and do no I/O. Refresh reads data. Apply is a separate undoable operation that compares the current local transform to its capture snapshot and checks locks. No host instruction can trigger it.

## RAM policy — all projects, including new applications

Explicit user instruction, reaffirmed 11 November 2026:

- Do not introduce arbitrary system-RAM safety reserves or free-RAM thresholds. Do not block admission, wait, pause, abort, disable a feature, or reduce requested quality because a physical-memory/commit snapshot or usage percentage crosses a guessed threshold. Let the operating system manage virtual memory/paging and let actual allocations determine success.
- Reserve host RAM only for a specific known workload we are deliberately protecting or scheduling. Document the owner/workload, evidence for the amount, lifetime/release point and explicit design reason. A generic "Windows needs headroom", an old 2 GiB/768 MiB constant, a model estimate alone, or preserving a legacy guard is not authorization.
- Keep memory telemetry nonblocking. Preserve proper ownership/unloading, streaming/chunking, cancellation, data integrity and handling of actual allocation/OOM failures. These do not justify adding a proactive RAM cutoff.
- Host RAM and GPU VRAM are separate; this instruction does not silently remove GPU-specific constraints or unrelated correctness/API/index limits. Do not disguise a RAM guard as a "budget", "preflight", "hardware admission" or "safety" rule.
- When encountering existing conflicting guards, report them as policy violations and follow the user's requested change scope. Do not restore them from old architecture/handoff/test expectations. Copy this policy into a new project's root instructions and architecture decisions when creating that project.
