import tkinter as tk
from pathlib import Path

from chainstruct import ChainStructError


class ScreenError(ChainStructError):
    pass


class Screen:
    def __init__(self, name="Screen", image=None, icon=None, width=640, height=480):
        try:
            self.window = tk.Tk()
        except tk.TclError as error:
            raise ScreenError("Could not open a Screen window: " + str(error)) from error

        try:
            self.window.title(str(name))
            self.window.geometry("{}x{}".format(int(width), int(height)))
            self.container = tk.Frame(self.window)
            self.container.pack(fill="both", expand=True)
        except (TypeError, ValueError, tk.TclError) as error:
            self.window.destroy()
            raise ScreenError("Could not configure Screen window: " + str(error)) from error
        self._images = []
        self._inputs = {}

        if icon is not None:
            self.set_icon(icon)
        if image is not None:
            self.add_image(image)

    def set_icon(self, path):
        try:
            self.window.iconbitmap(str(Path(path).resolve()))
        except (OSError, tk.TclError) as error:
            raise ScreenError("Could not load Screen icon: " + str(error)) from error

    def add_image(self, path):
        try:
            image = tk.PhotoImage(file=str(Path(path).resolve()))
            widget = tk.Label(self.container, image=image)
            widget.pack()
        except (OSError, tk.TclError) as error:
            raise ScreenError("Could not load Screen image: " + str(error)) from error
        self._images.append(image)
        return widget

    def add_text(self, text):
        try:
            widget = tk.Label(self.container, text=str(text))
            widget.pack()
            return widget
        except tk.TclError as error:
            raise ScreenError("Could not add Screen text: " + str(error)) from error

    def add_button(self, text, command=None):
        try:
            widget = tk.Button(self.container, text=str(text), command=command)
            widget.pack()
            return widget
        except tk.TclError as error:
            raise ScreenError("Could not add Screen button: " + str(error)) from error

    def add_input(self, name):
        name = str(name)
        try:
            tk.Label(self.container, text=name).pack()
            widget = tk.Entry(self.container)
            widget.pack()
            self._inputs[name] = widget
            return widget
        except tk.TclError as error:
            raise ScreenError("Could not add Screen input: " + str(error)) from error

    def get_inputs(self):
        return {name: widget.get() for name, widget in self._inputs.items()}

    def run(self):
        try:
            self.window.mainloop()
        except tk.TclError as error:
            raise ScreenError("Could not show Screen window: " + str(error)) from error

    def close(self):
        try:
            self.window.destroy()
        except tk.TclError as error:
            raise ScreenError("Could not close Screen window: " + str(error)) from error
