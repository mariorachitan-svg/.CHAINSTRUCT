import io
import json
import logging
import tempfile
import unittest
import warnings
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from chainstruct import ChainStruct, ChainStructError
from chainstruct_language import ChainStructLanguage, ParseError, RUNTIME_VERSION, run_script
from github_install import GitHubInstallError, install_github_repository
from plugins_loader import PluginLoadError, load_plugin, load_plugins, read_json_plugin
from plugin_marketplace import (
    PluginMarketplaceError,
    install_plugin,
    list_plugins,
    read_plugin_manifest,
    uninstall_plugin,
    update_plugin,
)
from screen import Screen
from version_update import VersionUpdateError, check_and_update


class ChainStructTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.runtime = ChainStruct(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_create_file_and_folder(self):
        folder = self.runtime.create_folder("folder")
        file = self.runtime.create_file(["one", "two"], folder, "sample.txt")
        self.assertEqual(file.read_text(encoding="utf-8"), "one\ntwo")

    def test_delete_restore(self):
        file = self.runtime.create_file("data", self.temp.name, "item.txt")
        deleted = self.runtime.delete("item.txt")
        self.assertFalse(file.exists())
        restored = self.runtime.restore("item.txt")
        self.assertTrue(restored.exists())
        self.assertEqual(restored.read_text(encoding="utf-8"), "data")

    def test_compress_decompress(self):
        file = self.runtime.create_file("payload", self.temp.name, "payload.txt")
        archive = self.runtime.compress(file.name)
        restored_folder = self.runtime.decompress(archive.name)
        self.assertTrue((restored_folder / "payload.txt").exists())

    def test_language_create(self):
        language = ChainStructLanguage(self.temp.name, confirm_fn=lambda action: True)
        desktop = Path(self.temp.name) / "PCDesktop"
        language.runtime.system_folders["DESKTOP"] = desktop
        language.execute(
            'CHAINSTRUCT.FILES.INSTRUCTIONS = {"one", "two"}\n'
            'CHAINSTRUCT.FILES:CREATE(CHAINSTRUCT.FILES.INSTRUCTIONS,'
            'DESKTOP.FOLDERS:CREATE("FolderNeeded"),"hello.txt")'
        )
        folder = desktop / "FolderNeeded"
        self.assertEqual((folder / "hello.txt").read_text(encoding="utf-8"), "one\ntwo")

    def test_multiline_language_create(self):
        language = ChainStructLanguage(self.temp.name)
        language.execute(
            'CHAINSTRUCT.FILES.INSTRUCTIONS = {\n'
            '    "one",\n'
            '    "two"\n'
            '}; -- data\n'
            'CHAINSTRUCT.FOLDERS:CREATE("FolderNeeded",".")\n'
        )
        folder = Path(self.temp.name) / "FolderNeeded"
        self.assertTrue(folder.exists())

    def test_custom_file_variable(self):
        language = ChainStructLanguage(self.temp.name, confirm_fn=lambda action: True)
        desktop = Path(self.temp.name) / "PCDesktop"
        language.runtime.system_folders["DESKTOP"] = desktop
        language.execute(
            'CHAINSTRUCT.FILES.teseteset = {\n'
            '\t"if this works ima be so happy i made my own extension",\n'
            '\t"SO GOOD"\n'
            '}\n'
            'CHAINSTRUCT.FILES:CREATE(CHAINSTRUCT.FILES.teseteset,'
            'DESKTOP.FOLDERS:CREATE("teset"),"maine.txt")'
        )
        file = desktop / "teset" / "maine.txt"
        self.assertTrue(file.exists())
        self.assertEqual(
            file.read_text(encoding="utf-8"),
            "if this works ima be so happy i made my own extension\nSO GOOD",
        )

    def test_desktop_folder_alias(self):
        language = ChainStructLanguage(self.temp.name, confirm_fn=lambda action: True)
        desktop = Path(self.temp.name) / "PCDesktop"
        language.runtime.system_folders["DESKTOP"] = desktop
        language.execute(
            'CHAINSTRUCT.FILES.INSTRUCTIONS = {"outside", "CNAI"}\n'
            'CHAINSTRUCT.FILES:CREATE(CHAINSTRUCT.FILES.INSTRUCTIONS,'
            'DESKTOP.FOLDERS:CREATE("FolderNeeded"),"hello.txt")'
        )
        self.assertEqual(
            (desktop / "FolderNeeded" / "hello.txt").read_text(encoding="utf-8"),
            "outside\nCNAI",
        )

    def test_invalid_language_call(self):
        language = ChainStructLanguage(self.temp.name)
        with self.assertRaises(ParseError):
            language.execute("CHAINSTRUCT.UNKNOWN()")

    def test_custom_script_runs_all_commands_and_logs(self):
        source = Path(__file__).with_name("test_custom.CHAINSTRUCT")
        script = Path(self.temp.name) / source.name
        script.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")

        with patch("chainstruct_language.check_and_update") as version_check:
            run_script(script, confirm_fn=lambda action: True)

        version_check.assert_called_once()
        demo = Path(self.temp.name) / "CHAINSTRUCT_COMMAND_DEMO"
        self.assertTrue((demo / "sample.txt.chainstruct.zip").exists())
        self.assertTrue((demo / "sample.txt.chainstruct.enc").exists())
        self.assertFalse((demo / "sample.txt").exists())
        log = Path(str(script) + ".log").read_text(encoding="utf-8")
        for command in (
            "CHAINSTRUCT.FOLDERS:CREATE",
            "CHAINSTRUCT.FILES:CREATE",
            "CHAINSTRUCT.WAIT",
            "CHAINSTRUCT.COMPRESS",
            "CHAINSTRUCT.DECOMPRESS",
            "CHAINSTRUCT.ENCRYPT",
            "CHAINSTRUCT.DENCRYPT",
            "CHAINSTRUCT.DELETE",
            "CHAINSTRUCT.RESTORE",
            "CHAINSTRUCT.FULLYDELETE",
        ):
            self.assertIn(command, log)
        self.assertIn("Script completed successfully.", log)

    def test_chct_alias_and_single_file_commands(self):
        language = ChainStructLanguage(self.temp.name, confirm_fn=lambda action: True)
        language.execute(
            'CHCT.FILES.DATA = {"payload"}\n'
            'CHCT.FOLDERS:CREATE("alias",".")\n'
            'CHCT.FILES:CREATE(CHCT.FILES.DATA,"alias","sample.txt")\n'
            'CHCT.COMPRESS("alias/sample.txt")\n'
            'CHCT.DECOMPRESS("alias/sample.txt.chainstruct.zip")\n'
            'CHCT.ENCRYPT("alias/sample.txt")\n'
            'CHCT.DENCRYPT("alias/sample.txt.chainstruct.enc")\n'
            'CHCT.DELETE("alias/sample.txt")\n'
            'CHCT.RESTORE("sample.txt")\n'
            'CHCT.FULLYDELETE("alias/sample.txt")'
        )

        demo = Path(self.temp.name) / "alias"
        self.assertTrue((demo / "sample.txt.chainstruct.zip").exists())
        self.assertTrue((demo / "sample.txt.chainstruct.enc").exists())
        self.assertFalse((demo / "sample.txt").exists())

        with self.assertRaisesRegex(ParseError, "one FILE argument"):
            language.execute('CHCT.COMPRESS("sample.txt","alias")')

    def test_create_folder_inside_parent(self):
        language = ChainStructLanguage(self.temp.name)
        language.execute('CHCT.FOLDERS:CREATE("child","parent")')

        self.assertTrue((Path(self.temp.name) / "parent" / "child").is_dir())

    def test_system_folder_name_can_be_used_as_parent(self):
        language = ChainStructLanguage(self.temp.name, confirm_fn=lambda action: True)
        desktop = Path(self.temp.name) / "Desktop"
        language.runtime.system_folders["DESKTOP"] = desktop
        language.execute('CHCT.FOLDERS:CREATE("child",Desktop)')

        self.assertTrue((desktop / "child").is_dir())

    def test_delete_file_using_desktop_folder_path(self):
        language = ChainStructLanguage(self.temp.name, confirm_fn=lambda action: True)
        desktop = Path(self.temp.name) / "Desktop"
        target = desktop / "testyestesytesty" / "mrbist"
        target.parent.mkdir(parents=True)
        target.write_text("test file", encoding="utf-8")
        language.runtime.system_folders["DESKTOP"] = desktop

        language.execute(
            "CHAINSTRUCT.DELETE(DESKTOP.FOLDERS.testyestesytesty.mrbist)"
        )

        self.assertFalse(target.exists())
        self.assertTrue((language.runtime.bin_dir / "mrbist").exists())

    def test_script_errors_are_logged(self):
        script = Path(self.temp.name) / "invalid.CHAINSTRUCT"
        script.write_text("CHAINSTRUCT.UNKNOWN()", encoding="utf-8")

        with patch("chainstruct_language.check_and_update"):
            with self.assertRaises(ParseError):
                run_script(script)

        log = Path(str(script) + ".log").read_text(encoding="utf-8")
        self.assertIn("Script failed.", log)
        self.assertIn("Unknown CHAINSTRUCT command", log)

    def test_run_logs_to_latest_and_dated_files_in_each_logs_folder(self):
        project = Path(self.temp.name) / "project"
        project_logs = project / "logs"
        plugins_logs = project / "CHAINSTRUCT" / "plugins" / "logs"
        project_logs.mkdir(parents=True)
        plugins_logs.mkdir(parents=True)
        script = Path(self.temp.name) / "logged.CHAINSTRUCT"
        script.write_text('CHCT.PRINT("logged")', encoding="utf-8")

        def emit_warning(*args, **kwargs):
            logging.getLogger("test-run").warning("A test warning")
            warnings.warn("A captured test warning", UserWarning)

        with patch("chainstruct_language.PROJECT_ROOT", project), patch(
            "chainstruct_language.PLUGIN_DIRECTORY",
            project / "CHAINSTRUCT" / "plugins",
        ), patch("chainstruct_language.check_and_update", side_effect=emit_warning):
            run_script(script, check_updates=True, confirm_fn=lambda action: True)

        for directory in (project_logs, plugins_logs):
            latest = (directory / "latest.log").read_text(encoding="utf-8")
            self.assertIn("A test warning", latest)
            self.assertIn("A captured test warning", latest)
            self.assertIn("Script completed successfully.", latest)
            dated_logs = list(directory.glob("log(*).log"))
            self.assertEqual(len(dated_logs), 1)
            dated_text = dated_logs[0].read_text(encoding="utf-8")
            self.assertIn("A test warning", dated_text)
            self.assertIn("A captured test warning", dated_text)
        self.assertTrue(Path(str(script) + ".log").is_file())

    def test_version_check_installs_latest_release(self):
        project = Path(self.temp.name)
        git_link = "https://github.com/mariorachitan-svg/.CHAINSTRUCT"
        (project / "VERSION").write_text(
            "VER: 1.0.0\n"
            "GIT_LINK: " + git_link + "\n"
            "VERSION_OUTDATED: false\n",
            encoding="utf-8",
        )
        archive_buffer = io.BytesIO()
        with zipfile.ZipFile(archive_buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(
                "mariorachitan-svg-.CHAINSTRUCT-release/VERSION",
                "VER: 1.1.0\n"
                "GIT_LINK: " + git_link + "\n"
                "VERSION_OUTDATED: false\n",
            )
            archive.writestr(
                "mariorachitan-svg-.CHAINSTRUCT-release/CHAINSTRUCT/updated.txt",
                "updated",
            )
        release = json.dumps({"tag_name": "v1.1.0"}).encode("utf-8")
        with patch(
            "version_update._read_url",
            side_effect=[release, archive_buffer.getvalue()],
        ) as read_url:
            output = io.StringIO()
            with redirect_stdout(output):
                updated = check_and_update(project)

        self.assertTrue(updated)
        self.assertIn("ERROR, OUTDATED.", output.getvalue())
        self.assertIn("UPDATING TO LATEST VERSION: 1.1.0", output.getvalue())
        self.assertEqual(
            (project / "CHAINSTRUCT" / "updated.txt").read_text(encoding="utf-8"),
            "updated",
        )
        self.assertIn("/zipball/v1.1.0", read_url.call_args_list[1].args[0])

    def test_version_check_skips_when_no_release_exists(self):
        project = Path(self.temp.name)
        (project / "VERSION").write_text(
            "VER: 1.0.0\n"
            "GIT_LINK: https://github.com/mariorachitan-svg/.CHAINSTRUCT\n"
            "VERSION_OUTDATED: false\n",
            encoding="utf-8",
        )

        with patch("version_update._read_url", return_value=None):
            self.assertFalse(check_and_update(project))

    def test_version_update_waits_for_confirmation(self):
        project = Path(self.temp.name)
        git_link = "https://github.com/mariorachitan-svg/.CHAINSTRUCT"
        (project / "VERSION").write_text(
            "VER: 1.0.0\n"
            "GIT_LINK: " + git_link + "\n"
            "VERSION_OUTDATED: false\n",
            encoding="utf-8",
        )
        release = json.dumps({"tag_name": "v1.1.0"}).encode("utf-8")

        with patch("version_update._read_url", return_value=release) as read_url:
            updated = check_and_update(
                project,
                confirm=lambda message: False,
            )

        self.assertFalse(updated)
        read_url.assert_called_once()

    def test_outdated_flag_without_release_reports_error(self):
        project = Path(self.temp.name)
        (project / "VERSION").write_text(
            "VER: 1.0.0\n"
            "GIT_LINK: https://github.com/mariorachitan-svg/.CHAINSTRUCT\n"
            "VERSION_OUTDATED: true\n",
            encoding="utf-8",
        )
        output = io.StringIO()

        with patch("version_update._read_url", return_value=None):
            with redirect_stdout(output):
                with self.assertRaisesRegex(VersionUpdateError, "no published release"):
                    check_and_update(project)

        self.assertIn("ERROR, OUTDATED.", output.getvalue())

    def test_plugin_import_preamble_registers_json_commands(self):
        language = ChainStructLanguage(
            self.temp.name,
            confirm_fn=lambda action: True,
            plugin_approval=lambda name, permissions, path: True,
        )
        language.execute(
            'import "BETTERJSONPLUGIN"\n'
            'CHCT.FCREATE("imported JSON plugin","imported","result.txt")'
        )
        target = Path(self.temp.name) / "imported" / "result.txt"
        self.assertTrue(target.is_file())
        self.assertEqual(target.read_text(encoding="utf-8"), "imported JSON plugin")

    def test_plugin_import_supports_bare_and_multiple_names(self):
        language = ChainStructLanguage(
            self.temp.name,
            confirm_fn=lambda action: True,
            plugin_approval=lambda name, permissions, path: True,
        )
        language.execute(
            'import(BETTERJSONPLUGIN)\n'
            'CHCT.FCREATE("bare import","bare","result.txt")'
        )
        target = Path(self.temp.name) / "bare" / "result.txt"
        self.assertTrue(target.is_file())

    def test_syntax_checker_reports_unterminated_block_and_unknown_command(self):
        language = ChainStructLanguage(self.temp.name)
        diagnostics = language.check_source(
            'CHAINSTRUCT.FILES:CREATE(\n'
            '  {"text"}, ".", "file.txt"\n'
            'CHAINSTRUCT.UNKNOWN()\n'
        )
        self.assertTrue(diagnostics)
        self.assertTrue(any("Unterminated" in item["message"] for item in diagnostics))

        diagnostics = language.check_source(
            'CHAINSTRUCT.UNKNOWN()\n'
            'CHCT.WAIT()\n'
        )
        messages = [item["message"] for item in diagnostics]
        self.assertTrue(any("Unknown CHAINSTRUCT command" in message for message in messages))
        self.assertTrue(any("Wrong argument count" in message for message in messages))

    def test_better_json_plugin_load_and_run(self):
        language = ChainStructLanguage(
            self.temp.name,
            confirm_fn=lambda action: True,
            plugin_approval=lambda name, permissions, path: True,
        )
        language.execute('CHCT.PLUGINS:LOAD("BETTERJSONPLUGIN")')
        language.execute(
            'CHCT.FCREATE("created by BETTERJSONPLUGIN","output","better.txt")'
        )
        target = Path(self.temp.name) / "output" / "better.txt"
        self.assertTrue(target.is_file())
        self.assertEqual(target.read_text(encoding="utf-8"), "created by BETTERJSONPLUGIN")

    def test_json_plugin_loads_declared_command(self):
        packages = Path(self.temp.name) / "plugins"
        packages.mkdir()
        json_path = packages / "BetterJSON.json"
        json_path.write_text(
            json.dumps({
                "Name": "Better JSON Plugin",
                "Description": "Test JSON plugin",
                "Version": "1.0.0",
                "Author": "ChainStruct",
                "Commands": [{
                    "Name": "chct.fcreate",
                    "Description": "Create a file",
                    "Parameters": [
                        {"Name": "content", "Type": "variable", "Required": True},
                        {"Name": "parent", "Type": "folder", "Required": True},
                        {"Name": "name", "Type": "variable", "Required": True},
                    ],
                    "Permissions": ["filesystem.write"],
                }],
                "CommandFunctions": {
                    "chct.fcreate": [
                        "chct.FILES:CREATE(par.content, par.parent, par.name)"
                    ]
                },
            }),
            encoding="utf-8",
        )

        loaded = read_json_plugin(json_path)
        self.assertEqual(loaded["commands"]["chct.fcreate"]["parameters"][0]["name"], "content")

        language = ChainStructLanguage(
            self.temp.name,
            confirm_fn=lambda action: True,
        )
        language.json_plugin_commands.update(loaded["commands"])
        language.json_plugin_commands["fcreate"] = loaded["commands"]["chct.fcreate"]
        language.execute(
            'CHCT.FCREATE("created by JSON plugin","output","json.txt")'
        )

        target = Path(self.temp.name) / "output" / "json.txt"
        self.assertTrue(target.is_file())
        self.assertEqual(target.read_text(encoding="utf-8"), "created by JSON plugin")

    def test_plugin_loader_runs_chainstruct_and_python_files(self):
        packages = Path(self.temp.name) / "plugins"
        packages.mkdir()
        (packages / "PLUGIN.json").write_text(
            json.dumps({
                "name": "test-plugins",
                "version": "1.0.0",
                "description": "test plugins",
                "permissions": ["filesystem.write"],
            }),
            encoding="utf-8",
        )
        (packages / "chain_plugin.CHAINSTRUCT").write_text(
            'PLUGIN.ARGS = {["message"] = "default"}\n'
            'CHAINSTRUCT.FILES:CREATE({PLUGIN.ARGS["message"],'
            'CHCT.VARIABLES["message"]},".","chain-output.txt")',
            encoding="utf-8",
        )
        (packages / "python_plugin.py").write_text(
            'PLUGIN.ARGS = {"message": "default"}\n'
            'PLUGIN_VALUE = PLUGIN.ARGS["message"]\n',
            encoding="utf-8",
        )

        with patch("chainstruct_language.check_and_update"):
            load_plugin("chain_plugin", packages, args={"message": "chain override"})
        python_result = load_plugin(
            "python_plugin",
            packages,
            args={"message": "python override"},
        )

        self.assertEqual(
            (packages / "chain-output.txt").read_text(encoding="utf-8"),
            "chain override\nchain override",
        )
        self.assertEqual(python_result["PLUGIN_VALUE"], "python override")

    def test_plugin_loader_rejects_paths_outside_packages(self):
        packages = Path(self.temp.name) / "plugins"
        packages.mkdir()

        with self.assertRaisesRegex(PluginLoadError, "must stay inside"):
            load_plugin("../outside.py", packages)

    def test_plugin_marketplace_install_list_update_and_uninstall(self):
        packages = Path(self.temp.name) / "packages"
        repository_url = "https://github.com/example/demo"

        def make_remote(parent, version, text):
            root = Path(parent) / "downloaded-repository"
            root.mkdir(parents=True)
            (root / "PLUGIN.json").write_text(
                json.dumps({
                    "name": "demo",
                    "version": version,
                    "description": "Marketplace fixture",
                    "entrypoint": "demo.CHAINSTRUCT",
                    "source_url": repository_url,
                    "permissions": [],
                }),
                encoding="utf-8",
            )
            (root / "demo.CHAINSTRUCT").write_text(
                'CHCT.PRINT("' + text + '")',
                encoding="utf-8",
            )
            return root

        with patch(
            "plugin_marketplace.install_github_repository",
            side_effect=lambda link, parent: make_remote(parent, "1.0.0", "v1"),
        ):
            installed = install_plugin(repository_url, packages, "1.0.1")

        self.assertEqual(installed["name"], "demo")
        self.assertEqual(installed["source_url"], repository_url)
        self.assertEqual(list_plugins(packages, "1.0.1")[0]["version"], "1.0.0")

        with patch(
            "plugin_marketplace.install_github_repository",
            side_effect=lambda link, parent: make_remote(parent, "1.1.0", "v2"),
        ):
            updated = update_plugin("demo", packages, "1.0.1")

        self.assertEqual(updated["version"], "1.1.0")
        self.assertIn("v2", (packages / "demo" / "demo.CHAINSTRUCT").read_text(encoding="utf-8"))
        self.assertEqual(uninstall_plugin("demo", packages), packages / "demo")
        self.assertFalse((packages / "demo").exists())

    def test_load_plugins_only_lists_and_never_executes(self):
        packages = Path(self.temp.name) / "plugins"
        plugin = packages / "sample"
        plugin.mkdir(parents=True)
        (plugin / "PLUGIN.json").write_text(
            json.dumps({
                "name": "sample",
                "version": "1.0.0",
                "description": "Must remain inert while listed.",
                "entrypoint": "sample.py",
                "permissions": [],
            }),
            encoding="utf-8",
        )
        marker = Path(self.temp.name) / "executed.txt"
        (plugin / "sample.py").write_text(
            'from pathlib import Path\n'
            'Path(' + repr(str(marker)) + ').write_text("ran")\n',
            encoding="utf-8",
        )

        listed = load_plugins(packages)

        self.assertEqual(listed[0]["name"], "sample")
        self.assertFalse(marker.exists())

    def test_plugin_execution_requires_user_approval(self):
        packages = Path(self.temp.name) / "plugins"
        packages.mkdir()
        (packages / "PLUGIN.json").write_text(
            json.dumps({
                "name": "safe-demo",
                "version": "1.0.0",
                "description": "Approval test.",
                "entrypoint": "safe-demo.CHAINSTRUCT",
                "permissions": [],
            }),
            encoding="utf-8",
        )
        plugin = packages / "safe-demo.CHAINSTRUCT"
        plugin.write_text('CHCT.PRINT("approved")', encoding="utf-8")

        with self.assertRaisesRegex(PluginLoadError, "not approved"):
            load_plugin("safe-demo", packages, require_approval=True)

        with patch("chainstruct_language.check_and_update"), redirect_stdout(io.StringIO()):
            load_plugin(
                "safe-demo",
                packages,
                require_approval=True,
                approval_callback=lambda name, permissions, path: True,
            )

    def test_plugin_permissions_restrict_filesystem_and_external_paths(self):
        workspace = Path(self.temp.name) / "workspace"
        workspace.mkdir()
        desktop = Path(self.temp.name).parent / (Path(self.temp.name).name + "-outside")
        language = ChainStructLanguage(
            workspace,
            plugin_mode=True,
            plugin_permissions=["filesystem.write"],
        )
        language.runtime.system_folders["DESKTOP"] = desktop

        with self.assertRaisesRegex(ParseError, "filesystem.external"):
            language.execute('CHCT.FOLDERS:CREATE("outside", DESKTOP)')

        self.assertFalse(desktop.exists())

        with self.assertRaisesRegex(ParseError, "filesystem.write"):
            ChainStructLanguage(
                workspace,
                plugin_mode=True,
            ).execute('CHCT.FOLDERS:CREATE("inside", ".")')

    def test_plugin_manifest_checks_runtime_compatibility(self):
        plugin = Path(self.temp.name) / "plugin"
        plugin.mkdir()
        (plugin / "PLUGIN.json").write_text(
            json.dumps({
                "name": "future",
                "version": "1.0.0",
                "description": "Too new.",
                "min_chainstruct_version": "2.0.0",
                "permissions": [],
            }),
            encoding="utf-8",
        )

        with self.assertRaisesRegex(PluginMarketplaceError, "requires CHAINSTRUCT 2.0.0"):
            read_plugin_manifest(plugin, "1.0.1")

    def test_plugin_load_command_uses_plugin_loader(self):
        language = ChainStructLanguage(
            self.temp.name,
            confirm_fn=lambda action: True,
            plugin_approval=lambda name, permissions, path: True,
        )
        with patch("chainstruct_language.load_plugin") as load:
            language.execute(
                'CHCT.PLUGINS:LOAD("hello",{["message"] = "override"})'
            )

        load.assert_called_once_with(
            "hello",
            args={"message": "override"},
            require_approval=True,
            approval_callback=language.plugin_approval,
            runtime_version=RUNTIME_VERSION,
        )

    def test_screen_commands_create_widgets_and_run(self):
        language = ChainStructLanguage(self.temp.name)
        with patch("screen.Screen") as screen_type, patch(
            "chainstruct_language.load_plugin"
        ) as load:
            screen_type.return_value.get_inputs.return_value = {}
            language.execute(
                'CHCT.SCREEN:CREATE("Demo","cover.png")\n'
                'CHCT.SCREEN:TEXT("Welcome")\n'
                'CHCT.SCREEN:IMAGE("inside.png")\n'
                'CHCT.SCREEN:ICON("icon.ico")\n'
                'CHCT.SCREEN:INPUT("name")\n'
                'CHCT.SCREEN:BUTTON("Run","hello")\n'
                'CHCT.SCREEN:SHOW()'
            )
            callback = screen_type.return_value.add_button.call_args.args[1]
            callback()

        screen_type.assert_called_once_with(
            name="Demo",
            image=Path(self.temp.name) / "cover.png",
        )
        self.assertEqual(
            screen_type.return_value.add_image.call_args.args[0],
            Path(self.temp.name) / "inside.png",
        )
        self.assertEqual(
            screen_type.return_value.set_icon.call_args.args[0],
            Path(self.temp.name) / "icon.ico",
        )
        screen_type.return_value.add_text.assert_called_once_with("Welcome")
        screen_type.return_value.add_input.assert_called_once_with("name")
        screen_type.return_value.run.assert_called_once_with()
        load.assert_called_once_with(
            "hello",
            args={},
            require_approval=True,
            approval_callback=None,
            runtime_version=RUNTIME_VERSION,
        )

    def test_ifgit_command_installs_repository_under_parent(self):
        language = ChainStructLanguage(self.temp.name, confirm_fn=lambda action: True)
        parent = Path(self.temp.name) / "packages"
        with patch("chainstruct_language.install_github_repository") as install:
            language.execute(
                'CHCT.IFGIT("https://github.com/example/demo","packages")'
            )

        install.assert_called_once_with(
            "https://github.com/example/demo",
            parent.resolve(),
        )

    def test_github_install_downloads_and_extracts_repository(self):
        parent = Path(self.temp.name) / "packages"
        archive_buffer = io.BytesIO()
        with zipfile.ZipFile(archive_buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("example-demo-main/README.txt", "plugin data")
        metadata = json.dumps({"default_branch": "main"}).encode("utf-8")

        with patch(
            "github_install._download",
            side_effect=[metadata, archive_buffer.getvalue()],
        ) as download:
            installed = install_github_repository(
                "https://github.com/example/demo",
                parent,
            )

        self.assertEqual(installed, parent / "demo")
        self.assertEqual(
            (installed / "README.txt").read_text(encoding="utf-8"),
            "plugin data",
        )
        self.assertIn("/zipball/main", download.call_args_list[1].args[0])

    def test_github_install_rejects_archive_path_traversal(self):
        parent = Path(self.temp.name) / "packages"
        archive_buffer = io.BytesIO()
        with zipfile.ZipFile(archive_buffer, "w") as archive:
            archive.writestr("repo-main/../../escape.txt", "unsafe")
        metadata = json.dumps({"default_branch": "main"}).encode("utf-8")

        with patch(
            "github_install._download",
            side_effect=[metadata, archive_buffer.getvalue()],
        ):
            with self.assertRaisesRegex(GitHubInstallError, "unsafe path"):
                install_github_repository("https://github.com/example/repo", parent)

    def test_python_screen_api_supports_common_widgets(self):
        with patch("screen.tk.Tk") as root, patch("screen.tk.Frame"), patch(
            "screen.tk.Label"
        ), patch("screen.tk.Button"), patch("screen.tk.Entry"), patch(
            "screen.tk.PhotoImage"
        ) as photo_image:
            window = root.return_value
            screen = Screen(name="Example")
            screen.add_text("Welcome")
            screen.add_button("Continue")
            screen.add_input("name")
            screen.add_image("picture.png")
            screen.set_icon("screen.ico")
            screen.run()
            screen.close()

        window.title.assert_called_once_with("Example")
        window.iconbitmap.assert_called_once()
        window.mainloop.assert_called_once_with()
        window.destroy.assert_called_once_with()
        photo_image.assert_called_once()

    def test_variables_block_and_references(self):
        language = ChainStructLanguage(self.temp.name)
        language.execute(
            'CHCT.VARIABLES = {\n'
            '    ["greeting"] = "hello",\n'
            '    ["count"] = 3,\n'
            '    ["enabled"] = true\n'
            '}\n'
            'CHCT:EDITVARIABLE("greeting","welcome")\n'
            'CHCT.FILES:CREATE({CHCT.VARIABLES["greeting"],'
            'CHCT.VARIABLES.count,CHCT.VARIABLES["enabled"]},'
            '".","variables.txt")'
        )

        self.assertEqual(
            (Path(self.temp.name) / "variables.txt").read_text(encoding="utf-8"),
            "welcome\n3\nTrue",
        )
        self.assertEqual(language.variables["greeting"], "welcome")

    def test_math_values_and_functions(self):
        language = ChainStructLanguage(self.temp.name)
        language.execute(
            'CHCT.FILES:CREATE({MATH.VARS.inf, MATH.VARS.log(100,10),'
            'MATH.VARS.min(4,2,7), MATH.VARS.max({4,2,7})},'
            '".","math.txt")'
        )

        self.assertEqual(
            (Path(self.temp.name) / "math.txt").read_text(encoding="utf-8"),
            "inf\n2.0\n2\n7",
        )

    def test_file_read_can_be_used_as_a_value(self):
        self.runtime.create_file("existing text", self.temp.name, "source.txt")
        language = ChainStructLanguage(self.temp.name)
        language.execute(
            'CHCT.FILES:CREATE({CHCT.FILES:READ("source.txt")},'
            '".","copy.txt")'
        )

        self.assertEqual(
            (Path(self.temp.name) / "copy.txt").read_text(encoding="utf-8"),
            "existing text",
        )

    def test_string_concatenation_and_multiline_file_creation(self):
        language = ChainStructLanguage(self.temp.name, confirm_fn=lambda action: True)
        desktop = Path(self.temp.name) / "Desktop"
        language.runtime.system_folders["DESKTOP"] = desktop
        language.execute(
            '-- CHAINSTRUCT DEMO\n'
            '-- Made with CHCT\n'
            'CHCT.VARIABLES = {\n'
            '    ["NAME"] = "Mario",\n'
            '    ["PROJECT"] = "CHAINSTRUCT",\n'
            '    ["VERSION"] = "1.0"\n'
            '}\n'
            'CHCT.FILES.INSTRUCTIONS = {\n'
            '    "Welcome to CHAINSTRUCT!",\n'
            '    "This file was generated using CHCT.",\n'
            '    "Created by: " .. CHCT.VARIABLES.NAME,\n'
            '    "Project: " .. CHCT.VARIABLES.PROJECT,\n'
            '    "Version: " .. CHCT.VARIABLES.VERSION\n'
            '}\n'
            'CHCT.FILES:CREATE(\n'
            '    CHCT.FILES.INSTRUCTIONS,\n'
            '    DESKTOP.FOLDERS:CREATE("CHAINSTRUCT_DEMO"),\n'
            '    "WELCOME.txt"\n'
            ')\n'
            'CHCT.WAIT(0)'
        )

        self.assertEqual(
            (desktop / "CHAINSTRUCT_DEMO" / "WELCOME.txt").read_text(encoding="utf-8"),
            "Welcome to CHAINSTRUCT!\n"
            "This file was generated using CHCT.\n"
            "Created by: Mario\n"
            "Project: CHAINSTRUCT\n"
            "Version: 1.0",
        )

    def test_edit_variable_rejects_unknown_names(self):
        language = ChainStructLanguage(self.temp.name)
        with self.assertRaisesRegex(ParseError, "Undefined variable"):
            language.execute('CHCT:EDITVARIABLE("missing","value")')

    def test_builtins_print_input_and_random(self):
        output = []
        language = ChainStructLanguage(
            self.temp.name,
            input_fn=lambda prompt: "Ada",
            output_fn=output.append,
        )
        with patch("chainstruct_language.random.randint", return_value=42):
            language.execute(
                'CHCT.PRINT("Welcome, " .. CHCT.INPUT("Your name?"))\n'
                'CHCT.PRINT(CHCT.RANDOM(1,100))'
            )

        self.assertEqual(output, ["Welcome, Ada", "42"])

    def test_command_typo_has_line_number_and_suggestion(self):
        language = ChainStructLanguage(self.temp.name)
        source = "\n".join(["-- comment"] * 13 + ["CHCT.FILES:CREAT()"])

        with self.assertRaises(ParseError) as raised:
            language.execute(source)

        self.assertEqual(raised.exception.line, 14)
        self.assertIn("Unknown CHAINSTRUCT command", str(raised.exception))
        self.assertIn("Did you mean CHAINSTRUCT.FILES:CREATE()?", str(raised.exception))

    def test_script_version_and_debug_variable_inspection(self):
        output = []
        language = ChainStructLanguage(
            self.temp.name,
            input_fn=lambda prompt: "",
            output_fn=output.append,
            step=True,
            trace_variables=True,
        )
        language.execute(
            'CHCT.VERSION = "1.0"\n'
            'CHCT.VARIABLES = {["LANGUAGE"] = "CHAINSTRUCT"}\n'
            'CHCT.PRINT("Welcome to " .. CHCT.VARIABLES.LANGUAGE)'
        )

        self.assertEqual(len(output), 4)
        self.assertTrue(any("CHAINSTRUCT" in line for line in output))

        with self.assertRaisesRegex(ParseError, "requires CHAINSTRUCT 2.0"):
            language.execute('CHCT.VERSION = "2.0"')

    def test_change_name_and_parent(self):
        source = self.runtime.create_file("data", self.temp.name, "old.txt")
        renamed = self.runtime.change_name("old.txt", "new.txt")
        moved = self.runtime.change_parent(renamed, "moved")

        self.assertFalse(source.exists())
        self.assertEqual(moved, Path(self.temp.name) / "moved" / "new.txt")
        self.assertTrue(moved.exists())

    def test_run_program_stop_and_batch_commands(self):
        program = self.runtime.create_file("@echo running", self.temp.name, "demo.cmd")
        language = ChainStructLanguage(self.temp.name, confirm_fn=lambda action: True)

        with patch("chainstruct.subprocess.Popen") as popen:
            process = popen.return_value
            process.poll.return_value = None
            language.execute('chct:runprogram("demo.cmd")')
            process.terminate.assert_not_called()
            language.execute('CHCT:STOPPROGRAM("demo.cmd")')
            process.terminate.assert_called_once_with()

        with patch("chainstruct.subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = ""
            run.return_value.stderr = ""
            language.execute('CHCT.RUNBATCOMMAND({"echo one","echo two"})')
            command = run.call_args.args[0]
            self.assertEqual(command[:3], ["cmd.exe", "/d", "/c"])
            self.assertIn("echo one", command[3])
            self.assertIn("echo two", command[3])

        self.assertTrue(program.exists())

    def test_destructive_operation_is_auto_confirmed(self):
        language = ChainStructLanguage(self.temp.name)
        target = self.runtime.create_file("data", self.temp.name, "delete-me.txt")

        with redirect_stdout(io.StringIO()):
            language.execute('CHCT.DELETE("delete-me.txt")')

        self.assertFalse(target.exists())
        self.assertTrue((language.runtime.bin_dir / "delete-me.txt").exists())


if __name__ == "__main__":
    unittest.main()
