"""Local Windows launcher for Asgard asset export."""
import os
import queue
import re
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
if (ROOT / "motion_work").is_dir():
    sys.path.insert(0, str(ROOT / "motion_work"))
from runtime_process import worker_command, gui_command, quiet_process_options
SCRIPT = ROOT / "motion_work" / "export_asgard_assets.py"
if not SCRIPT.exists():
    SCRIPT = ROOT / "export_asgard_assets.py"


def parse_ids(value):
    tokens = value.replace(",", " ").split()
    if any(not token.isdecimal() for token in tokens):
        raise ValueError("IDとactionは0以上の整数を空白区切りで入力してください。")
    return tokens


def build_command(source, output, kind="auto", fmt="apng", visual="", action="", sequence_preview=True, include_masks=False, scale=4, icon_set="all", upscale="nearest"):
    if upscale != "nearest":
        raise ValueError("リマスターは機能付き版で利用できます。")
    cmd = worker_command("export_asgard_assets", SCRIPT, str(source), str(output),
           "--kind", kind, "--format", fmt, "--flat", "--scale", str(scale), "--upscale", upscale)
    source_path = Path(source)
    if icon_set != "all" and (source_path.is_dir() or
            re.fullmatch(r"icon(?:\s*\(\d+\))?\.dat", source_path.name, re.I)):
        cmd.extend(["--icon-set", icon_set])
    if sequence_preview:
        cmd.append("--sequence-preview")
    if include_masks:
        cmd.append("--include-masks")
    for flag, value in (("--visual-id", visual), ("--action", action)):
        ids = parse_ids(value)
        if ids:
            cmd.extend([flag, *ids])
    return cmd


