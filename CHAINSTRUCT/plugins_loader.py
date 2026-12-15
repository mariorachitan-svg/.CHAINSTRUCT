import json
import runpy
import sys
from pathlib import Path

from chainstruct import ChainStructError
from plugin_marketplace import list_plugins, read_plugin_manifest


PLUGIN_DIRECTORY = Path(__file__).resolve().parent / "plugins"
SUPPORTED_SUFFIXES = {".chainstruct", ".py", ".json"}


class PluginLoadError(ChainStructError):
    pass


class _PluginContext:
    def __init__(self, argument_overrides):
        self._argument_overrides = argument_overrides
        self._args = dict(argument_overrides)

    @property
    def ARGS(self):
        return self._args

    @ARGS.setter
    def ARGS(self, defaults):
        if not isinstance(defaults, dict):
            raise PluginLoadError("PLUGIN.ARGS must be a mapping.")
        merged = dict(defaults)
        merged.update(self._argument_overrides)
        self._args = merged


def _validate_plugin_args(args):
    if args is None:
        return {}
    if not isinstance(args, dict):
        raise PluginLoadError("Plugin arguments must be a variable table.")
    if any(not isinstance(name, str) for name in args):
        raise PluginLoadError("Plugin argument names must be strings.")
    return dict(args)


def read_json_plugin(path):
    path = Path(path).resolve()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise PluginLoadError("Could not read JSON plugin " + str(path) + ": " + str(error)) from error
    if not isinstance(data, dict):
        raise PluginLoadError("A JSON plugin must contain a JSON object.")

    name = data.get("Name")
    if not isinstance(name, str) or not name.strip():
        raise PluginLoadError("JSON plugin needs a non-empty 'Name'.")
    version = data.get("Version")
    if not isinstance(version, str) or not __import__("re").fullmatch(r"\d+\.\d+\.\d+", version):
        raise PluginLoadError("JSON plugin versions must use X.Y.Z format.")
    description = data.get("Description", "")
    if not isinstance(description, str):
        raise PluginLoadError("JSON plugin Description must be a string.")

    commands = data.get("Commands")
    if not isinstance(commands, list):
        raise PluginLoadError("JSON plugin needs a 'Commands' array.")
    functions = data.get("CommandFunctions")
    if not isinstance(functions, dict):
        raise PluginLoadError("JSON plugin needs a 'CommandFunctions' object.")

    normalized_commands = {}
    permissions = set()
    for command in commands:
        if not isinstance(command, dict):
            raise PluginLoadError("Each JSON plugin command must be a JSON object.")
        command_name = command.get("Name")
        if not isinstance(command_name, str) or not command_name.strip():
            raise PluginLoadError("Each JSON plugin command needs a Name.")
        key = command_name.strip().lower()
        if key in normalized_commands:
            raise PluginLoadError("Duplicate JSON plugin command: " + command_name)

        parameters = command.get("Parameters", [])
        if not isinstance(parameters, list):
            raise PluginLoadError("Command Parameters must be an array: " + command_name)
        normalized_parameters = []
        parameter_names = set()
        for parameter in parameters:
            if not isinstance(parameter, dict):
                raise PluginLoadError("Each command parameter must be an object.")
            parameter_name = parameter.get("Name")
            if not isinstance(parameter_name, str) or not parameter_name.strip():
                raise PluginLoadError("Each command parameter needs a Name.")
            if parameter_name in parameter_names:
                raise PluginLoadError("Duplicate command parameter: " + parameter_name)
            parameter_names.add(parameter_name)
            normalized_parameters.append({
                "name": parameter_name,
                "description": parameter.get("Description", ""),
                "type": parameter.get("Type", "variable"),
                "required": bool(parameter.get("Required", False)),
            })

        command_permissions = command.get("Permissions", [])
        if not isinstance(command_permissions, list) or any(
            not isinstance(permission, str) for permission in command_permissions
        ):
            raise PluginLoadError("Command Permissions must be a string array.")
        permissions.update(command_permissions)

        command_functions = functions.get(command_name)
        if command_functions is None:
            raise PluginLoadError("Missing CommandFunctions for: " + command_name)
        if not isinstance(command_functions, list) or any(
            not isinstance(function, str) for function in command_functions
        ):
            raise PluginLoadError("CommandFunctions must be a string array: " + command_name)

        normalized_commands[key] = {
            "name": command_name,
            "description": command.get("Description", ""),
            "parameters": normalized_parameters,
            "permissions": list(command_permissions),
            "functions": command_functions,
        }

    return {
        "name": name,
        "version": version,
        "description": description,
        "author": data.get("Author", ""),
        "permissions": sorted(permissions),
        "commands": normalized_commands,
        "json_plugin": True,
        "directory": path.parent,
        "path": path,
    }


