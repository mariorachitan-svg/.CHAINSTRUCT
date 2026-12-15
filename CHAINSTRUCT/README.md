# CHAINSTRUCT

CHAINSTRUCT (short form: `CHCT`) is a small scripting language for files ending
in `.CHAINSTRUCT`. Write the commands in a text editor, save the file, then run
it with `CHAINSTRUCT.cmd path\to\file.CHAINSTRUCT` or double-click it after
installing the file association.

## VS Code support

The local VS Code extension is in [`vscode-extension/`](./vscode-extension).
Open that folder in VS Code and press `F5` to test it in an Extension Development
Host. It provides `.CHAINSTRUCT` syntax highlighting, `COLORS.CLRS` theme colors,
live syntax diagnostics, and run/check commands.

To install it into your Windows VS Code user profile, double-click
[`INSTALL_VSCODE_EXTENSION.bat`](./INSTALL_VSCODE_EXTENSION.bat), approve the
replacement prompt if updating an existing install, and restart VS Code. Open a
`.CHAINSTRUCT` file to activate highlighting and diagnostics. Python must be
installed and available through the `py` command.

## Beginner tutorial

Create `hello.CHAINSTRUCT` beside `CHAINSTRUCT.cmd`:

```text
CHCT.VERSION = "1.0"

CHCT.VARIABLES = {
    ["NAME"] = "Mario",
    ["LANGUAGE"] = "CHAINSTRUCT"
}

CHCT.PRINT("Welcome to " .. CHCT.VARIABLES.LANGUAGE)
CHCT.PRINT("Hello, " .. CHCT.VARIABLES.NAME)
CHCT.FILES:CREATE(
    {"This file was made by CHAINSTRUCT."},
    ".",
    "welcome.txt"
)
```

Run it from Command Prompt:

```text
CHAINSTRUCT.cmd hello.CHAINSTRUCT
```

The script writes `welcome.txt` beside itself. `..` joins strings, variables
can be read with either `CHCT.VARIABLES.NAME` or
`CHCT.VARIABLES["NAME"]`, and command arguments may span multiple lines.

## Complete command reference

`CHCT` and `CHAINSTRUCT` are interchangeable.

### Values, output, and input

```text
CHCT.PRINT("Hello!")
CHCT.INPUT("What is your name?")
CHCT.RANDOM(1, 100)
CHCT.WAIT(2)
CHCT.VARIABLES = { ["NAME"] = "Mario", ["COUNT"] = 3 }
CHCT:EDITVARIABLE("COUNT", 4)
```

`INPUT` returns text and `RANDOM` returns an integer, so either can be nested in
another command, for example
`CHCT.PRINT("You rolled " .. CHCT.RANDOM(1, 6))`. `WAIT` accepts non-negative
seconds.

### Files and folders

```text
CHCT.FOLDERS:CREATE("reports", ".")
CHCT.FILES:CREATE({"first line", "second line"}, "reports", "notes.txt")
CHCT.FILES:READ("reports/notes.txt")
CHCT.DELETE("reports/notes.txt")
CHCT.RESTORE("notes.txt")
CHCT.COMPRESS("reports")
CHCT.DECOMPRESS("reports.chainstruct.zip")
CHCT.ENCRYPT("reports/notes.txt")
CHCT.DENCRYPT("reports/notes.txt.chainstruct.enc")
CHCT.FULLYDELETE("reports/notes.txt")
CHCT.CHANGENAME("reports/notes.txt","readme.txt")
CHCT.CHANGEPARENT("reports/readme.txt","downloads")
CHCT:RUNPROGRAM("tools/demo.exe")
CHCT:STOPPROGRAM("tools/demo.exe")
CHCT.RUNBATCOMMAND({"echo one","echo two"})
CHCT.SOUNDS:PLAY("music.wav")
CHCT.SOUNDS:STOP()
```

`FILES:CREATE` takes text (a string or list of strings), a parent folder, and a
file name. `FOLDERS:CREATE` takes a folder name and parent. The system-folder
aliases `DESKTOP`, `DOCUMENTS`, `DOWNLOADS`, `PICTURES`, `MUSIC`, and `VIDEOS`
can be used as parents. External folder access is automatically approved.
`DELETE` moves an item to `.CHAINSTRUCT_BIN`; `FULLYDELETE` removes the original
after archiving it. `ENCRYPT`/`DENCRYPT` use the project's legacy format and
should **not** be relied on to protect sensitive information.
Command names are case-insensitive. `CHANGENAME` changes a file or folder name,
and `CHANGEPARENT` moves it to a parent folder. `RUNPROGRAM` launches a program
or `.BAT`/`.CMD` file, while `STOPPROGRAM` terminates the matching running
process. `RUNBATCOMMAND` runs one Windows command or a list of commands.
`SOUNDS:PLAY` supports WAV and common Windows media formats; `SOUNDS:STOP`
stops the active sound.

