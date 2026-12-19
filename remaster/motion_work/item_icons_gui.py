"""Windows-friendly local launcher for named item icons."""
import os
import queue
import subprocess
import sys
import threading
from runtime_process import worker_command, quiet_process_options
from datetime import datetime
from pathlib import Path
from uuid import uuid4


def main():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    root = tk.Tk()
    root.title("アスガルド アイテム画像書き出し")
    root.geometry("720x390")
    panel = ttk.Frame(root, padding=14)
    panel.pack(fill="both", expand=True)
    panel.columnconfigure(1, weight=1)
    panel.rowconfigure(6, weight=1)
    icon, db = tk.StringVar(), tk.StringVar()
    base = tk.StringVar(value=str(Path.home() / "AsgardExports"))
    view, scale = tk.StringVar(value="equip"), tk.StringVar(value="4")
    from pixel_upscale import preferred_method
    upscale = tk.StringVar(value=preferred_method())
    events = queue.Queue()
    state = {"running": False, "output": None}

    def select(var, folder=False):
        path = filedialog.askdirectory() if folder else filedialog.askopenfilename()
        if path:
            var.set(path)

    for row, (label, var, folder) in enumerate((("Icon.dat", icon, False), ("ItemDB.txt", db, False),
                                                ("出力先の親フォルダ", base, True))):
        ttk.Label(panel, text=label).grid(row=row, column=0, sticky="w", pady=5)
        ttk.Entry(panel, textvariable=var).grid(row=row, column=1, sticky="ew", padx=6)
        ttk.Button(panel, text="選択", command=lambda v=var, f=folder: select(v, f)).grid(row=row, column=2)
    ttk.Label(panel, text="画像の種類").grid(row=3, column=0, sticky="w")
    ttk.Combobox(panel, textvariable=view, values=("equip", "inventory", "both"), state="readonly").grid(row=3, column=1, sticky="ew")
    ttk.Label(panel, text="equip は装備欄、inventory は所持欄").grid(row=4, column=0, columnspan=3, sticky="w")
    ttk.Label(panel, text="拡大倍率").grid(row=5, column=0, sticky="w")
    ttk.Combobox(panel, textvariable=scale, values=("1", "2", "4", "8"), state="readonly").grid(row=5, column=1, sticky="ew")
    log = tk.Text(panel, height=8, wrap="word")
    log.grid(row=6, column=0, columnspan=3, sticky="nsew", pady=8)
    controls = ttk.Frame(panel)
    controls.grid(row=7, column=0, columnspan=3, sticky="w")
    ttk.Label(controls, text="拡大方式").pack(side="left")
    ttk.Combobox(controls, textvariable=upscale, values=("hqx", "nearest"),
                 state="readonly", width=9).pack(side="left", padx=4)

    def worker(cmd):
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               env={**os.environ, "PYTHONUTF8": "1"}, **quiet_process_options())
            events.put((p.returncode, p.stdout + p.stderr))
        except OSError as e:
            events.put((1, str(e)))

    def start():
        if state["running"]:
            return
        try:
            a, b = Path(icon.get()).resolve(), Path(db.get()).resolve()
            if not a.is_file() or not b.is_file() or not base.get().strip():
                raise ValueError("Icon.dat、ItemDB.txt、出力先を指定してください。")
            out = Path(base.get()).resolve() / ("icons_" + datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid4().hex[:6])
            cmd = worker_command("export_item_icons", Path(__file__).with_name("export_item_icons.py"), str(a), str(b), str(out),
                                 "--view", view.get(), "--scale", scale.get(), "--upscale", upscale.get())
        except (ValueError, OSError) as e:
            messagebox.showerror("設定を確認", str(e))
            return
        state.update(running=True, output=out)
        run.configure(state="disabled")
        open_btn.configure(state="disabled")
        log.delete("1.0", "end")
        log.insert("end", "書き出し中… " + str(out) + "\n")
        threading.Thread(target=worker, args=(cmd,), daemon=True).start()

    def open_folder():
        if state["output"] and state["output"].exists():
            os.startfile(str(state["output"]))

    run = ttk.Button(controls, text="書き出す", command=start)
    run.pack(side="left", padx=4)
    open_btn = ttk.Button(controls, text="出力フォルダを開く", command=open_folder, state="disabled")
    open_btn.pack(side="left", padx=4)

    def poll():
        try:
            code, message = events.get_nowait()
            state["running"] = False
            run.configure(state="normal")
            if state["output"].exists():
                open_btn.configure(state="normal")
            log.insert("end", ("完了\n" if code == 0 else "エラーあり。index.csv を確認してください。\n") + message)
        except queue.Empty:
            pass
        root.after(100, poll)

    def close():
        if state["running"]:
            messagebox.showinfo("処理中", "書き出しが終わるまでお待ちください。")
        else:
            root.destroy()

    root.protocol("WM_DELETE_WINDOW", close)
    root.after(100, poll)
    root.mainloop()


if __name__ == "__main__":
    main()
