# CHAINSTRUCT plugin guide

Plugins live in `CHAINSTRUCT\plugins`. Marketplace installation stores each
plugin in its own folder and does not run it automatically.

## Manifest

Every marketplace plugin must include a `PLUGIN.json` at the repository root:

```json
{
  "name": "hello",
  "version": "1.0.0",
  "description": "A short explanation of the plugin.",
  "entrypoint": "hello.CHAINSTRUCT",
  "min_chainstruct_version": "1.0.0",
  "max_chainstruct_version": "1.9.9",
  "permissions": ["filesystem.write"]
}
```

`name` may contain letters, numbers, `_`, and `-`. Versions use `X.Y.Z`.
`entrypoint` must point to a `.CHAINSTRUCT` or `.py` file within the plugin
folder. `source_url` is added during marketplace installation and is used by
the update command. Supported declared permissions are:

- `filesystem.read`
- `filesystem.write`
- `filesystem.delete`
- `filesystem.external`
- `network`
- `ui`

The DSL runtime checks these permissions and asks the user before executing a
plugin. Python plugins are not sandboxed; their manifest is informational and
they can access Python's full process and filesystem capabilities. Do not
install or run Python plugins unless you trust their author and source.

## CHAINSTRUCT plugin example

`hello.CHAINSTRUCT`:

```text
PLUGIN.ARGS = {
    ["MESSAGE"] = "Hello from my plugin!"
}

CHCT.PRINT(PLUGIN.ARGS.MESSAGE)
```

Load with:

```text
CHCT.PLUGINS:LOAD("hello", {["MESSAGE"] = "Hello, Mario!"})
```

## Marketplace operations

```text
CHCT.PLUGINS:INSTALL("https://github.com/owner/plugin-repository")
CHCT.PLUGINS:LIST()
CHCT.PLUGINS:UPDATE("hello")
CHCT.PLUGINS:UNINSTALL("hello")
```

An install must be an HTTPS GitHub repository with a valid manifest and
compatible runtime version. Updating replaces the installed plugin folder only
after the new archive has passed validation. Uninstall and update require
confirmation. `CHCT.IFGIT(URL, PARENT)` is a general repository downloader; it
does not validate plugin metadata and never executes downloaded files.
