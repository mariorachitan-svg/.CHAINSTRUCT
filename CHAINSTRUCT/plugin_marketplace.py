import json
import re
import shutil
import tempfile
import uuid
from pathlib import Path

from chainstruct import ChainStructError
from github_install import install_github_repository


VERSION_PATTERN = re.compile(r"\d+\.\d+\.\d+")
PLUGIN_MANIFEST = "PLUGIN.json"
KNOWN_PERMISSIONS = {
    "filesystem.read",
    "filesystem.write",
    "filesystem.delete",
    "filesystem.external",
    "network",
    "ui",
    "process",
}


class PluginMarketplaceError(ChainStructError):
    pass


def _version_tuple(value):
    if not isinstance(value, str) or not VERSION_PATTERN.fullmatch(value):
        raise PluginMarketplaceError("Plugin versions must use X.Y.Z format.")
    return tuple(int(part) for part in value.split("."))


def read_plugin_manifest(plugin_dir, runtime_version=None):
    plugin_dir = Path(plugin_dir).resolve()
    manifest_path = plugin_dir / PLUGIN_MANIFEST
    if not manifest_path.is_file():
        return {
            "name": plugin_dir.name,
            "version": "0.0.0",
            "description": "Legacy plugin without metadata.",
            "permissions": [],
            "legacy": True,
            "directory": plugin_dir,
        }
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise PluginMarketplaceError("Could not read " + str(manifest_path) + ": " + str(error)) from error
    if not isinstance(manifest, dict):
        raise PluginMarketplaceError("PLUGIN.json must contain a JSON object.")

    name = manifest.get("name")
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise PluginMarketplaceError("PLUGIN.json needs a safe string 'name'.")
    _version_tuple(manifest.get("version"))
    description = manifest.get("description", "")
    if not isinstance(description, str):
        raise PluginMarketplaceError("Plugin description must be a string.")

    permissions = manifest.get("permissions", [])
    if not isinstance(permissions, list) or any(
        not isinstance(permission, str) or permission not in KNOWN_PERMISSIONS
        for permission in permissions
    ):
        raise PluginMarketplaceError("Plugin permissions must be a list of known permission names.")

    entrypoint = manifest.get("entrypoint")
    if entrypoint is not None:
        if not isinstance(entrypoint, str):
            raise PluginMarketplaceError("Plugin entrypoint must be a relative file path.")
        entrypoint_path = (plugin_dir / entrypoint).resolve()
        if plugin_dir not in entrypoint_path.parents or not entrypoint_path.is_file():
            raise PluginMarketplaceError("Plugin entrypoint must be a file inside its plugin folder.")
        if entrypoint_path.suffix.lower() not in (".chainstruct", ".py"):
            raise PluginMarketplaceError("Plugin entrypoint must be .CHAINSTRUCT or .py.")

    minimum = manifest.get("min_chainstruct_version")
    maximum = manifest.get("max_chainstruct_version")
    if minimum is not None:
        minimum_version = _version_tuple(minimum)
        if runtime_version and _version_tuple(runtime_version) < minimum_version:
            raise PluginMarketplaceError(
                "Plugin requires CHAINSTRUCT " + minimum + " or newer."
            )
    if maximum is not None:
        maximum_version = _version_tuple(maximum)
        if runtime_version and _version_tuple(runtime_version) > maximum_version:
            raise PluginMarketplaceError(
                "Plugin supports CHAINSTRUCT up to " + maximum + "."
            )

    manifest.update({
        "name": name,
        "version": manifest["version"],
        "description": description,
        "permissions": list(permissions),
        "legacy": False,
        "directory": plugin_dir,
    })
    return manifest


def _safe_plugin_dir(name, packages_dir):
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise PluginMarketplaceError("Plugin name may contain only letters, numbers, '_' and '-'.")
    root = Path(packages_dir).expanduser().resolve()
    target = (root / name).resolve()
    if target.parent != root:
        raise PluginMarketplaceError("Plugin directory must stay inside the package folder.")
    return root, target