Double-click `CHAINSTRUCT_APP.cmd` to open the desktop runner, choose a
`.CHAINSTRUCT` script, run it, stop it, or view its log.

### Math

```text
MATH.VARS.inf
MATH.VARS.log(100, 10)
MATH.VARS.min(4, 2, 7)
MATH.VARS.max({4, 2, 7})
```

### Screens

```text
CHCT.SCREEN:CREATE("Welcome", "cover.png")
CHCT.SCREEN:TEXT("Hello!")
CHCT.SCREEN:IMAGE("picture.png")
CHCT.SCREEN:ICON("app.ico")
CHCT.SCREEN:INPUT("name")
CHCT.SCREEN:BUTTON("Continue")
CHCT.SCREEN:SHOW()
```

### Plugins and downloads

```text
CHCT.PLUGINS:LIST()
CHCT.PLUGINS:INSTALL("https://github.com/owner/plugin-repository")
CHCT.PLUGINS:LOAD("hello", {["MESSAGE"] = "Hi"})
CHCT.PLUGINS:UPDATE("hello")
CHCT.PLUGINS:UNINSTALL("hello")
CHCT.IFGIT("https://github.com/owner/repository", "downloads")
```

Install downloads files but does not execute them. Load runs the selected
plugin after the runner's automatic yes response. Marketplace plugins require a `PLUGIN.json`
manifest; see [PLUGIN_GUIDE.md](./PLUGIN_GUIDE.md). Python plugins have full
Python process access and are **not sandboxed**. Only run Python plugins you
trust. CHAINSTRUCT plugins are restricted to their declared capabilities.

Standalone JSON plugins may be placed in `plugins/*.json`. Each plugin declares
its `Name`, `Version`, `Commands`, and `CommandFunctions`. A command's
`Parameters` use `par.<Name>` placeholders in its CHAINSTRUCT function strings.
For example:

```text
CHCT.PLUGINS:LOAD("BETTERJSONPLUGIN")
CHCT.FCREATE("file content", ".", "notes.txt")
```

Plugins may also be imported as script preamble statements. Imports run before
the remaining script commands:

```text
import "BETTERJSONPLUGIN"

CHCT.FCREATE("file content", ".", "notes.txt")
```

Both quoted names and bare names are accepted, and multiple plugins can be
imported together:

```text
import(BETTERJSONPLUGIN)
import "PLUGIN_ONE", "PLUGIN_TWO"
```

JSON commands are restricted to the permissions declared by that command.

### Debugging and errors

The runner writes a `.log` file beside the script. Parse/runtime errors include
the source line and, when possible, a likely command spelling:

```text
[ERROR] Line 14
Unknown CHAINSTRUCT command: CHAINSTRUCT.FILES:CREAT
Did you mean CHAINSTRUCT.FILES:CREATE()?
```

Every script run also appends its output to `logs/latest.log` and to
`CHAINSTRUCT/plugins/logs/latest.log`, and creates a per-run
`log(YYYY-MM-DD_HH-MM-SS-microseconds).log` in each `logs` folder. Standard
Python log messages and Python warnings are included in these files.

Run with `--step` to pause after each statement, `--inspect-vars` to print the
variable table after each statement, `--debug` to enable both, and `--no-update`
to skip the update check:

```text
CHAINSTRUCT.cmd hello.CHAINSTRUCT --step --inspect-vars
```

## Safety and version compatibility

The runner automatically answers **yes** to every confirmation. This includes
deletions, overwrites, downloads, updates, plugin execution, and access outside
the script directory. Only run scripts you trust. Plugin permissions are
listed in `PLUGIN.json`; the DSL runtime enforces declared filesystem and UI
capabilities. Permissions are not a sandbox for Python code.

Put `CHCT.VERSION = "1.0"` near the top of a script to declare its language
version. The current runtime accepts compatible 1.x scripts up to its own
version and rejects scripts requiring a newer or different major version.
Application updates use the separate repository-root `VERSION` file and are
also automatically confirmed.
