import tempfile
import unittest
from pathlib import Path

from chainstruct import ChainStruct, ChainStructError
from chainstruct_language import ChainStructLanguage, ParseError, run_script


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

        run_script(script)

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

        with self.assertRaises(ParseError):
            run_script(script)

        log = Path(str(script) + ".log").read_text(encoding="utf-8")
        self.assertIn("Script failed.", log)
        self.assertIn("Unknown CHAINSTRUCT command", log)


if __name__ == "__main__":
    unittest.main()
