import sys
import winreg
from pathlib import Path


def install():
    folder = Path(__file__).resolve().parent
    interpreter = Path(sys.executable).resolve()
    launcher = (folder / "chainstruct_language.py").resolve()
    command = '"{0}" "{1}" "%1"'.format(interpreter, launcher)

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"SOFTWARE\Classes\.CHAINSTRUCT") as key:
        winreg.SetValue(key, "", winreg.REG_SZ, "CHAINSTRUCT.Script")

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"SOFTWARE\Classes\CHAINSTRUCT.Script") as key:
        winreg.SetValue(key, "", winreg.REG_SZ, "CHAINSTRUCT Script")

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"SOFTWARE\Classes\CHAINSTRUCT.Script\shell\open\command") as key:
        winreg.SetValue(key, "", winreg.REG_SZ, command)

    print("Installed CHAINSTRUCT file association for the current Windows user.")
    print("Open a .CHAINSTRUCT file to run it.")


if __name__ == "__main__":
    install()
