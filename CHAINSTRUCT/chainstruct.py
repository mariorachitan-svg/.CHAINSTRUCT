#!/usr/bin/env python3

import hashlib
import json
import shutil
import sys
import time
import zipfile
import os
import ctypes
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path


class ChainStructError(Exception):
    pass


class ChainStruct:
    def __init__(self, base_dir=None):
        self.base_dir = Path(base_dir or Path.cwd()).resolve()
        self.system_folders = self.load_system_folders()
        self.variables = {name: {"FOLDERS": {"CREATE": None}} for name in self.system_folders}
        self.bin_dir = self.base_dir / ".CHAINSTRUCT_BIN"
        self.restore_manifest = self.bin_dir / "restore.json"
        self.running_processes = {}
        self.running_sound = None

    def load_system_folders(self):
        folders = {}
        home = Path.home()
        candidates = {
            "DESKTOP": home / "Desktop",
            "DOCUMENTS": home / "Documents",
            "DOWNLOADS": home / "Downloads",
            "PICTURES": home / "Pictures",
            "MUSIC": home / "Music",
            "VIDEOS": home / "Videos",
            "USERPROFILE": home,
            "APPDATA": Path(os.environ.get("APPDATA", home / "AppData" / "Roaming")),
            "LOCALAPPDATA": Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local")),
            "PROGRAMDATA": Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")),
            "TEMP": Path(os.environ.get("TEMP", os.environ.get("TMP", r"C:\Temp"))),
        }

        if os.name == "nt":
            known_folder_ids = {
                "DESKTOP": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
                "DOCUMENTS": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
                "DOWNLOADS": "{374DE290-123F-4565-9164-39C4925E467B}",
                "PICTURES": "{33E28130-4E1E-4676-836A-8BB3FFB5D7FE}",
                "MUSIC": "{4BD8D571-6D19-48D3-BE97-422220080E43}",
                "VIDEOS": "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}",
            }
            for name, folder_id in known_folder_ids.items():
                known_path = self.get_windows_known_folder(folder_id)
                if known_path:
                    candidates[name] = known_path

        folders.update(candidates)
        return folders

    @staticmethod
    def get_windows_known_folder(folder_id):
        try:
            class GUID(ctypes.Structure):
                _fields_ = [
                    ("Data1", wintypes.DWORD),
                    ("Data2", wintypes.WORD),
                    ("Data3", wintypes.WORD),
                    ("Data4", wintypes.BYTE * 8),
                ]

            guid = GUID()
            shell32 = ctypes.windll.shell32
            ole32 = ctypes.windll.ole32
            ole32.CLSIDFromString(folder_id, ctypes.byref(guid))
            pointer = wintypes.LPWSTR()
            result = shell32.SHGetKnownFolderPath(
                ctypes.byref(guid), 0, None, ctypes.byref(pointer)
            )
            if result != 0:
                return None
            path = pointer.value
            ctypes.windll.ole32.CoTaskMemFree(pointer)
            return Path(path)
        except Exception:
            return None

    def create_system_folder(self, folder_name, name):
        folder_name = str(folder_name).upper()
        if folder_name not in self.system_folders:
            raise ChainStructError("Unknown system folder: " + folder_name)
        folder = (self.system_folders[folder_name] / str(name)).resolve()
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def create_folder(self, name, parent=None):
        if parent is None:
            folder = self.resolve_path(name)
        else:
            parent_path = parent if isinstance(parent, Path) else self.resolve_path(parent)
            folder = (parent_path / str(name)).resolve()
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def create_file(self, text, parent=None, name=None):
        if isinstance(text, (list, tuple)):
            content = "\n".join(str(item) for item in text)
        else:
            content = str(text)

        if parent is None:
            parent = self.base_dir
        elif isinstance(parent, Path):
            parent = parent
        else:
            parent = self.resolve_path(parent)

        parent.mkdir(parents=True, exist_ok=True)
        filename = str(name) if name is not None else "NAME"
        if not filename:
            raise ChainStructError("A file name cannot be empty.")
        path = parent / filename
        path.write_text(content, encoding="utf-8")
        return path

    def read_file(self, filename):
        path = self.resolve_file(filename)
        if not path.is_file():
            raise ChainStructError("File not found or not a file: " + str(path))
        try:
            return path.read_text(encoding="utf-8")
        except UnicodeDecodeError as error:
            raise ChainStructError("File is not valid UTF-8 text: " + str(path)) from error

    def resolve_path(self, value):
        path = Path(str(value)).expanduser()
        if str(value).upper() in self.system_folders:
            return self.system_folders[str(value).upper()]
        if not path.is_absolute():
            path = self.base_dir / path
        return path.resolve()

    def change_name(self, filename, name, parent=None):
        path = self.resolve_file(filename, parent)
        if not path.exists():
            raise ChainStructError("File or folder not found: " + str(path))
        new_name = str(name).strip()
        if not new_name:
            raise ChainStructError("A file or folder name cannot be empty.")
        if Path(new_name).name != new_name or new_name in (".", ".."):
            raise ChainStructError("CHANGE_NAME name must not contain a path.")
        destination = path.with_name(new_name).resolve()
        if destination.exists() and destination != path:
            raise ChainStructError("A file or folder already exists at: " + str(destination))
        path.rename(destination)
        return destination

    def change_parent(self, filename, parent):
        path = self.resolve_file(filename)
        if not path.exists():
            raise ChainStructError("File or folder not found: " + str(path))
        destination_parent = parent if isinstance(parent, Path) else self.resolve_path(parent)
        destination_parent.mkdir(parents=True, exist_ok=True)
        destination = (destination_parent / path.name).resolve()
        if destination.exists() and destination != path:
            raise ChainStructError("A file or folder already exists at: " + str(destination))
        shutil.move(str(path), str(destination))
        return destination

    def run_program(self, filename):
        path = self.resolve_file(filename)
        if not path.is_file():
            raise ChainStructError("Program not found: " + str(path))
        if os.name == "nt" and path.suffix.lower() in (".bat", ".cmd"):
            process = subprocess.Popen(
                ["cmd.exe", "/d", "/c", str(path)],
                cwd=str(path.parent),
                shell=False,
            )
        else:
            process = subprocess.Popen(
                [str(path)],
                cwd=str(path.parent),
                shell=False,
            )
        key = str(path).lower()
        self.running_processes[key] = process
        self.running_processes[str(process.pid)] = process
        return process

    def stop_program(self, runningfile):
        if hasattr(runningfile, "terminate"):
            process = runningfile
        else:
            text = str(runningfile).strip()
            key = text.lower()
            process = self.running_processes.get(key)
            if process is None:
                path = self.resolve_file(text)
                process = self.running_processes.get(str(path).lower())
            if process is None:
                process = self.running_processes.get(text)
        if process is None:
            raise ChainStructError("No running program found: " + str(runningfile))
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        return process

    def run_bat_command(self, commands):
        if isinstance(commands, (list, tuple)):
            command_text = " && ".join(str(command) for command in commands)
        else:
            command_text = str(commands)
        if not command_text.strip():
            raise ChainStructError("RunBatCommand requires at least one command.")
        if os.name != "nt":
            raise ChainStructError("RunBatCommand is only available on Windows.")
        return subprocess.run(
            ["cmd.exe", "/d", "/c", command_text],
            cwd=str(self.base_dir),
            capture_output=True,
            text=True,
            check=False,
        )

    def play_sound(self, filename):
        path = self.resolve_file(filename)
        if not path.is_file():
            raise ChainStructError("Sound file not found: " + str(path))
        if os.name != "nt":
            raise ChainStructError("Sounds are only available on Windows.")
        if path.suffix.lower() == ".wav":
            import winsound
            winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC)
            self.running_sound = str(path)
            return path
        if path.suffix.lower() in (".mp3", ".midi", ".mid", ".wma"):
            alias = "CHAINSTRUCT_SOUND"
            def mci(command):
                command_buffer = ctypes.create_unicode_buffer(command)
                result = ctypes.windll.winmm.mciSendStringW(command_buffer, None, 0, None)
                if result:
                    raise ChainStructError("Could not play sound: " + str(path))
            mci('close ' + alias)
            mci('open "' + str(path) + '" alias ' + alias)
            mci('play ' + alias)
            self.running_sound = alias
            return path
        raise ChainStructError("Unsupported sound format: " + path.suffix)

    def stop_sound(self):
        if os.name != "nt":
            return None
        if isinstance(self.running_sound, str) and self.running_sound.lower().endswith(".wav"):
            import winsound
            winsound.PlaySound(None, winsound.SND_PURGE)
        elif self.running_sound:
            ctypes.windll.winmm.mciSendStringW(
                ctypes.create_unicode_buffer("close CHAINSTRUCT_SOUND"),
                None,
                0,
                None,
            )
        self.running_sound = None
        return None

    def wait(self, seconds):
        if seconds is None or float(seconds) < 0:
            raise ChainStructError("WAIT seconds must be a non-negative number.")
        time.sleep(float(seconds))

    def delete(self, filename, parent=None):
        path = self.resolve_file(filename, parent)
        if not path.exists():
            raise ChainStructError("File not found: " + str(path))
        self.bin_dir.mkdir(parents=True, exist_ok=True)
        manifest = self.load_restore_manifest()
        entry_name = path.name
        destination = self.bin_dir / entry_name
        suffix = 1
        while destination.exists():
            destination = self.bin_dir / (entry_name + ".CHAINSTRUCT-" + str(suffix))
            suffix += 1
        shutil.move(str(path), str(destination))
        manifest.append({"original": str(path), "deleted": str(destination)})
        self.save_restore_manifest(manifest)
        return destination

    def restore(self, filename):
        manifest = self.load_restore_manifest()
        matches = [
            entry for entry in manifest
            if Path(entry["original"]).name == str(filename)
        ]
        if not matches:
            raise ChainStructError("No deleted file found for: " + str(filename))
        entry = matches[-1]
        deleted = Path(entry["deleted"])
        original = Path(entry["original"])
        if not deleted.exists():
            raise ChainStructError("Deleted file is missing: " + str(deleted))
        original.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(deleted), str(original))
        manifest.remove(entry)
        self.save_restore_manifest(manifest)
        return original

    def fully_delete(self, filename, parent=None):
        path = self.resolve_file(filename, parent)
        if not path.exists():
            raise ChainStructError("File not found: " + str(path))
        archive = self.compress(path, parent=path.parent)
        path.unlink()
        return archive

    def compress(self, filename, parent=None):
        path = self.resolve_file(filename, parent)
        if not path.exists():
            raise ChainStructError("File or folder not found: " + str(path))
        destination = path.with_name(path.name + ".chainstruct.zip")
        if path.is_dir():
            with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
                for item in path.rglob("*"):
                    archive.write(item, item.relative_to(path.parent))
        else:
            with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.write(path, path.name)
        return destination

    def decompress(self, filename, parent=None):
        path = self.resolve_file(filename, parent)
        if not path.exists():
            raise ChainStructError("Archive not found: " + str(path))
        if not zipfile.is_zipfile(path):
            raise ChainStructError("Not a valid CHAINSTRUCT archive: " + str(path))
        destination = path.parent.resolve()
        with zipfile.ZipFile(path, "r") as archive:
            for member in archive.infolist():
                extracted = (destination / member.filename).resolve()
                if destination != extracted and destination not in extracted.parents:
                    raise ChainStructError("Unsafe archive entry: " + member.filename)
            archive.extractall(destination)
        return destination

    def encrypt(self, filename, parent=None, password=None):
        path = self.resolve_file(filename, parent)
        if not path.is_file():
            raise ChainStructError("Encrypted CHAINSTRUCT input must be a file.")
        data = path.read_bytes()
        password_text = str(password) if password is not None else "CHAINSTRUCT"
        salt = hashlib.sha256(("CHAINSTRUCT:" + password_text).encode("utf-8")).digest()[:16]
        key = hashlib.sha256(salt + password_text.encode("utf-8")).digest()
        encrypted = bytes(byte ^ key[index % len(key)] for index, byte in enumerate(data))
        destination = path.with_name(path.name + ".chainstruct.enc")
        destination.write_bytes(salt + encrypted)
        return destination

    def decrypt(self, filename, parent=None, password=None):
        path = self.resolve_file(filename, parent)
        if not path.is_file():
            raise ChainStructError("Decryption CHAINSTRUCT input must be a file.")
        packed = path.read_bytes()
        if len(packed) < 16:
            raise ChainStructError("Invalid CHAINSTRUCT encrypted file.")
        salt = packed[:16]
        password_text = str(password) if password is not None else "CHAINSTRUCT"
        key = hashlib.sha256(salt + password_text.encode("utf-8")).digest()
        decrypted = bytes(byte ^ key[index % len(key)] for index, byte in enumerate(packed[16:]))
        destination_name = path.name[:-len(".chainstruct.enc")] if path.name.endswith(".chainstruct.enc") else path.name + ".decrypted"
        destination = path.with_name(destination_name)
        destination.write_bytes(decrypted)
        return destination

    def resolve_file(self, filename, parent=None):
        path = Path(str(filename)).expanduser()
        if path.is_absolute():
            return path.resolve()
        if parent is not None:
            parent_path = self.resolve_path(parent)
            return (parent_path / path).resolve()
        return (self.base_dir / path).resolve()

    def load_restore_manifest(self):
        if not self.restore_manifest.exists():
            return []
        try:
            return json.loads(self.restore_manifest.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise ChainStructError("Restore manifest is invalid: " + str(error))

    def save_restore_manifest(self, manifest):
        self.bin_dir.mkdir(parents=True, exist_ok=True)
        self.restore_manifest.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

