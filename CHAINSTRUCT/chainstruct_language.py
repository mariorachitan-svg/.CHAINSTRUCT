import math
import re
import logging
import sys
import time
from pathlib import Path

from chainstruct import ChainStruct, ChainStructError
from plugins_loader import load_plugin
from version_update import VersionUpdateError, check_and_update


class ParseError(ChainStructError):
    pass


STRING_PATTERN = r'"(?:[^"\\]|\\.)*"'
NUMBER_PATTERN = r"-?(?:\d+\.\d+|\d+)"
ERROR_DISPLAY_SECONDS = 20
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


class ChainStructLanguage:
    def __init__(self, base_dir=None, plugin_args=None):
        self.runtime = ChainStruct(base_dir)
        self.values = {}
        self.plugin_arg_overrides = dict(plugin_args or {})
        self.plugin_args = dict(self.plugin_arg_overrides)
        self.variables = dict(self.plugin_arg_overrides)
        self.screen = None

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
            arguments = [
                self.parse_value(item) for item in split_arguments(file_read.group(1))
            ]
            if len(arguments) != 1:
                raise ParseError("FILES:READ expects one FILE argument.")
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
            folder.mkdir(parents=True, exist_ok=True)
            return folder
        if text.startswith("DESKTOP.FOLDERS:CREATE("):
            match = re.fullmatch(r'DESKTOP\.FOLDERS:CREATE\((.*)\)', text)
            if not match:
                raise ParseError("Invalid DESKTOP.FOLDER call.")
            name = self.parse_value(match.group(1))
            return self.runtime.create_folder(name)
        raise ParseError("Unknown value or variable: " + text)

    def parse_call(self, line):
        call_match = re.fullmatch(
            r"(CHAINSTRUCT(?:\.[A-Za-z0-Z_]+)*(?:[:\.][A-Za-z_][A-Za-z0-9_]*)?)\((.*)\)",
            line,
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
            folder_name = system_folder_match.group(1).upper()
            if len(arguments) != 1:
                raise ParseError(folder_name + ".FOLDERS:CREATE expects one argument.")
            return self.runtime.create_system_folder(folder_name, arguments[0])
        if target == "CHAINSTRUCT.FOLDERS:CREATE" or target == "CHAINSTRUCT.FOLDERS.CREATE":
            if len(arguments) != 2:
                raise ParseError("FOLDERS:CREATE expects NAME and PARENT.")
            return self.runtime.create_folder(arguments[0], arguments[1])
        if target == "CHAINSTRUCT.WAIT":
            if len(arguments) != 1:
                raise ParseError("WAIT expects one argument.")
            return self.runtime.wait(arguments[0])
        if target == "CHAINSTRUCT.DELETE":
            if len(arguments) != 1:
                raise ParseError("DELETE expects one FILE argument.")
            return self.runtime.delete(arguments[0])
        if target == "CHAINSTRUCT.RESTORE":
            if len(arguments) != 1:
                raise ParseError("RESTORE expects one filename.")
            return self.runtime.restore(arguments[0])
        if target == "CHAINSTRUCT.FULLYDELETE":
            if len(arguments) != 1:
                raise ParseError("FULLYDELETE expects one FILE argument.")
            return self.runtime.fully_delete(arguments[0])
        if target == "CHAINSTRUCT.COMPRESS":
            if len(arguments) != 1:
                raise ParseError("COMPRESS expects one FILE argument.")
            return self.runtime.compress(arguments[0])
        if target == "CHAINSTRUCT.DECOMPRESS":
            if len(arguments) != 1:
                raise ParseError("DECOMPRESS expects one FILE argument.")
            return self.runtime.decompress(arguments[0])
        if target == "CHAINSTRUCT.ENCRYPT":
            if len(arguments) != 1:
                raise ParseError("ENCRYPT expects one FILE argument.")
            return self.runtime.encrypt(arguments[0])
        if target == "CHAINSTRUCT.DENCRYPT":
            if len(arguments) != 1:
                raise ParseError("DENCRYPT expects one FILE argument.")
            return self.runtime.decrypt(arguments[0])
        if target == "CHAINSTRUCT.FILES:READ" or target == "CHAINSTRUCT.FILES.READ":
            if len(arguments) != 1:
                raise ParseError("FILES:READ expects one FILE argument.")
            return self.runtime.read_file(arguments[0])
        if target == "CHAINSTRUCT.PLUGINS:LOAD" or target == "CHAINSTRUCT.PLUGINS.LOAD":
            if len(arguments) not in (1, 2):
                raise ParseError("PLUGINS:LOAD expects a plugin name and optional argument table.")
            if len(arguments) == 2 and not isinstance(arguments[1], dict):
                raise ParseError("PLUGINS:LOAD arguments must be a variable table.")
            return load_plugin(
                str(arguments[0]),
                args=arguments[1] if len(arguments) == 2 else None,
            )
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
            if len(arguments) > 2:
                raise ParseError("SCREEN:CREATE expects an optional name and image.")
            from screen import Screen

            name = arguments[0] if arguments else "Screen"
            image = self.runtime.resolve_file(arguments[1]) if len(arguments) == 2 else None
            self.screen = Screen(name=str(name), image=image)
            return self.screen
        if target in ("CHAINSTRUCT.SCREEN:TEXT", "CHAINSTRUCT.SCREEN.TEXT"):
            if len(arguments) != 1:
                raise ParseError("SCREEN:TEXT expects one text value.")
            return self.get_screen().add_text(arguments[0])
        if target in ("CHAINSTRUCT.SCREEN:IMAGE", "CHAINSTRUCT.SCREEN.IMAGE"):
            if len(arguments) != 1:
                raise ParseError("SCREEN:IMAGE expects one image file.")
            return self.get_screen().add_image(self.runtime.resolve_file(arguments[0]))
        if target in ("CHAINSTRUCT.SCREEN:ICON", "CHAINSTRUCT.SCREEN.ICON"):
            if len(arguments) != 1:
                raise ParseError("SCREEN:ICON expects one icon file.")
            return self.get_screen().set_icon(self.runtime.resolve_file(arguments[0]))
        if target in ("CHAINSTRUCT.SCREEN:INPUT", "CHAINSTRUCT.SCREEN.INPUT"):
            if len(arguments) != 1:
                raise ParseError("SCREEN:INPUT expects one input name.")
            return self.get_screen().add_input(arguments[0])
        if target in ("CHAINSTRUCT.SCREEN:BUTTON", "CHAINSTRUCT.SCREEN.BUTTON"):
            if len(arguments) not in (1, 2):
                raise ParseError("SCREEN:BUTTON expects text and an optional plugin name.")
            callback = None
            if len(arguments) == 2:
                plugin_name = str(arguments[1])
                callback = lambda: load_plugin(
                    plugin_name,
                    args=self.get_screen().get_inputs(),
                )
            return self.get_screen().add_button(arguments[0], callback)
        if target in ("CHAINSTRUCT.SCREEN:SHOW", "CHAINSTRUCT.SCREEN.SHOW"):
            if arguments:
                raise ParseError("SCREEN:SHOW expects no arguments.")
            return self.get_screen().run()
        if target.endswith(":CREATE") or target.endswith(".CREATE"):
            raise ParseError("Unsupported CREATE target: " + target)
        raise ParseError("Unknown CHAINSTRUCT command: " + target)

    def get_screen(self):
        if self.screen is None:
            raise ParseError("Create a Screen before using Screen widgets.")
        return self.screen

    def parse_create_file(self, line):
        match = re.fullmatch(r"CHAINSTRUCT\.FILES:CREATE\((.*)\)", line)
        if not match:
            return False
        arguments = [self.parse_value(item) for item in split_arguments(match.group(1))]
        if len(arguments) != 3:
            raise ParseError("FILES:CREATE expects TEXT, PARENT, and NAME.")
        return self.runtime.create_file(arguments[0], arguments[1], arguments[2])

    def execute(self, source):
        logical_lines = []
        line_number = 1
        buffer = ""
        brace_depth = 0
        quote = None
        escaped = False
        for physical_line in source.splitlines():
            stripped = physical_line.strip()
            if not buffer:
                start_line_number = line_number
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
                    if character == "{":
                        brace_depth += 1
                    elif character == "}":
                        brace_depth -= 1
            if brace_depth == 0:
                logical_lines.append((start_line_number, buffer))
                buffer = ""
            line_number += 1
        if buffer:
            raise ParseError("Line " + str(start_line_number) + ": Unterminated CHAINSTRUCT block.")

        for line_number, original_line in logical_lines:
            line = self.strip_comment(original_line)
            if not line:
                continue
            if line.startswith("CHCT.") or line.startswith("CHCT:"):
                line = "CHAINSTRUCT" + line[len("CHCT"):]

            LOGGER.info("Executing line %s: %s", line_number, line)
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
                continue
            if variable_assignment:
                variables = self.parse_variable_table(variable_assignment.group(1))
                variables.update(self.plugin_args)
                self.variables = variables
                continue
            if assignment:
                self.values[assignment.group(1)] = self.parse_list(assignment.group(2))
                continue

            try:
                if line.startswith("CHAINSTRUCT.FILES:CREATE"):
                    self.parse_create_file(line)
                else:
                    self.parse_call(line)
            except ChainStructError as error:
                raise ParseError("Line " + str(line_number) + ": " + str(error))
        return self.runtime


def run_script(source_path, plugin_args=None):
    path = Path(source_path).resolve()
    log_path = path.with_name(path.name + ".log")
    handler = logging.FileHandler(log_path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    LOGGER.addHandler(handler)
    LOGGER.setLevel(logging.INFO)
    try:
        LOGGER.info("Starting script: %s", path)
        if not path.exists():
            raise ChainStructError("Script not found: " + str(path))
        check_and_update(Path(__file__).resolve().parent.parent, LOGGER)
        language = ChainStructLanguage(path.parent, plugin_args=plugin_args)
        language.execute(path.read_text(encoding="utf-8"))
        LOGGER.info("Script completed successfully.")
    except (ChainStructError, OSError, VersionUpdateError):
        LOGGER.exception("Script failed.")
        raise
    finally:
        LOGGER.removeHandler(handler)
        handler.close()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python chainstruct_language.py <script.CHAINSTRUCT>")
    try:
        run_script(sys.argv[1])
    except (ChainStructError, OSError, VersionUpdateError) as error:
        print("CHAINSTRUCT ERROR: " + str(error), file=sys.stderr)
        print("Error details are logged beside the script. Closing in 20 seconds.", file=sys.stderr)
        sys.stderr.flush()
        time.sleep(ERROR_DISPLAY_SECONDS)
        raise SystemExit(1)