def list_plugins(packages_dir, runtime_version=None):
    root = Path(packages_dir).expanduser().resolve()
    if not root.is_dir():
        return []
    plugins = []
    direct_entries = [
        path for path in root.iterdir()
        if path.is_file() and path.suffix.lower() in (".chainstruct", ".py")
    ]
    if direct_entries:
        manifest = read_plugin_manifest(root, runtime_version)
        if manifest["legacy"]:
            for entry in direct_entries:
                plugins.append({
                    "name": entry.stem,
                    "version": "0.0.0",
                    "description": "Legacy plugin without metadata.",
                    "permissions": [],
                    "legacy": True,
                    "directory": str(entry),
                })
        else:
            manifest["directory"] = str(root)
            plugins.append(manifest)
    for json_file in sorted(root.glob("*.json"), key=lambda item: item.name.casefold()):
        if json_file.name.upper() == "PLUGIN.JSON":
            continue
        try:
            data = json.loads(json_file.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                continue
            name = data.get("Name")
            version = data.get("Version", "0.0.0")
            description = data.get("Description", "")
            if isinstance(name, str) and isinstance(version, str) and isinstance(description, str):
                plugins.append({
                    "name": name,
                    "version": version,
                    "description": description,
                    "permissions": [],
                    "legacy": False,
                    "directory": str(root),
                    "json_plugin": True,
                    "path": str(json_file),
                })
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
    for directory in sorted(root.iterdir(), key=lambda item: item.name.casefold()):
        if directory.is_dir() and not directory.name.startswith("."):
            manifest = read_plugin_manifest(directory, runtime_version)
            manifest["directory"] = str(directory)
            plugins.append(manifest)
    return plugins


def install_plugin(link, packages_dir, runtime_version=None):
    root = Path(packages_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    installed = install_github_repository(link, root)
    try:
        manifest = read_plugin_manifest(installed, runtime_version)
        if manifest["legacy"]:
            raise PluginMarketplaceError(
                "Marketplace plugins must include a compatible PLUGIN.json manifest."
            )
        if not manifest.get("entrypoint"):
            raise PluginMarketplaceError("Marketplace plugins must declare an entrypoint.")
        destination = (root / manifest["name"]).resolve()
        if destination != installed and destination.exists():
            raise PluginMarketplaceError("A plugin with this name is already installed.")
        manifest_path = installed / PLUGIN_MANIFEST
        raw_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        raw_manifest.setdefault("source_url", link)
        manifest_path.write_text(json.dumps(raw_manifest, indent=2) + "\n", encoding="utf-8")
        if destination != installed:
            installed.rename(destination)
            installed = destination
        manifest["source_url"] = raw_manifest["source_url"]
        manifest["directory"] = installed
        return manifest
    except (ChainStructError, OSError):
        shutil.rmtree(installed)
        raise


def uninstall_plugin(name, packages_dir):
    root, target = _safe_plugin_dir(name, packages_dir)
    if target == root or not target.is_dir():
        raise PluginMarketplaceError("Installed plugin not found: " + name)
    manifest = read_plugin_manifest(target)
    if manifest["legacy"] or manifest["name"] != name:
        raise PluginMarketplaceError("Refusing to remove a folder that is not a managed plugin.")
    shutil.rmtree(target)
    return target


def update_plugin(name, packages_dir, runtime_version=None):
    root, target = _safe_plugin_dir(name, packages_dir)
    if not target.is_dir():
        raise PluginMarketplaceError("Installed plugin not found: " + name)
    current = read_plugin_manifest(target, runtime_version)
    if current["legacy"] or current["name"] != name:
        raise PluginMarketplaceError("Plugin is not a managed marketplace installation.")
    source_url = current.get("source_url")
    if not isinstance(source_url, str) or not source_url:
        raise PluginMarketplaceError("Plugin metadata has no source_url for updates.")

    with tempfile.TemporaryDirectory(prefix=".CHAINSTRUCT_PLUGIN_UPDATE_", dir=str(root)) as temporary:
        staged = install_github_repository(source_url, temporary)
        updated = read_plugin_manifest(staged, runtime_version)
        if not updated.get("entrypoint"):
            raise PluginMarketplaceError("Updated plugin must declare an entrypoint.")
        if updated["name"] != current["name"]:
            raise PluginMarketplaceError("Updated plugin name does not match the installed plugin.")

        backup = root / (".CHAINSTRUCT_BACKUP_" + uuid.uuid4().hex)
        target.rename(backup)
        try:
            staged.rename(target)
        except OSError:
            backup.rename(target)
            raise
        shutil.rmtree(backup)
        return read_plugin_manifest(target, runtime_version)