def _resolve_plugin(plugin, packages_dir=None):
    root = Path(packages_dir or PLUGIN_DIRECTORY).resolve()
    if not root.is_dir():
        raise PluginLoadError("Plugin directory not found: " + str(root))

    requested = Path(plugin)
    if requested.is_absolute():
        candidate = requested.resolve()
    else:
        candidate = (root / requested).resolve()

    if candidate != root and root not in candidate.parents:
        raise PluginLoadError("Plugin path must stay inside: " + str(root))

    if candidate.is_dir():
        manifest = read_plugin_manifest(candidate)
        entrypoint = manifest.get("entrypoint")
        if entrypoint:
            candidates = [(candidate / entrypoint).resolve()]
        else:
            candidates = sorted(
                (
                    path for path in candidate.rglob("*")
                    if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES
                ),
                key=lambda path: str(path).casefold(),
            )
    elif candidate.suffix:
        candidates = [candidate]
    else:
        candidates = [
            candidate.with_name(candidate.name + ".CHAINSTRUCT"),
            candidate.with_name(candidate.name + ".py"),
            candidate.with_name(candidate.name + ".json"),
        ]
    matches = [
        path for path in candidates
        if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES
    ]
    if not matches:
        raise PluginLoadError("No CHAINSTRUCT or Python plugin found for: " + str(plugin))
    if len(matches) > 1:
        raise PluginLoadError("Plugin name is ambiguous; specify its file extension: " + str(plugin))
    return matches[0]


def load_plugin(
    plugin,
    packages_dir=None,
    args=None,
    require_approval=False,
    approval_callback=None,
    runtime_version=None,
):
    path = _resolve_plugin(plugin, packages_dir)
    argument_overrides = _validate_plugin_args(args)
    if path.suffix.lower() == ".json":
        manifest = read_json_plugin(path)
        if require_approval:
            if approval_callback is None or not approval_callback(
                manifest["name"],
                manifest["permissions"],
                path,
            ):
                raise PluginLoadError("Plugin execution was not approved: " + manifest["name"])
        return manifest
    manifest = read_plugin_manifest(path.parent, runtime_version)
    if require_approval:
        if approval_callback is None or not approval_callback(
            manifest["name"],
            manifest["permissions"],
            path,
        ):
            raise PluginLoadError("Plugin execution was not approved: " + manifest["name"])
    if path.suffix.lower() == ".chainstruct":
        from chainstruct_language import run_script

        return run_script(
            path,
            plugin_args=argument_overrides,
            plugin_mode=True,
            plugin_permissions=manifest["permissions"],
            plugin_approval=approval_callback,
        )

    original_sys_path = sys.path[:]
    sys.path.insert(0, str(path.parent))
    try:
        return runpy.run_path(
            str(path),
            init_globals={"PLUGIN": _PluginContext(argument_overrides)},
            run_name="__main__",
        )
    finally:
        sys.path[:] = original_sys_path


def load_plugins(packages_dir=None):
    root = Path(packages_dir or PLUGIN_DIRECTORY).resolve()
    if not root.is_dir():
        return []
    return list_plugins(root)
