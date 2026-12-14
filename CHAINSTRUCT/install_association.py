import ctypes
import sys
import winreg
from pathlib import Path


def install():
    folder = Path(__file__).resolve().parent
    interpreter = Path(sys.executable).resolve()
    launcher = (folder / "chainstruct_language.py").resolve()
    icon = (folder / "chainstruct.ico").resolve()
    if not launcher.is_file():
        raise FileNotFoundError("CHAINSTRUCT runner not found: " + str(launcher))
    if not icon.is_file():
        raise FileNotFoundError("CHAINSTRUCT icon not found: " + str(icon))

    command = '"{0}" "{1}" "%1"'.format(interpreter, launcher)
    prog_id = "CHAINSTRUCT.Script"

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"SOFTWARE\Classes\.CHAINSTRUCT") as key:
        winreg.SetValue(key, "", winreg.REG_SZ, prog_id)

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"SOFTWARE\Classes\CHAINSTRUCT.Script") as key:
        winreg.SetValue(key, "", winreg.REG_SZ, "Chain Documenting File")

    icon_command = '"{0}",0'.format(icon)
    with winreg.CreateKey(
        winreg.HKEY_CURRENT_USER,
        r"SOFTWARE\Classes\CHAINSTRUCT.Script\DefaultIcon",
    ) as key:
        winreg.SetValue(key, "", winreg.REG_SZ, icon_command)

    with winreg.CreateKey(
        winreg.HKEY_CURRENT_USER,
        r"SOFTWARE\Classes\CHAINSTRUCT.Script\shell\open\command",
    ) as key:
        winreg.SetValue(key, "", winreg.REG_SZ, command)

    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
    print("Installed the Chain Documenting File association for this Windows user.")
    print("Double-click a .CHAINSTRUCT file to run it.")


if __name__ == "__main__":
    install()
