import subprocess
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext


BASE_DIR = Path(__file__).resolve().parent
RUNNER = BASE_DIR / "CHAINSTRUCT.cmd"


class ChainStructApp:
    def __init__(self, root):
        self.root = root
        self.root.title("CHAINSTRUCT")
        self.root.geometry("760x520")
        self.script = tk.StringVar()
        self.process = None

        top = tk.Frame(root)
        top.pack(fill="x", padx=10, pady=10)
        tk.Entry(top, textvariable=self.script).pack(side="left", fill="x", expand=True)
        tk.Button(top, text="Choose .CHAINSTRUCT", command=self.choose_script).pack(
            side="left", padx=(8, 0)
        )

        buttons = tk.Frame(root)
        buttons.pack(fill="x", padx=10)
        tk.Button(buttons, text="Run", command=self.run_script).pack(side="left")
        tk.Button(buttons, text="Run + Debug", command=self.run_debug).pack(
            side="left", padx=(8, 0)
        )
        tk.Button(buttons, text="Stop", command=self.stop_script).pack(
            side="left", padx=(8, 0)
        )
        tk.Button(buttons, text="Open Log", command=self.open_log).pack(
            side="left", padx=(8, 0)
        )

        self.output = scrolledtext.ScrolledText(root, wrap="word")
        self.output.pack(fill="both", expand=True, padx=10, pady=10)

    def choose_script(self):
        filename = filedialog.askopenfilename(
            filetypes=[("CHAINSTRUCT scripts", "*.CHAINSTRUCT"), ("All files", "*.*")]
        )
        if filename:
            self.script.set(filename)

    def run_script(self):
        self._run("--no-update")

    def run_debug(self):
        self._run("--debug", "--no-update")

    def _run(self, *options):
        filename = self.script.get().strip()
        if not filename:
            messagebox.showinfo("CHAINSTRUCT", "Choose a .CHAINSTRUCT script first.")
            return
        path = Path(filename).resolve()
        if not path.is_file():
            messagebox.showerror("CHAINSTRUCT", "Script not found:\n" + str(path))
            return
        self.stop_script()
        self.output.delete("1.0", "end")
        self.output.insert("end", "Running " + str(path) + "\n")
        command = ["cmd.exe", "/d", "/c", str(RUNNER), str(path), *options]
        self.process = subprocess.Popen(
            command,
            cwd=str(path.parent),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        self.root.after(100, self.read_output)

    def read_output(self):
        if self.process is None:
            return
        if self.process.poll() is not None:
            remainder = self.process.stdout.read() if self.process.stdout else ""
            if remainder:
                self.output.insert("end", remainder)
                self.output.see("end")
            self.process = None
            return
        line = self.process.stdout.readline() if self.process.stdout else ""
        if line:
            self.output.insert("end", line)
            self.output.see("end")
        self.root.after(100, self.read_output)

    def stop_script(self):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
        self.process = None

    def open_log(self):
        filename = self.script.get().strip()
        if not filename:
            messagebox.showinfo("CHAINSTRUCT", "Choose a .CHAINSTRUCT script first.")
            return
        log = Path(filename).resolve().with_name(Path(filename).name + ".log")
        if not log.exists():
            messagebox.showinfo("CHAINSTRUCT", "No log file exists yet.")
            return
        if sys.platform == "win32":
            subprocess.Popen(["cmd.exe", "/d", "/c", "start", "", str(log)])


if __name__ == "__main__":
    root = tk.Tk()
    ChainStructApp(root)
    root.mainloop()
