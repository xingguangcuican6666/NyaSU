# Optional ABK plugin settings v1

The SDK compiles metadata only. No kernel hook, manager, userspace or supercall ABI changes are required in NyaSU. The ABK build host passes only applied packages to ksuhook.plugin_settings.generate. Its output registers no behavior by itself. A built-in driver supplies the callbacks. IDs and setting keys are unique, so no callback chain or priority is involved. Invalid metadata stops the build. Missing callbacks are hidden and registration failure must leave the driver operational with its own defaults. Omit abkSettings and the optional driver registration to opt out.

In module.prop set abkSettings=settings.json and abkControlApi=1. Use the same id in the driver. The CLI validates one pack and prints its static C catalog.

    python3 -m ksuhook.plugin_settings /path/to/pack

The settings.json root contains schema (1), title and groups. Groups contain id, title and items. Each item has a unique id, title, type, optional description and unit. A switch requires a boolean default. A select requires options with integer value and label and a matching default. A slider or number requires min, max, step and default integers. An info field displays a read-only signed integer. Values come from callbacks at runtime, never from the build workspace. Storage defaults to runtime. A plugin with its own persistence can declare storage=plugin in the JSON root. V1 does not execute scripts or restore state on boot.
