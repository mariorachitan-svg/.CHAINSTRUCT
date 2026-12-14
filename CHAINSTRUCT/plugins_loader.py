import runpy
import sys
from pathlib import Path

from chainstruct import ChainStructError
from plugin_marketplace import list_plugins, read_plugin_manifest


PLUGIN_DIRECTORY = Path(__file__).resolve().parent / "plugins"
SUPPORTED_SUFFIXES = {".chainstruct", ".py"}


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
