import argparse
import difflib
import math
import re
import logging
import random
import sys
import time
from pathlib import Path

from chainstruct import ChainStruct, ChainStructError
from github_install import install_github_repository
from plugins_loader import PLUGIN_DIRECTORY, load_plugin
from plugin_marketplace import (
    install_plugin,
    list_plugins,
    uninstall_plugin,
    update_plugin,
)
from version_update import VersionUpdateError, check_and_update, parse_version_metadata


class ParseError(ChainStructError):
    def __init__(self, message, line=None):
        self.line = line
        super().__init__(message)


STRING_PATTERN = r'"(?:[^"\\]|\\.)*"'
NUMBER_PATTERN = r"-?(?:\d+\.\d+|\d+)"
ERROR_DISPLAY_SECONDS = 20
RUNTIME_VERSION = parse_version_metadata(
    (Path(__file__).resolve().parent.parent / "VERSION").read_text(encoding="utf-8")
)["VER"]
LOGGER = logging.getLogger("chainstruct")


def decode_string(token):
    token = token.strip()
    if len(token) >= 2 and token[0] == token[-1] == '"':
        return token[1:-1].replace("\\n", "\n").replace('\\"', '"').replace("\\\\", "\\")
    raise ParseError("Expected a quoted string, got: " + token)


