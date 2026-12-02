"""Native chooser; each request owns a short-lived Tk process."""

import sys
from tkinter import Tk, filedialog

if __name__ == "__main__":
    window = Tk()
    window.withdraw()
    window.attributes("-topmost", True)
    try:
        choose = filedialog.askdirectory if sys.argv[1] == "directory" else filedialog.askopenfilename
        print(choose(parent=window, title="选择科研项目或材料"))
    finally:
        window.destroy()