def main(parent=None, root=None, default_source=""):
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    embedded = parent is not None
    if not embedded:
        root = tk.Tk()
        root.title("アスガルド DAT 書き出し")
        root.geometry("760x700")
        root.minsize(600, 460)
    elif root is None:
        root = parent.winfo_toplevel()
    frame = ttk.Frame(parent if embedded else root, padding=14)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(1, weight=1)
    frame.rowconfigure(12, weight=1)
    source = tk.StringVar(value=default_source or (sys.argv[1] if not embedded and len(sys.argv) > 1 else ""))
    base = tk.StringVar(value=str(Path.home() / "AsgardExports"))
    kind = tk.StringVar(value="auto")
    fmt = tk.StringVar(value="apng")
    scale = tk.StringVar(value="4")
    upscale = tk.StringVar(value="nearest")
    icon_set = tk.StringVar(value="all")
    preview = tk.BooleanVar(value=True)
    masks = tk.BooleanVar(value=False)
    visual = tk.StringVar()
    action = tk.StringVar()
    events = queue.Queue()
    state = {"running": False, "output": None, "default_source": default_source}

    def choose_file():
        p = filedialog.askopenfilename(initialdir=state["default_source"] or None, filetypes=[("DAT・画像・ZIP", "*.dat *.skn *.ypf *.bmp *.png *.zip"), ("すべて", "*.*")])
        if p:
            source.set(p)

    def choose_dir():
        p = filedialog.askdirectory(initialdir=state["default_source"] or None)
        if p:
            source.set(p)

    def choose_base():
        p = filedialog.askdirectory()
        if p:
            base.set(p)

    ttk.Label(frame, text="入力DAT / フォルダ").grid(row=0, column=0, sticky="w", pady=5)
    ttk.Entry(frame, textvariable=source).grid(row=0, column=1, sticky="ew", padx=6)
    buttons = ttk.Frame(frame)
    buttons.grid(row=0, column=2)
    ttk.Button(buttons, text="ファイル", command=choose_file).pack(side="left")
    ttk.Button(buttons, text="フォルダ", command=choose_dir).pack(side="left")
    ttk.Label(frame, text="出力先の親フォルダ").grid(row=1, column=0, sticky="w", pady=5)
    ttk.Entry(frame, textvariable=base).grid(row=1, column=1, sticky="ew", padx=6)
    ttk.Button(frame, text="選択", command=choose_base).grid(row=1, column=2, sticky="w")
    ttk.Label(frame, text="種類").grid(row=2, column=0, sticky="w", pady=5)
    ttk.Combobox(frame, textvariable=kind, values=("auto", "static", "motion", "effect"), state="readonly").grid(row=2, column=1, sticky="ew", padx=6)
    ttk.Label(frame, text="動画形式").grid(row=3, column=0, sticky="w", pady=5)
    ttk.Combobox(frame, textvariable=fmt, values=("mp4", "gif", "apng", "both", "all"), state="readonly").grid(row=3, column=1, sticky="ew", padx=6)
    ttk.Label(frame, text="Visual ID（任意）").grid(row=4, column=0, sticky="w", pady=5)
    ttk.Entry(frame, textvariable=visual).grid(row=4, column=1, sticky="ew", padx=6)
    ttk.Label(frame, text="action（任意）").grid(row=5, column=0, sticky="w", pady=5)
    ttk.Entry(frame, textvariable=action).grid(row=5, column=1, sticky="ew", padx=6)
    ttk.Checkbutton(frame, text="単一コマのエフェクトactionを番号順につないだ参考動画も作る",
                    variable=preview).grid(row=6, column=0, columnspan=3, sticky="w", pady=5)
    ttk.Checkbutton(frame, text="色なしのαマスクもPNGで出力（研究用）",
                    variable=masks).grid(row=7, column=0, columnspan=3, sticky="w", pady=5)
    ttk.Label(frame, text="拡大倍率").grid(row=8, column=0, sticky="w", pady=5)
    ttk.Combobox(frame, textvariable=scale, values=("1", "2", "4", "8"), state="readonly").grid(row=8, column=1, sticky="ew", padx=6)
    ttk.Label(frame, text="Icon.dat の対象（他DATでは無効）").grid(row=9, column=0, sticky="w", pady=5)
    ttk.Combobox(frame, textvariable=icon_set, values=("all", "item", "pitem", "both"), state="readonly").grid(row=9, column=1, sticky="ew", padx=6)
    tk.Label(frame, text="リマスター（HQx）", state="disabled", disabledforeground="#888888").grid(row=10, column=0, sticky="w", pady=5)
    remaster_box = ttk.Combobox(frame, state="disabled", width=32,
                                values=("HQx（リマスター機能付き版で有効化）",))
    remaster_box.set("HQx（リマスター機能付き版で有効化）")
    remaster_box.grid(row=10, column=1, sticky="ew", padx=6)
    controls = ttk.Frame(frame)
    controls.grid(row=11, column=0, columnspan=3, sticky="ew", pady=6)
    log = tk.Text(frame, height=12, wrap="word")
    log.grid(row=12, column=0, columnspan=3, sticky="nsew")
    status = ttk.Label(frame, text="待機中")
    status.grid(row=13, column=0, columnspan=3, sticky="w", pady=5)

    def append(message):
        log.insert("end", message)
        log.see("end")

    def open_output():
        if state["output"] and state["output"].exists():
            try:
                os.startfile(str(state["output"]))
            except OSError as exc:
                messagebox.showerror("開けません", str(exc))

    def worker(cmd):
        try:
            env = os.environ.copy()
            env["PYTHONUTF8"] = "1"
            with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, encoding="utf-8", errors="replace", env=env, **quiet_process_options()) as proc:
                for line in proc.stdout:
                    events.put(("line", line))
                code = proc.wait()
            events.put(("done", code))
        except OSError as exc:
            events.put(("line", str(exc) + "\n"))
            events.put(("done", 1))

    def start():
        if state["running"]:
            return
        try:
            if not source.get().strip() or not base.get().strip():
                raise ValueError("入力と出力先を指定してください。")
            src = Path(source.get().strip().strip('"')).expanduser().resolve()
            if not src.exists():
                raise ValueError("入力が見つかりません。")
            parent = Path(base.get().strip().strip('"')).expanduser().resolve()
            out = parent / (datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid4().hex[:6])
            cmd = build_command(src, out, kind.get(), fmt.get(), visual.get(), action.get(), preview.get(), masks.get(), scale.get(),
                                icon_set.get(), upscale.get())
            if (src.is_dir() or kind.get() in ("motion", "effect") or
                src.name.lower().startswith(("effect", "monster")) or
                src.name.lower() in ("mb000.dat", "wb000.dat", "mh000.dat", "wh000.dat")) and not messagebox.askokcancel(
                    "書き出しの確認", "全action・Visual IDを指定すると大量の画像が出る場合があります。続けますか？"):
                return
        except (ValueError, OSError) as exc:
            messagebox.showerror("設定を確認", str(exc))
            return
        state.update(running=True, output=out)
        start_button.configure(state="disabled")
        open_button.configure(state="disabled")
        log.delete("1.0", "end")
        append("出力先 " + str(out) + "\n")
        status.configure(text="書き出し中…")
        threading.Thread(target=worker, args=(cmd,), daemon=True).start()

    def open_browser():
        script = ROOT / "motion_work" / "asset_browser_gui.py"
        if not script.exists():
            script = ROOT / "asset_browser_gui.py"
        try:
            subprocess.Popen(gui_command("main", script))
        except OSError as exc:
            messagebox.showerror("開けません", str(exc))

    def open_item_icons():
        script = ROOT / "motion_work" / "item_icons_gui.py"
        if not script.exists():
            script = ROOT / "item_icons_gui.py"
        try:
            subprocess.Popen(gui_command("icons", script))
        except OSError as exc:
            messagebox.showerror("開けません", str(exc))

    start_button = ttk.Button(controls, text="書き出す", command=start)
    start_button.pack(side="left", padx=4)
    if not embedded:
        ttk.Button(controls, text="素材を選ぶ", command=open_browser).pack(side="left", padx=4)
        ttk.Button(controls, text="名前付きアイテム画像", command=open_item_icons).pack(side="left", padx=4)
    open_button = ttk.Button(controls, text="出力フォルダを開く", command=open_output, state="disabled")
    open_button.pack(side="left", padx=4)

    def poll():
        try:
            while True:
                event, value = events.get_nowait()
                if event == "line":
                    append(value)
                else:
                    state["running"] = False
                    start_button.configure(state="normal")
                    if state["output"].exists():
                        open_button.configure(state="normal")
                    status.configure(text="完了" if value == 0 else "エラーあり。ログと run_manifest.json を確認してください。")
        except queue.Empty:
            pass
        root.after(100, poll)

    def close():
        if state["running"]:
            messagebox.showinfo("処理中", "書き出しが終わるまでお待ちください。")
        else:
            root.destroy()

    root.after(100, poll)
    if embedded:
        def update_default_source(value):
            if source.get() == state["default_source"]:
                source.set(value)
            state["default_source"] = value
        return {"running": lambda: state["running"], "set_default_source": update_default_source}
    root.protocol("WM_DELETE_WINDOW", close)
    root.mainloop()


if __name__ == "__main__":
    app_dir = ROOT / "motion_work"
    if app_dir.is_dir():
        sys.path.insert(0, str(app_dir))
    from application import main as application_main
    application_main(initial_asgard=sys.argv[1] if len(sys.argv) > 1 else None)
