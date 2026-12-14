import io
import json
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from chainstruct import ChainStruct, ChainStructError
from chainstruct_language import ChainStructLanguage, ParseError, run_script
from plugins_loader import PluginLoadError, load_plugin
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
        language = ChainStructLanguage(self.temp.name)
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
        language = ChainStructLanguage(self.temp.name)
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
        language = ChainStructLanguage(self.temp.name)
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
            run_script(script)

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
        language = ChainStructLanguage(self.temp.name)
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
        language = ChainStructLanguage(self.temp.name)
        desktop = Path(self.temp.name) / "Desktop"
        language.runtime.system_folders["DESKTOP"] = desktop
        language.execute('CHCT.FOLDERS:CREATE("child",Desktop)')

        self.assertTrue((desktop / "child").is_dir())

    def test_delete_file_using_desktop_folder_path(self):
        language = ChainStructLanguage(self.temp.name)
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

    def test_plugin_loader_runs_chainstruct_and_python_files(self):
        packages = Path(self.temp.name) / "plugins"
        packages.mkdir()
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

    def test_plugin_load_command_uses_plugin_loader(self):
        language = ChainStructLanguage(self.temp.name)
        with patch("chainstruct_language.load_plugin") as load:
            language.execute(
                'CHCT.PLUGINS:LOAD("hello",{["message"] = "override"})'
            )

        load.assert_called_once_with("hello", args={"message": "override"})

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
        load.assert_called_once_with("hello", args={})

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

    def test_edit_variable_rejects_unknown_names(self):
        language = ChainStructLanguage(self.temp.name)
        with self.assertRaisesRegex(ParseError, "Undefined variable"):
            language.execute('CHCT:EDITVARIABLE("missing","value")')


if __name__ == "__main__":
    unittest.main()
