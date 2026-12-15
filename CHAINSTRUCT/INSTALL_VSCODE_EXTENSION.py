import json
import os
import shutil
import sys
from pathlib import Path


SOURCE_DIR = Path(__file__).resolve().parent
EXTENSION_SOURCE = SOURCE_DIR / "vscode-extension"
EXTENSION_ID = "chainstruct.chainstruct-vscode"
EXTENSION_VERSION = "1.0.2"
RUNTIME_FILES = (
    "chainstruct.py",
    "chainstruct_language.py",
    "github_install.py",
    "plugin_marketplace.py",
    "plugins_loader.py",
    "screen.py",
    "version_update.py",
    "CHAINSTRUCT.cmd",
)


def install_extension():
    if sys.platform != "win32":
        raise RuntimeError("This installer currently supports Windows only.")
    if not EXTENSION_SOURCE.is_dir():
        raise RuntimeError("VS Code extension files are missing: " + str(EXTENSION_SOURCE))

    extensions_dir = Path.home() / ".vscode" / "extensions"
    extensions_dir.mkdir(parents=True, exist_ok=True)
    target = extensions_dir / (EXTENSION_ID + "-" + EXTENSION_VERSION)

    existing_installs = sorted(extensions_dir.glob(EXTENSION_ID + "-*"))
    if existing_installs:
        answer = input("CHAINSTRUCT extension is already installed. Replace it? [y/N] ")
        if answer.strip().lower() not in ("y", "yes"):
            print("Installation cancelled.")
            return
        for existing in existing_installs:
            if existing.is_dir():
                shutil.rmtree(existing)
            else:
                existing.unlink()

    target.mkdir()
    try:
        manifest = json.loads((EXTENSION_SOURCE / "package.json").read_text(encoding="utf-8"))
        manifest["contributes"]["languages"][0]["configuration"] = "language-configuration.json"
        manifest["contributes"]["grammars"][0]["path"] = "syntaxes/chainstruct.tmLanguage.json"
        (target / "package.json").write_text(
            json.dumps(manifest, indent=2) + "\n",
            encoding="utf-8",
        )

        for filename in ("extension.js", "language-configuration.json", "COLORS.CLRS"):
            source = (
                EXTENSION_SOURCE / filename
                if filename != "COLORS.CLRS"
                else SOURCE_DIR / filename
            )
            if filename == "language-configuration.json":
                source = SOURCE_DIR / filename
            shutil.copy2(source, target / filename)

        shutil.copytree(SOURCE_DIR / "syntaxes", target / "syntaxes")

        runtime = target / "runtime"
        runtime.mkdir()
        for filename in RUNTIME_FILES:
            shutil.copy2(SOURCE_DIR / filename, runtime / filename)
        shutil.copy2(SOURCE_DIR.parent / "VERSION", target / "VERSION")
        shutil.copytree(SOURCE_DIR / "plugins", runtime / "plugins")
    except (OSError, KeyError, json.JSONDecodeError):
        shutil.rmtree(target)
        raise

    print("CHAINSTRUCT VS Code extension installed.")
    print("Installed to: " + str(target))
    print("Restart VS Code, then open a .CHAINSTRUCT file.")


if __name__ == "__main__":
    try:
        install_extension()
    except (OSError, RuntimeError) as error:
        print("Installation failed: " + str(error), file=sys.stderr)
        raise SystemExit(1)
