"""Single-window desktop application with persistent data folder setup."""
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from app_settings import load_settings, save_settings, validate_folders
from asset_browser_gui import Browser
from skill_browser_gui import SkillPanel


class FolderPicker(ttk.Frame):
    def __init__(self, parent, values, accept, cancel=None):
        super().__init__(parent, padding=20)
        self.accept = accept
        self.asgard = tk.StringVar(value=values.get("asgard", ""))
        self.bifrost = tk.StringVar(value=values.get("bifrost", ""))
        self.columnconfigure(1, weight=1)
        ttk.Label(self, text="データ読み込みフォルダ選択", font=("", 15, "bold")).grid(
            row=0, column=0, columnspan=4, sticky="w", pady=(0, 8))
        ttk.Label(self, text="AsgardのDATとBifrostの定義を読み込みます。次回もこの設定を使えます。").grid(
            row=1, column=0, columnspan=4, sticky="w", pady=(0, 14))
        for row, label, var in ((2, "Asgardフォルダ", self.asgard), (3, "Bifrostフォルダ", self.bifrost)):
            ttk.Label(self, text=label).grid(row=row, column=0, sticky="w", pady=6)
            ttk.Entry(self, textvariable=var, width=48).grid(row=row, column=1, sticky="ew", padx=6)
            ttk.Button(self, text="選択", command=lambda v=var: self.choose_folder(v)).grid(row=row, column=2)
        ttk.Button(self, text="ZIP", command=self.choose_zip).grid(row=3, column=3, padx=(5, 0))
        buttons = ttk.Frame(self)
        buttons.grid(row=4, column=0, columnspan=4, sticky="e", pady=(16, 0))
        if cancel:
            ttk.Button(buttons, text="キャンセル", command=cancel).pack(side="left", padx=5)
        ttk.Button(buttons, text="読み込みを開始", command=self.submit).pack(side="left")

    def choose_folder(self, var):
        current = Path(var.get()).expanduser() if var.get().strip() else None
        initial = current if current and current.is_dir() else current.parent if current else None
        chosen = filedialog.askdirectory(parent=self.winfo_toplevel(), initialdir=str(initial) if initial else None)
        if chosen:
            var.set(chosen)

    def choose_zip(self):
        chosen = filedialog.askopenfilename(parent=self.winfo_toplevel(),
            filetypes=[("Bifrost ZIP", "*.zip"), ("すべて", "*.*")])
        if chosen:
            self.bifrost.set(chosen)

    def submit(self):
        try:
            config = validate_folders(self.asgard.get().strip().strip('"'),
                                      self.bifrost.get().strip().strip('"'))
        except (ValueError, OSError) as exc:
            messagebox.showerror("フォルダを確認", str(exc), parent=self.winfo_toplevel())
            return
        self.accept(config)


def persist(config, parent):
    try:
        save_settings(config)
    except OSError as exc:
        messagebox.showwarning("設定を保存できませんでした", str(exc), parent=parent)


def bulk_builder():
    # The Windows package places launcher.py beside the motion_work directory.
    here = Path(__file__).resolve().parent
    if not (here / "launcher.py").exists():
        sys.path.insert(0, str(here.parent))
    from launcher import main as build_bulk
    return build_bulk


def main(initial_asgard=None):
    root = tk.Tk()
    root.title("アスガルド出力ツール")
    root.geometry("760x260")
    root.minsize(640, 240)
    config = load_settings()
    if initial_asgard:
        p = Path(initial_asgard).expanduser()
        config["asgard"] = str(p if p.is_dir() else p.parent)

    setup = ttk.Frame(root)
    setup.pack(fill="both", expand=True)
    current = {"config": None, "browser": None, "bulk": None}

    def change_folders():
        win = tk.Toplevel(root)
        win.title("データ読み込みフォルダ選択")
        win.transient(root)
        win.geometry("760x250")
        win.grab_set()
        def apply(values):
            current["config"] = values
            persist(values, win)
            current["browser"].configure_folders(values["asgard"], values["bifrost"])
            current["bulk"]["set_default_source"](values["asgard"])
            win.destroy()
        FolderPicker(win, current["config"], apply, win.destroy).pack(fill="both", expand=True)

    def close():
        if current["bulk"] and current["bulk"]["running"]():
            messagebox.showinfo("処理中", "一括書き出しが終わるまでお待ちください。", parent=root)
            return
        if current.get("skills"):
            current["skills"].close()
        if current["browser"]:
            current["browser"].shutdown()
        root.destroy()

    def open_app(values):
        current["config"] = values
        persist(values, root)
        setup.destroy()
        root.geometry("1120x760")
        root.minsize(850, 560)
        header = ttk.Frame(root, padding=(12, 8))
        header.pack(fill="x")
        ttk.Label(header, text="アスガルド出力ツール", font=("", 12, "bold")).pack(side="left")
        tk.Label(header, text="リマスター（HQx）は機能付き版で有効化", state="disabled", disabledforeground="#888888").pack(side="left", padx=12)
        ttk.Button(header, text="データフォルダ変更", command=change_folders).pack(side="right")
        notebook = ttk.Notebook(root)
        notebook.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        preview, skills, bulk = ttk.Frame(notebook), ttk.Frame(notebook), ttk.Frame(notebook)
        notebook.add(preview, text="個別プレビュー")
        notebook.add(skills, text="スキル・スペル")
        notebook.add(bulk, text="一括出力")
        current["browser"] = Browser(root, parent=preview, asgard=values["asgard"], bifrost=values["bifrost"])
        current["skills"] = SkillPanel(skills, current["browser"])
        current["browser"].on_loaded = current["skills"].configure_sources
        current["bulk"] = bulk_builder()(parent=bulk, root=root, default_source=values["asgard"])
        notebook.select(preview)
        root.protocol("WM_DELETE_WINDOW", close)

    FolderPicker(setup, config, open_app).pack(fill="both", expand=True)
    root.mainloop()


if __name__ == "__main__":
    main()