def split_arguments(text):
    parts = []
    start = 0
    depth = 0
    quote = None
    escaped = False
    for index, character in enumerate(text):
        if escaped:
            escaped = False
            continue
        if character == "\\" and quote:
            escaped = True
            continue
        if character == '"' and quote is None:
            quote = '"'
            continue
        if character == '"' and quote == '"':
            quote = None
            continue
        if quote:
            continue
        if character in "({[":
            depth += 1
        elif character in ")}]":
            depth -= 1
        elif character == "," and depth == 0:
            parts.append(text[start:index].strip())
            start = index + 1
    if quote:
        raise ParseError("Unterminated quoted string.")
    if depth != 0:
        raise ParseError("Unbalanced brackets or parentheses.")
    tail = text[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def split_concatenation(text):
    parts = []
    start = 0
    depth = 0
    quote = None
    escaped = False
    index = 0
    while index < len(text):
        character = text[index]
        if escaped:
            escaped = False
            index += 1
            continue
        if character == "\\" and quote:
            escaped = True
            index += 1
            continue
        if character == '"' and quote is None:
            quote = '"'
            index += 1
            continue
        if character == '"' and quote == '"':
            quote = None
            index += 1
            continue
        if quote is None:
            if character in "({[":
                depth += 1
            elif character in ")}]":
                depth -= 1
                if depth < 0:
                    raise ParseError("Unbalanced brackets or parentheses.")
            elif depth == 0 and text[index:index + 2] == "..":
                parts.append(text[start:index].strip())
                start = index + 2
                index += 2
                continue
        index += 1

    if quote:
        raise ParseError("Unterminated quoted string.")
    if depth != 0:
        raise ParseError("Unbalanced brackets or parentheses.")
    if not parts:
        return [text.strip()]
    parts.append(text[start:].strip())
    if any(not part for part in parts):
        raise ParseError("String concatenation needs a value on both sides of '..'.")
    return parts


class ChainStructLanguage:
    def __init__(
        self,
        base_dir=None,
        plugin_args=None,
        input_fn=None,
        output_fn=None,
        confirm_fn=None,
        step=False,
        trace_variables=False,
        plugin_mode=False,
        plugin_permissions=None,
        plugin_approval=None,
    ):
        self.runtime = ChainStruct(base_dir)
        self.values = {}
        self.plugin_arg_overrides = dict(plugin_args or {})
        self.plugin_args = dict(self.plugin_arg_overrides)
        self.variables = dict(self.plugin_arg_overrides)
        self.screen = None
        self.input_fn = input_fn or input
        self.output_fn = output_fn or print
        self.confirm_fn = confirm_fn
        self.step = step
        self.trace_variables = trace_variables
        self.plugin_mode = plugin_mode
        self.plugin_permissions = set(plugin_permissions or ())
        self.plugin_approval = plugin_approval
        self.confirmed_paths = []

    def require_permission(self, permission):
        if self.plugin_mode and permission not in self.plugin_permissions:
            raise ParseError("Plugin is missing permission: " + permission)

    def guard_path(self, path, action):
        resolved = Path(path).expanduser().resolve()
        base = self.runtime.base_dir
        if resolved == base or base in resolved.parents:
            return resolved
        if any(resolved == allowed or allowed in resolved.parents for allowed in self.confirmed_paths):
            return resolved
        if self.plugin_mode:
            self.require_permission("filesystem.external")
        else:
            self.confirm("{} outside the script folder: {}".format(action, resolved))
            self.confirmed_paths.append(resolved)
        return resolved

    def confirm(self, action):
        if self.confirm_fn is None:
            raise ParseError("Safety confirmation is required: " + action)
        if not self.confirm_fn(action):
            raise ParseError("Cancelled by user: " + action)

    def debug_statement(self, line_number):
        if self.trace_variables:
            self.output_fn("[DEBUG] Variables: " + repr(self.variables))
        if self.step:
            command = self.input_fn(
                "[DEBUG] Line {} complete; Enter to continue or q to stop: ".format(line_number)
            )
            if str(command).strip().lower() == "q":
                raise ParseError("Execution stopped by user.", line=line_number)

    @staticmethod
    def suggest_command(target):
        known_commands = (
            "CHAINSTRUCT.FILES:CREATE",
            "CHAINSTRUCT.FILES:READ",
            "CHAINSTRUCT.FOLDERS:CREATE",
            "CHAINSTRUCT.PLUGINS:LOAD",
            "CHAINSTRUCT.PLUGINS:INSTALL",
            "CHAINSTRUCT.PLUGINS:UNINSTALL",
            "CHAINSTRUCT.PLUGINS:UPDATE",
            "CHAINSTRUCT.PLUGINS:LIST",
            "CHAINSTRUCT.PRINT",
            "CHAINSTRUCT.INPUT",
            "CHAINSTRUCT.RANDOM",
            "CHAINSTRUCT.WAIT",
            "CHAINSTRUCT.DELETE",
            "CHAINSTRUCT.RESTORE",
            "CHAINSTRUCT.FULLYDELETE",
            "CHAINSTRUCT.COMPRESS",
            "CHAINSTRUCT.DECOMPRESS",
            "CHAINSTRUCT.ENCRYPT",
            "CHAINSTRUCT.DENCRYPT",
            "CHAINSTRUCT.IFGIT",
        )
        matches = difflib.get_close_matches(target.upper(), known_commands, n=1, cutoff=0.55)
        return matches[0] if matches else None

    def strip_comment(self, line):
        quote = None
        escaped = False
        for index, character in enumerate(line):
            if escaped:
                escaped = False
                continue
            if character == "\\" and quote:
                escaped = True
                continue
            if character == '"':
                if quote is None:
                    quote = '"'
                else:
                    quote = None
            elif character == "-" and quote is None and line[index:index + 2] == "--":
                return line[:index].strip().rstrip(";")
        return line.strip().rstrip(";")

    def parse_list(self, text):
        text = text.strip()
        if not text.startswith("{") or not text.endswith("}"):
            raise ParseError("Array values must be enclosed in { ... }. ")
        body = text[1:-1].strip()
        if not body:
            return []
        values = []
        for item in split_arguments(body):
            values.append(self.parse_value(item))
        return values

    def parse_variable_table(self, text):
        text = text.strip()
        if not text.startswith("{") or not text.endswith("}"):
            raise ParseError("VARIABLES must be enclosed in { ... }. ")
        body = text[1:-1].strip()
        variables = {}
        if not body:
            return variables
        for item in split_arguments(body):
            entry = re.fullmatch(
                r"\[\s*(" + STRING_PATTERN + r")\s*\]\s*=\s*(.+)",
                item,
                re.DOTALL,
            )
            if not entry:
                raise ParseError('Variable entries must use ["name"] = value.')
            name = decode_string(entry.group(1))
            if name in variables:
                raise ParseError("Duplicate variable name: " + name)
            variables[name] = self.parse_value(entry.group(2))
        return variables

    def parse_value(self, text):
        text = text.strip()
        concatenation = split_concatenation(text)
        if len(concatenation) > 1:
            values = [self.parse_value(part) for part in concatenation]
            result = []
            for value in values:
                if isinstance(value, str):
                    result.append(value)
                elif isinstance(value, bool):
                    result.append("true" if value else "false")
                elif isinstance(value, (int, float)):
                    result.append(str(value))
                else:
                    raise ParseError("Only strings and numbers can be joined with '..'.")
            return "".join(result)
        if text.startswith('"'):
            return decode_string(text)
        if re.fullmatch(NUMBER_PATTERN, text):
            return float(text) if "." in text else int(text)
        if text.lower() == "true":
            return True
        if text.lower() == "false":
            return False
        if text.startswith("{"):
            body = text[1:-1].strip()
            if body.startswith("["):
                return self.parse_variable_table(text)
            return self.parse_list(text)
        if re.fullmatch(r"MATH\.VARS\.inf", text, re.IGNORECASE):
            return math.inf
        math_call = re.fullmatch(
            r"MATH\.VARS\.(log|min|max)\((.*)\)",
            text,
            re.IGNORECASE,
        )
        if math_call:
            operation = math_call.group(1).lower()
            arguments_text = math_call.group(2).strip()
            arguments = [] if not arguments_text else [
                self.parse_value(item) for item in split_arguments(arguments_text)
            ]
            try:
                if operation == "log":
                    if len(arguments) not in (1, 2):
                        raise ParseError("MATH.VARS.log expects a value and optional base.")
                    return math.log(*arguments)
                if not arguments:
                    raise ParseError("MATH.VARS." + operation + " expects at least one value.")
                function = min if operation == "min" else max
                if len(arguments) == 1 and isinstance(arguments[0], (list, tuple)):
                    return function(arguments[0])
                return function(*arguments)
            except (TypeError, ValueError, OverflowError) as error:
                raise ParseError("Invalid MATH.VARS." + operation + " arguments: " + str(error))
        if text.startswith("CHCT."):
            text = "CHAINSTRUCT." + text[len("CHCT."):]
        builtin_call = re.fullmatch(
            r"CHAINSTRUCT\.(INPUT|RANDOM)\((.*)\)",
            text,
            re.DOTALL,
        )
        if builtin_call:
            return self.parse_call(text)
        if text in self.values:
            return self.values[text]
        system_folder = self.runtime.system_folders.get(text.upper())
        if system_folder is not None:
            return system_folder
        file_read = re.fullmatch(
            r"CHAINSTRUCT\.FILES(?::|\.)READ\((.*)\)",
            text,
        )
        if file_read:
            self.require_permission("filesystem.read")
            arguments = [
                self.parse_value(item) for item in split_arguments(file_read.group(1))
            ]
            if len(arguments) != 1:
                raise ParseError("FILES:READ expects one FILE argument.")
            self.guard_path(self.runtime.resolve_file(arguments[0]), "Read file")
            return self.runtime.read_file(arguments[0])
        variable_reference = re.fullmatch(
            r"CHAINSTRUCT\.VARIABLES\[\s*(" + STRING_PATTERN + r")\s*\]",
            text,
        )
        if variable_reference:
            name = decode_string(variable_reference.group(1))
            if name not in self.variables:
                raise ParseError("Undefined variable: " + name)
            return self.variables[name]
        variable_attribute = re.fullmatch(
            r"CHAINSTRUCT\.VARIABLES\.([A-Za-z_][A-Za-z0-9_]*)",
            text,
        )
        if variable_attribute:
            name = variable_attribute.group(1)
            if name not in self.variables:
                raise ParseError("Undefined variable: " + name)
            return self.variables[name]
        plugin_variable_reference = re.fullmatch(
            r"PLUGIN\.ARGS\[\s*(" + STRING_PATTERN + r")\s*\]",
            text,
        )
        if plugin_variable_reference:
            name = decode_string(plugin_variable_reference.group(1))
            if name not in self.plugin_args:
                raise ParseError("Undefined plugin argument: " + name)
            return self.plugin_args[name]
        plugin_variable_attribute = re.fullmatch(
            r"PLUGIN\.ARGS\.([A-Za-z_][A-Za-z0-9_]*)",
            text,
        )
        if plugin_variable_attribute:
            name = plugin_variable_attribute.group(1)
            if name not in self.plugin_args:
                raise ParseError("Undefined plugin argument: " + name)
            return self.plugin_args[name]
        if re.fullmatch(r"CHAINSTRUCT\.FILES\.[A-Za-z_][A-Za-z0-9_]*", text):
            if text not in self.values:
                raise ParseError("Undefined CHAINSTRUCT file variable: " + text)
            return self.values[text]
        system_file_match = re.fullmatch(
            r"([A-Z][A-Z0-9]*)\.FOLDERS\.([A-Za-z0-9_-]+)\.([A-Za-z0-9_.-]+)",
            text,
            re.IGNORECASE,
        )
        if system_file_match:
            folder_name = system_file_match.group(1).upper()
            if folder_name not in self.runtime.system_folders:
                raise ParseError("Unknown system folder: " + folder_name)
            base = self.runtime.system_folders[folder_name].resolve()
            path = (base / system_file_match.group(2) / system_file_match.group(3)).resolve()
            if base not in path.parents:
                raise ParseError("System-folder file path must stay inside its folder.")
            return path
        system_folder_match = re.fullmatch(
            r'([A-Z][A-Z0-9]*)\.FOLDERS(?::|\.)(CREATE)\((.*)\)',
            text,
            re.IGNORECASE,
        )
        if system_folder_match:
            folder_name = system_folder_match.group(1).upper()
            name = self.parse_value(system_folder_match.group(3))
            if folder_name not in self.runtime.system_folders:
                raise ParseError("Unknown system folder: " + folder_name)
            base = self.runtime.system_folders[folder_name]
            folder = (base / str(name)).resolve()
            self.require_permission("filesystem.write")
            self.guard_path(folder, "Create folder")
            folder.mkdir(parents=True, exist_ok=True)
            return folder
        if text.startswith("DESKTOP.FOLDERS:CREATE("):
            match = re.fullmatch(r'DESKTOP\.FOLDERS:CREATE\((.*)\)', text)
            if not match:
                raise ParseError("Invalid DESKTOP.FOLDER call.")
            name = self.parse_value(match.group(1))
            self.require_permission("filesystem.write")
            folder = self.runtime.create_folder(name)
            self.guard_path(folder, "Create folder")
            return folder
        raise ParseError("Unknown value or variable: " + text)

    def parse_call(self, line):
        call_match = re.fullmatch(
            r"(CHAINSTRUCT(?:\.[A-Za-z0-Z_]+)*(?:[:\.][A-Za-z_][A-Za-z0-9_]*)?)\((.*)\)",
            line,
            re.DOTALL,
        )
        if not call_match:
            raise ParseError("Invalid CHAINSTRUCT call: " + line)
        target = call_match.group(1)
        arguments_text = call_match.group(2).strip()
        arguments = [] if not arguments_text else [
            self.parse_value(item) for item in split_arguments(arguments_text)
        ]

        system_folder_match = re.fullmatch(
            r"([A-Z][A-Z0-9]*)\.FOLDERS(?::|\.)(CREATE)",
            target,
            re.IGNORECASE,
        )
        if system_folder_match:
            folder_name = system_folder_match.group(1).upper()
            if folder_name not in self.runtime.system_folders:
                system_folder_match = None
        if system_folder_match:
            self.require_permission("filesystem.write")
            folder_name = system_folder_match.group(1).upper()
            if len(arguments) != 1:
                raise ParseError(folder_name + ".FOLDERS:CREATE expects one argument.")
            self.guard_path(
                self.runtime.system_folders[folder_name] / str(arguments[0]),
                "Create folder",
            )
            return self.runtime.create_system_folder(folder_name, arguments[0])
        if target == "CHAINSTRUCT.FOLDERS:CREATE" or target == "CHAINSTRUCT.FOLDERS.CREATE":
            self.require_permission("filesystem.write")
            if len(arguments) != 2:
                raise ParseError("FOLDERS:CREATE expects NAME and PARENT.")
            parent = arguments[1] if isinstance(arguments[1], Path) else self.runtime.resolve_path(arguments[1])
            self.guard_path(parent / str(arguments[0]), "Create folder")
            return self.runtime.create_folder(arguments[0], arguments[1])
        if target == "CHAINSTRUCT.PRINT":
            self.output_fn(*(str(argument) for argument in arguments))
            return None
        if target == "CHAINSTRUCT.INPUT":
            if len(arguments) != 1:
                raise ParseError("INPUT expects one prompt string.")
            try:
                return self.input_fn(str(arguments[0]))
            except EOFError as error:
                raise ParseError("No console input is available.") from error
        if target == "CHAINSTRUCT.RANDOM":
            if (
                len(arguments) != 2
                or any(not isinstance(value, int) or isinstance(value, bool) for value in arguments)
            ):
                raise ParseError("RANDOM expects two integer bounds.")
            if arguments[0] > arguments[1]:
                raise ParseError("RANDOM's first bound must not exceed its second.")
            return random.randint(arguments[0], arguments[1])
        if target == "CHAINSTRUCT.WAIT":
            if len(arguments) != 1:
                raise ParseError("WAIT expects one argument.")
            return self.runtime.wait(arguments[0])
        if target == "CHAINSTRUCT.DELETE":
            self.require_permission("filesystem.delete")
            if len(arguments) != 1:
                raise ParseError("DELETE expects one FILE argument.")
            self.guard_path(self.runtime.resolve_file(arguments[0]), "Delete file")
            self.confirm("Move file to the CHAINSTRUCT restore bin: " + str(arguments[0]))
            return self.runtime.delete(arguments[0])
        if target == "CHAINSTRUCT.RESTORE":
            self.require_permission("filesystem.write")
            if len(arguments) != 1:
                raise ParseError("RESTORE expects one filename.")
            destination = self.runtime.resolve_file(arguments[0])
            self.guard_path(destination, "Restore file")
            if destination.exists():
                self.confirm("Overwrite existing file while restoring: " + str(destination))
            return self.runtime.restore(arguments[0])
        if target == "CHAINSTRUCT.IFGIT":
            self.require_permission("network")
            self.require_permission("filesystem.write")
            if len(arguments) != 2:
                raise ParseError("IFGIT expects a GitHub link and destination parent.")
            self.confirm("Download repository from GitHub: " + str(arguments[0]))
            parent = arguments[1]
            if not isinstance(parent, Path):
                parent = self.runtime.resolve_path(parent)
            self.guard_path(parent, "Install repository")
            return install_github_repository(arguments[0], parent)
        if target == "CHAINSTRUCT.FULLYDELETE":
            self.require_permission("filesystem.delete")
            if len(arguments) != 1:
                raise ParseError("FULLYDELETE expects one FILE argument.")
            self.guard_path(self.runtime.resolve_file(arguments[0]), "Permanently delete file")
            self.confirm("Permanently remove file after archiving: " + str(arguments[0]))
            return self.runtime.fully_delete(arguments[0])
        if target == "CHAINSTRUCT.COMPRESS":
            self.require_permission("filesystem.write")
            if len(arguments) != 1:
                raise ParseError("COMPRESS expects one FILE argument.")
            self.guard_path(self.runtime.resolve_file(arguments[0]), "Compress file")
            return self.runtime.compress(arguments[0])
        if target == "CHAINSTRUCT.DECOMPRESS":
            self.require_permission("filesystem.write")
            if len(arguments) != 1:
                raise ParseError("DECOMPRESS expects one FILE argument.")
            self.guard_path(self.runtime.resolve_file(arguments[0]), "Extract archive")
            self.confirm("Extract archive; existing files may be overwritten: " + str(arguments[0]))
            return self.runtime.decompress(arguments[0])
        if target == "CHAINSTRUCT.ENCRYPT":
            self.require_permission("filesystem.write")
            if len(arguments) != 1:
                raise ParseError("ENCRYPT expects one FILE argument.")
            self.guard_path(self.runtime.resolve_file(arguments[0]), "Encrypt file")
            return self.runtime.encrypt(arguments[0])
        if target == "CHAINSTRUCT.DENCRYPT":
            self.require_permission("filesystem.write")
            if len(arguments) != 1:
                raise ParseError("DENCRYPT expects one FILE argument.")
            self.guard_path(self.runtime.resolve_file(arguments[0]), "Decrypt file")
            return self.runtime.decrypt(arguments[0])
        if target == "CHAINSTRUCT.FILES:READ" or target == "CHAINSTRUCT.FILES.READ":
            self.require_permission("filesystem.read")
            if len(arguments) != 1:
                raise ParseError("FILES:READ expects one FILE argument.")
            self.guard_path(self.runtime.resolve_file(arguments[0]), "Read file")
            return self.runtime.read_file(arguments[0])
        if target == "CHAINSTRUCT.PLUGINS:LOAD" or target == "CHAINSTRUCT.PLUGINS.LOAD":
            if len(arguments) not in (1, 2):
                raise ParseError("PLUGINS:LOAD expects a plugin name and optional argument table.")
            if len(arguments) == 2 and not isinstance(arguments[1], dict):
                raise ParseError("PLUGINS:LOAD arguments must be a variable table.")
            self.confirm("Execute plugin code: " + str(arguments[0]))
            return load_plugin(
                str(arguments[0]),
                args=arguments[1] if len(arguments) == 2 else None,
                require_approval=True,
                approval_callback=self.plugin_approval,
                runtime_version=RUNTIME_VERSION,
            )
        if target in ("CHAINSTRUCT.PLUGINS:INSTALL", "CHAINSTRUCT.PLUGINS.INSTALL"):
            self.require_permission("network")
            self.require_permission("filesystem.write")
            self.require_permission("filesystem.external")
            if len(arguments) != 1:
                raise ParseError("PLUGINS:INSTALL expects one HTTPS GitHub repository URL.")
            self.confirm("Download and install plugin from GitHub: " + str(arguments[0]))
            return install_plugin(arguments[0], PLUGIN_DIRECTORY, RUNTIME_VERSION)
        if target in ("CHAINSTRUCT.PLUGINS:UNINSTALL", "CHAINSTRUCT.PLUGINS.UNINSTALL"):
            self.require_permission("filesystem.delete")
            self.require_permission("filesystem.external")
            if len(arguments) != 1:
                raise ParseError("PLUGINS:UNINSTALL expects one plugin name.")
            self.confirm("Uninstall plugin: " + str(arguments[0]))
            return uninstall_plugin(str(arguments[0]), PLUGIN_DIRECTORY)
        if target in ("CHAINSTRUCT.PLUGINS:UPDATE", "CHAINSTRUCT.PLUGINS.UPDATE"):
            self.require_permission("network")
            self.require_permission("filesystem.write")
            self.require_permission("filesystem.delete")
            self.require_permission("filesystem.external")
            if len(arguments) != 1:
                raise ParseError("PLUGINS:UPDATE expects one plugin name.")
            self.confirm("Replace installed plugin with its GitHub update: " + str(arguments[0]))
            return update_plugin(str(arguments[0]), PLUGIN_DIRECTORY, RUNTIME_VERSION)
        if target in ("CHAINSTRUCT.PLUGINS:LIST", "CHAINSTRUCT.PLUGINS.LIST"):
            self.require_permission("filesystem.read")
            self.require_permission("filesystem.external")
            if arguments:
                raise ParseError("PLUGINS:LIST expects no arguments.")
            plugins = list_plugins(PLUGIN_DIRECTORY, RUNTIME_VERSION)
            for plugin in plugins:
                self.output_fn(
                    "{} {} - {}".format(
                        plugin["name"],
                        plugin["version"],
                        plugin["description"],
                    )
                )
            return plugins
        if target == "CHAINSTRUCT:EDITVARIABLE" or target == "CHAINSTRUCT.EDITVARIABLE":
            if len(arguments) != 2:
                raise ParseError("EDITVARIABLE expects a variable name and a value.")
            if not isinstance(arguments[0], str):
                raise ParseError("EDITVARIABLE variable name must be a quoted string.")
            name = arguments[0]
            if name not in self.variables:
                raise ParseError("Undefined variable: " + name)
            self.variables[name] = arguments[1]
            return arguments[1]
        if target in ("CHAINSTRUCT.SCREEN:CREATE", "CHAINSTRUCT.SCREEN.CREATE"):
            self.require_permission("ui")
            if len(arguments) > 2:
                raise ParseError("SCREEN:CREATE expects an optional name and image.")
            from screen import Screen

            name = arguments[0] if arguments else "Screen"
            image = None
            if len(arguments) == 2:
                self.require_permission("filesystem.read")
                image = self.guard_path(
                    self.runtime.resolve_file(arguments[1]),
                    "Read screen image",
                )
            self.screen = Screen(name=str(name), image=image)
            return self.screen
        if target in ("CHAINSTRUCT.SCREEN:TEXT", "CHAINSTRUCT.SCREEN.TEXT"):
            self.require_permission("ui")
            if len(arguments) != 1:
                raise ParseError("SCREEN:TEXT expects one text value.")
            return self.get_screen().add_text(arguments[0])
        if target in ("CHAINSTRUCT.SCREEN:IMAGE", "CHAINSTRUCT.SCREEN.IMAGE"):
            self.require_permission("ui")
            if len(arguments) != 1:
                raise ParseError("SCREEN:IMAGE expects one image file.")
            self.require_permission("filesystem.read")
            image = self.guard_path(
                self.runtime.resolve_file(arguments[0]),
                "Read screen image",
            )
            return self.get_screen().add_image(image)
        if target in ("CHAINSTRUCT.SCREEN:ICON", "CHAINSTRUCT.SCREEN.ICON"):
            self.require_permission("ui")
            if len(arguments) != 1:
                raise ParseError("SCREEN:ICON expects one icon file.")
            self.require_permission("filesystem.read")
            icon = self.guard_path(
                self.runtime.resolve_file(arguments[0]),
                "Read screen icon",
            )
            return self.get_screen().set_icon(icon)
        if target in ("CHAINSTRUCT.SCREEN:INPUT", "CHAINSTRUCT.SCREEN.INPUT"):
            self.require_permission("ui")
            if len(arguments) != 1:
                raise ParseError("SCREEN:INPUT expects one input name.")
            return self.get_screen().add_input(arguments[0])
        if target in ("CHAINSTRUCT.SCREEN:BUTTON", "CHAINSTRUCT.SCREEN.BUTTON"):
            self.require_permission("ui")
            if len(arguments) not in (1, 2):
                raise ParseError("SCREEN:BUTTON expects text and an optional plugin name.")
            callback = None
            if len(arguments) == 2:
                plugin_name = str(arguments[1])
                callback = lambda: load_plugin(
                    plugin_name,
                    args=self.get_screen().get_inputs(),
                    require_approval=True,
                    approval_callback=self.plugin_approval,
                    runtime_version=RUNTIME_VERSION,
                )
            return self.get_screen().add_button(arguments[0], callback)
        if target in ("CHAINSTRUCT.SCREEN:SHOW", "CHAINSTRUCT.SCREEN.SHOW"):
            self.require_permission("ui")
            if arguments:
                raise ParseError("SCREEN:SHOW expects no arguments.")
            return self.get_screen().run()
        if target.endswith(":CREATE") or target.endswith(".CREATE"):
            raise ParseError("Unsupported CREATE target: " + target)
        suggestion = self.suggest_command(target)
        message = "Unknown CHAINSTRUCT command: " + target
        if suggestion:
            message += ". Did you mean " + suggestion + "()?"
        raise ParseError(message)

    def get_screen(self):
        if self.screen is None:
            raise ParseError("Create a Screen before using Screen widgets.")
        return self.screen

    def parse_create_file(self, line):
        match = re.fullmatch(
            r"CHAINSTRUCT\.FILES:CREATE\((.*)\)",
            line,
            re.DOTALL,
        )
        if not match:
            return False
        arguments = [self.parse_value(item) for item in split_arguments(match.group(1))]
        if len(arguments) != 3:
            raise ParseError("FILES:CREATE expects TEXT, PARENT, and NAME.")
        self.require_permission("filesystem.write")
        destination = self.runtime.resolve_file(arguments[2], arguments[1])
        if destination.exists():
            self.confirm("Overwrite existing file: " + str(destination))
        return self.runtime.create_file(arguments[0], arguments[1], arguments[2])

    def execute(self, source):
        logical_lines = []
        line_number = 1
        buffer = ""
        nesting_depth = 0
        quote = None
        escaped = False
        for physical_line in source.splitlines():
            stripped = self.strip_comment(physical_line)
            if not buffer:
                start_line_number = line_number
            if not stripped:
                line_number += 1
                continue
            buffer = buffer + ("\n" if buffer else "") + stripped
            for character in stripped:
                if escaped:
                    escaped = False
                    continue
                if character == "\\" and quote:
                    escaped = True
                    continue
                if character == '"':
                    quote = None if quote else '"'
                elif quote is None:
                    if character in "({[":
                        nesting_depth += 1
                    elif character in ")}]":
                        nesting_depth -= 1
                        if nesting_depth < 0:
                            raise ParseError(
                                "Unbalanced brackets or parentheses.",
                                line=line_number,
                            )
            if nesting_depth == 0 and quote is None:
                logical_lines.append((start_line_number, buffer))
                buffer = ""
            line_number += 1
        if buffer or nesting_depth != 0 or quote is not None:
            raise ParseError(
                "Unterminated CHAINSTRUCT block.",
                line=start_line_number,
            )

        for line_number, original_line in logical_lines:
            line = self.strip_comment(original_line)
            if not line:
                continue
            if line.startswith("CHCT.") or line.startswith("CHCT:"):
                line = "CHAINSTRUCT" + line[len("CHCT"):]

            LOGGER.info("Executing line %s: %s", line_number, line)
            try:
                version_assignment = re.fullmatch(
                    r"CHAINSTRUCT\.VERSION\s*=\s*(" + STRING_PATTERN + r")",
                    line,
                    re.IGNORECASE,
                )
                if version_assignment:
                    required_version = decode_string(version_assignment.group(1))
                    version_match = re.fullmatch(r"[vV]?(\d+)\.(\d+)(?:\.(\d+))?", required_version)
                    if not version_match:
                        raise ParseError("CHAINSTRUCT.VERSION must use major.minor[.patch] format.")
                    required = tuple(
                        int(component) if component is not None else 0
                        for component in version_match.groups()
                    )
                    current = tuple(int(component) for component in RUNTIME_VERSION.split("."))
                    if required[0] != current[0] or required > current:
                        raise ParseError(
                            "Script requires CHAINSTRUCT " + required_version
                            + "; this runtime is " + RUNTIME_VERSION + "."
                        )
                    self.debug_statement(line_number)
                    continue

                assignment = re.fullmatch(
                    r"(CHAINSTRUCT\.FILES\.[A-Za-z_][A-Za-z0-9_]*)\s*=\s*(\{.*\})",
                    line,
                    re.DOTALL,
                )
                variable_assignment = re.fullmatch(
                    r"CHAINSTRUCT\.VARIABLES\s*=\s*(\{.*\})",
                    line,
                    re.DOTALL,
                )
                plugin_args_assignment = re.fullmatch(
                    r"PLUGIN\.ARGS\s*=\s*(\{.*\})",
                    line,
                    re.DOTALL,
                )
                if plugin_args_assignment:
                    plugin_args = self.parse_variable_table(plugin_args_assignment.group(1))
                    plugin_args.update(self.plugin_arg_overrides)
                    self.plugin_args = plugin_args
                    self.variables.update(plugin_args)
                    self.debug_statement(line_number)
                    continue
                if variable_assignment:
                    variables = self.parse_variable_table(variable_assignment.group(1))
                    variables.update(self.plugin_args)
                    self.variables = variables
                    self.debug_statement(line_number)
                    continue
                if assignment:
                    self.values[assignment.group(1)] = self.parse_list(assignment.group(2))
                    self.debug_statement(line_number)
                    continue

                if line.startswith("CHAINSTRUCT.FILES:CREATE"):
                    if not self.parse_create_file(line):
                        raise ParseError("Invalid CHAINSTRUCT.FILES:CREATE call.")
                else:
                    self.parse_call(line)
            except ChainStructError as error:
                if isinstance(error, ParseError) and error.line is not None:
                    raise
                raise ParseError(str(error), line=line_number) from error

            self.debug_statement(line_number)
        return self.runtime


def _console_confirm(action):
    if not sys.stdin.isatty():
        return False
    try:
        answer = input("[CONFIRM] {} [y/N]: ".format(action))
    except EOFError:
        return False
    return answer.strip().lower() in ("y", "yes")


def run_script(
    source_path,
    plugin_args=None,
    confirm_fn=None,
    step=False,
    trace_variables=False,
    debug=False,
    check_updates=True,
    plugin_mode=False,
    plugin_permissions=None,
    plugin_approval=None,
):
    path = Path(source_path).resolve()
    log_path = path.with_name(path.name + ".log")
    handler = logging.FileHandler(log_path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    LOGGER.addHandler(handler)
    LOGGER.setLevel(logging.DEBUG if debug else logging.INFO)
    confirm = confirm_fn or _console_confirm

    def approve_plugin(name, permissions, plugin_path):
        if plugin_approval is not None:
            return plugin_approval(name, permissions, plugin_path)
        permission_text = ", ".join(permissions) if permissions else "no declared capabilities"
        warning = "Python plugins are not sandboxed and can access this account."
        return confirm(
            "Run plugin {} at {} with permissions [{}]. {}".format(
                name,
                plugin_path,
                permission_text,
                warning if Path(plugin_path).suffix.lower() == ".py" else "",
            )
        )

    try:
        LOGGER.info("Starting script: %s", path)
        if not path.exists():
            raise ChainStructError("Script not found: " + str(path))
        if check_updates and not plugin_mode:
            check_and_update(Path(__file__).resolve().parent.parent, LOGGER, confirm=confirm)
        language = ChainStructLanguage(
            path.parent,
            plugin_args=plugin_args,
            confirm_fn=(lambda action: True) if plugin_mode else confirm,
            step=step,
            trace_variables=trace_variables or debug,
            plugin_mode=plugin_mode,
            plugin_permissions=plugin_permissions,
            plugin_approval=approve_plugin,
        )
        language.execute(path.read_text(encoding="utf-8"))
        LOGGER.info("Script completed successfully.")
    except (ChainStructError, OSError, VersionUpdateError):
        LOGGER.exception("Script failed.")
        raise
    finally:
        LOGGER.removeHandler(handler)
        handler.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Run a Chain Documenting File (.CHAINSTRUCT)."
    )
    parser.add_argument("script", help="Path to the .CHAINSTRUCT file.")
    parser.add_argument("--step", action="store_true", help="Pause after each command.")
    parser.add_argument(
        "--inspect-vars",
        action="store_true",
        help="Print variables after each command.",
    )
    parser.add_argument("--debug", action="store_true", help="Log command and variable details.")
    parser.add_argument("--no-update", action="store_true", help="Skip automatic update checks.")
    options = parser.parse_args()
    try:
        run_script(
            options.script,
            step=options.step,
            trace_variables=options.inspect_vars,
            debug=options.debug,
            check_updates=not options.no_update,
        )
    except (ChainStructError, OSError, VersionUpdateError) as error:
        if isinstance(error, ParseError) and error.line is not None:
            print("[ERROR] Line {}".format(error.line), file=sys.stderr)
            print(str(error), file=sys.stderr)
        else:
            print("[ERROR] " + str(error), file=sys.stderr)
        print("Details are logged beside the script. Closing in 20 seconds.", file=sys.stderr)
        sys.stderr.flush()
        time.sleep(ERROR_DISPLAY_SECONDS)
        raise SystemExit(1)
