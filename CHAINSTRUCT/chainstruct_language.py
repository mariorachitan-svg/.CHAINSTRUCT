import re
import logging
import sys
import time
from pathlib import Path

from chainstruct import ChainStruct, ChainStructError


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
    def __init__(self, base_dir=None):
        self.runtime = ChainStruct(base_dir)
        self.values = {}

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

    def parse_value(self, text):
        text = text.strip()
        if text.startswith('"'):
            return decode_string(text)
        if re.fullmatch(NUMBER_PATTERN, text):
            return float(text) if "." in text else int(text)
        if text.startswith("{"):
            return self.parse_list(text)
        if text.startswith("CHCT."):
            text = "CHAINSTRUCT." + text[len("CHCT."):]
        if text in self.values:
            return self.values[text]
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
        if target.endswith(":CREATE") or target.endswith(".CREATE"):
            raise ParseError("Unsupported CREATE target: " + target)
        raise ParseError("Unknown CHAINSTRUCT command: " + target)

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
            if line.startswith("CHCT."):
                line = "CHAINSTRUCT." + line[len("CHCT."):]

            LOGGER.info("Executing line %s: %s", line_number, line)
            assignment = re.fullmatch(
                r"(CHAINSTRUCT\.FILES\.[A-Za-z_][A-Za-z0-9_]*)\s*=\s*(\{.*\})",
                line,
                re.DOTALL,
            )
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


def run_script(source_path):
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
        language = ChainStructLanguage(path.parent)
        language.execute(path.read_text(encoding="utf-8"))
        LOGGER.info("Script completed successfully.")
    except (ChainStructError, OSError):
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
    except (ChainStructError, OSError) as error:
        print("CHAINSTRUCT ERROR: " + str(error), file=sys.stderr)
        print("Error details are logged beside the script. Closing in 20 seconds.", file=sys.stderr)
        sys.stderr.flush()
        time.sleep(ERROR_DISPLAY_SECONDS)
        raise SystemExit(1)
