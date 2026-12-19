"""Browse local Asgard assets and export a selected preview."""
import os
import queue
import subprocess
from runtime_process import gui_command
import sys
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, ttk

from PIL import Image, ImageDraw, ImageTk
from asset_browser import (discover, monster_entries, item_entries, effect_banks, visual_ids,
    available_actions, preview_item, preview_motion, effect_graph_preview, save_selection,
    reference_tint, read_table, effect_ids, database_sources, search_key, preferred_action,
    group_monsters, group_items, npc_entries, npc_graphic_ids, variant_labels, effect_definition, export_mob_actions)


class Browser:
    def __init__(self, root, parent=None, asgard=None, bifrost=None):
        self.root = root
        self.embedded = parent is not None
        if not self.embedded:
            root.title("アスガルド素材ブラウザー")
            root.geometry("1080x720")
            root.minsize(800, 540)
        self.pool = ThreadPoolExecutor(max_workers=2)
        self.events = queue.Queue()
        self.generation = 0
        self.scan_generation = 0
        self.data = {"アイテム": [], "MOB": [], "NPC": [], "Visual ID": [], "Effect ID": []}
        self.files = {}
        self.on_loaded = None
        self.overrides = {"bifrost": Path(bifrost)} if bifrost else {}
        self.visible = []
        self.current = None
        self.current_group = None
        self.variant = tk.StringVar()
        self.frames, self.durations = [], []
        self.frame_index = 0
        self.timer = None
        self.photo = None
        self.background_key = None
        self.tint_override = None
        self.folder = tk.StringVar(value=str(asgard or ""))
        self.category = tk.StringVar(value="アイテム")
        self.query = tk.StringVar()
        self.view = tk.StringVar(value="equip")
        self.mask = tk.BooleanVar(value=True)
        self.visual = tk.StringVar()
        self.action = tk.StringVar()
        self.scale = tk.StringVar(value="1")
        self.background = tk.StringVar(value="市松")
        self.icon_border = tk.BooleanVar(value=False)
        self.format = tk.StringVar(value="PNG")
        self.status = tk.StringVar(value="Asgardフォルダを選択してください。")
        outer = ttk.Frame(parent if self.embedded else root, padding=12)
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(1, weight=1)
        outer.rowconfigure(1, weight=1)
        if not self.embedded:
            top = ttk.Frame(outer)
            top.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))
            top.columnconfigure(1, weight=1)
            ttk.Label(top, text="Asgardフォルダ").grid(row=0, column=0)
            ttk.Entry(top, textvariable=self.folder).grid(row=0, column=1, sticky="ew", padx=6)
            ttk.Button(top, text="選択", command=self.choose_root).grid(row=0, column=2)
            ttk.Button(top, text="読み込む", command=self.scan).grid(row=0, column=3, padx=4)
            ttk.Button(top, text="DB・索引設定", command=self.settings).grid(row=0, column=4)
            ttk.Button(top, text="一括書き出し", command=self.bulk).grid(row=0, column=5, padx=4)

        panes = ttk.Panedwindow(outer, orient="horizontal")
        panes.grid(row=1, column=0, columnspan=2, sticky="nsew")
        left, right = ttk.Frame(panes, padding=6), ttk.Frame(panes, padding=10)
        panes.add(left, weight=2)
        panes.add(right, weight=3)
        left.columnconfigure(0, weight=1)
        left.rowconfigure(3, weight=1)
        cats = ttk.Combobox(left, textvariable=self.category, values=tuple(self.data), state="readonly")
        cats.grid(row=0, column=0, sticky="ew", pady=3)
        cats.bind("<<ComboboxSelected>>", self.refresh)
        ttk.Label(left, text="名前・IDで検索").grid(row=1, column=0, sticky="w")
        ttk.Entry(left, textvariable=self.query).grid(row=2, column=0, sticky="ew", pady=3)
        list_frame = ttk.Frame(left)
        list_frame.grid(row=3, column=0, sticky="nsew")
        list_frame.columnconfigure(0, weight=1)
        list_frame.rowconfigure(0, weight=1)
        self.listbox = tk.Listbox(list_frame, exportselection=False, width=38)
        self.listbox.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(list_frame, command=self.listbox.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.listbox.configure(yscrollcommand=scroll.set)
        self.listbox.bind("<<ListboxSelect>>", self.select)
        self.query.trace_add("write", self.refresh)

        right.columnconfigure(1, weight=1)
        right.rowconfigure(6, weight=1)
        self.title = ttk.Label(right, text="素材を選択", wraplength=480)
        self.title.grid(row=0, column=0, columnspan=3, sticky="w", pady=4)
        ttk.Label(right, text="名前・別名").grid(row=1, column=0, sticky="w")
        self.variant_box = ttk.Combobox(right, textvariable=self.variant, state="disabled")
        self.variant_box.grid(row=1, column=1, columnspan=2, sticky="ew", pady=3)
        self.variant_box.bind("<<ComboboxSelected>>", self.change_variant)
        ttk.Label(right, text="Visual ID").grid(row=2, column=0, sticky="w")
        self.visual_box = ttk.Combobox(right, textvariable=self.visual, state="disabled")
        self.visual_box.grid(row=2, column=1, columnspan=2, sticky="ew", pady=3)
        self.visual_box.bind("<<ComboboxSelected>>", self.change_visual)
        ttk.Label(right, text="action").grid(row=3, column=0, sticky="w")
        self.action_box = ttk.Combobox(right, textvariable=self.action, state="disabled")
        self.action_box.grid(row=3, column=1, columnspan=2, sticky="ew", pady=3)
        self.action_box.bind("<<ComboboxSelected>>", self.render)
        opts = ttk.Frame(right)
        opts.grid(row=4, column=0, columnspan=3, sticky="ew", pady=4)
        self.viewbox = ttk.Combobox(opts, textvariable=self.view, values=("equip", "inventory"), width=10, state="readonly")
        self.viewbox.pack(side="left")
        self.viewbox.bind("<<ComboboxSelected>>", self.render)
        self.maskbox = ttk.Checkbutton(opts, text="染色マスク", variable=self.mask, command=self.render)
        self.maskbox.pack(side="left", padx=5)
        self.color_button = ttk.Button(opts, text="色を選ぶ", command=self.color)
        self.color_button.pack(side="left")
        self.db_color_button = ttk.Button(opts, text="DB色を参考適用", command=self.db_color)
        self.db_color_button.pack(side="left")
        ttk.Button(opts, text="色を戻す", command=self.reset_color).pack(side="left")
        bgbar = ttk.Frame(right)
        bgbar.grid(row=5, column=0, columnspan=3, sticky="ew")
        ttk.Label(bgbar, text="プレビュー背景").pack(side="left")
        bgbox = ttk.Combobox(bgbar, textvariable=self.background, values=("白", "黒", "市松"), width=6, state="readonly")
        bgbox.pack(side="left", padx=5)
        bgbox.bind("<<ComboboxSelected>>", lambda _: self.draw())
        ttk.Checkbutton(bgbar, text="画像枠", variable=self.icon_border, command=self.draw).pack(side="left")
        self.canvas = tk.Canvas(right, bg="#bbbbbb", highlightthickness=0)
        self.canvas.grid(row=6, column=0, columnspan=3, sticky="nsew", pady=6)
        self.canvas.bind("<Configure>", lambda _: self.draw())
        bottom = ttk.Frame(right)
        bottom.grid(row=7, column=0, columnspan=3, sticky="ew")
        ttk.Label(bottom, text="保存倍率").pack(side="left")
        ttk.Combobox(bottom, textvariable=self.scale, values=("1", "2", "4", "8"), width=4, state="readonly").pack(side="left", padx=4)
        ttk.Label(bottom, text="形式").pack(side="left", padx=(8, 0))
        ttk.Combobox(bottom, textvariable=self.format, values=("PNG", "MP4", "GIF"), width=6, state="readonly").pack(side="left", padx=4)
        self.save = ttk.Button(bottom, text="保存", command=self.export, state="disabled")
        self.save.pack(side="right")
        self.all_save = ttk.Button(bottom, text="アクションを全て保存", command=self.export_all, state="disabled")
        self.all_save.pack(side="right", padx=6)
        ttk.Label(right, text="PNGは先頭コマ / MP4は黒背景 / GIFは二値透過").grid(
            row=8, column=0, columnspan=3, sticky="w")
        ttk.Label(outer, textvariable=self.status, wraplength=980).grid(row=2, column=0, columnspan=2, sticky="w", pady=5)
        root.after(80, self.poll)
        if self.embedded:
            root.after(100, self.scan)
        else:
            root.protocol("WM_DELETE_WINDOW", self.close)

    def submit(self, fn, callback, token):
        future = self.pool.submit(fn)
        def done(f):
            try:
                self.events.put((token, callback, f.result(), None))
            except Exception as exc:
                self.events.put((token, callback, None, str(exc)))
        future.add_done_callback(done)

    def poll(self):
        try:
            while True:
                token, cb, value, error = self.events.get_nowait()
                if token is not None:
                    if token[0] != self.scan_generation or (token[1] is not None and token[1] != self.generation):
                        continue
                if error:
                    self.status.set("読み込み失敗 " + error)
                    messagebox.showerror("処理できませんでした", error)
                else:
                    cb(value)
        except queue.Empty:
            pass
        self.root.after(80, self.poll)

    def token(self):
        return self.scan_generation, self.generation

    def choose_root(self):
        p = filedialog.askdirectory()
        if p:
            self.folder.set(p)
            self.scan()

    def settings(self):
        win = tk.Toplevel(self.root)
        win.title("追加のDB・索引")
        variables = {}
        for i, (key, label) in enumerate((("bifrost", "Bifrost ZIP / フォルダ"), ("itemdb", "ItemDB.txt"),
                                          ("mobdb", "MobDB.txt"), ("graphs", "Effect構成JSON"))):
            var = tk.StringVar(value=str(self.overrides.get(key, "")))
            variables[key] = var
            ttk.Label(win, text=label).grid(row=i, column=0, padx=5, pady=5)
            ttk.Entry(win, textvariable=var, width=55).grid(row=i, column=1, sticky="ew")
            def browse(v=var):
                path = filedialog.askopenfilename(parent=win)
                if path:
                    v.set(path)
            ttk.Button(win, text="ファイル", command=browse).grid(row=i, column=2, padx=5)
            if key == "bifrost":
                def browse_folder(v=var):
                    path = filedialog.askdirectory(parent=win)
                    if path:
                        v.set(path)
                ttk.Button(win, text="フォルダ", command=browse_folder).grid(row=i, column=3, padx=5)
        ttk.Label(win, text="Bifrostを指定すると日本語名を検索できます。空欄は自動検索します。").grid(row=4, column=0, columnspan=4)
        def apply():
            self.overrides = {k: Path(v.get()) for k, v in variables.items() if v.get().strip()}
            win.destroy()
            self.scan()
        ttk.Button(win, text="適用", command=apply).grid(row=5, column=2, pady=5)

    def scan(self):
        if not self.folder.get().strip():
            return
        self.scan_generation += 1
        self.generation += 1
        self.clear_preview()
        self.current = None
        self.status.set("フォルダと索引を調べています…")
        folder, overrides = self.folder.get(), dict(self.overrides)
        def job():
            files = discover(folder, include_bifrost="bifrost" not in overrides)
            if "bifrost" in overrides:
                dbs = database_sources(overrides["bifrost"])
                for k in dbs:
                    files[k] = dbs[k]
            for k, p in overrides.items():
                if k == "bifrost":
                    continue
                if not p.is_file():
                    raise ValueError(f"索引が見つかりません {p}")
                files[k] = [p]
            pick = lambda key: next(iter(files[key]), None)
            items = group_items(item_entries(pick("icons"), pick("itemdb"))) if pick("icons") else []
            warnings = []
            mobs = group_monsters(monster_entries(files["monsters"], pick("mobdb"), warnings, npc_graphic_ids(pick("npcdb"))))
            npcs = group_monsters(npc_entries(files["monsters"], pick("npcdb")))
            effects = effect_banks(files["effects"])
            graphs = {}
            if pick("graphs"):
                import json
                graphs = json.loads(pick("graphs").read_text(encoding="utf-8-sig"))
            ids = sorted(set(effect_ids(files["effects"])) |
                         {int(k) for k in graphs if str(k).isdigit()})
            return files, {"アイテム": items, "MOB": mobs, "NPC": npcs, "Visual ID": effects,
                           "Effect ID": ids}, warnings
        def ready(value):
            self.files, self.data, warnings = value
            if self.on_loaded:
                self.on_loaded(self.files)
            self.refresh()
            self.status.set(" / ".join(f"{k} {len(v):,}件" for k, v in self.data.items()) +
                            "。名前がないMOBは未命名と表示します。" +
                            (f" 読めないMOB DAT {len(warnings)}件" if warnings else ""))
            if warnings:
                messagebox.showwarning("一部のDATを読み込めませんでした", "\n".join(warnings[:10]))
        self.submit(job, ready, (self.scan_generation, None))

    def refresh(self, *_):
        self.generation += 1
        self.current = None
        self.current_group = None
        self.all_save.configure(state="disabled")
        self.clear_preview()
        q = search_key(self.query.get()).strip()
        values = self.data[self.category.get()]
        if self.category.get() == "Visual ID" and q.isdecimal():
            self.visible = [v for v in values if v.index == int(q) // 1000]
        else:
            self.visible = [v for v in values if q in search_key(str(v) if isinstance(v, int) else v.label)
                            or (hasattr(v, "variants") and any(q in search_key(e.label + " " + e.key) for e in v.variants))]
        self.listbox.delete(0, "end")
        for v in self.visible:
            self.listbox.insert("end", f"Effect ID {v}" if isinstance(v, int) else v.label)
        self.title.configure(text=f"{len(self.visible):,}件")

    def clear_preview(self):
        self.frames, self.durations = [], []
        self.save.configure(state="disabled")
        self.canvas.delete("all")
        self.background_key = None
        self.draw()
        if self.timer:
            self.root.after_cancel(self.timer)
            self.timer = None

    def select(self, *_):
        selection = self.listbox.curselection()
        if not selection or selection[0] >= len(self.visible):
            return
        value = self.visible[selection[0]]
        self.current_group = value if hasattr(value, "variants") else None
        if self.current_group:
            labels = variant_labels(self.current_group)
            self.variant_box.configure(values=labels, state="readonly")
            q = search_key(self.query.get()).strip()
            index = next((i for i, e in enumerate(self.current_group.variants)
                          if q and q in search_key(e.label + " " + e.key)), 0)
            self.variant_box.current(index)
            self.current = self.current_group.variants[index]
        else:
            self.variant.set("")
            self.variant_box.configure(values=(), state="disabled")
            self.current = value
        self.activate()

    def change_variant(self, *_):
        if self.current_group and self.variant_box.current() >= 0:
            self.current = self.current_group.variants[self.variant_box.current()]
            self.activate()

    def activate(self):
        self.all_save.configure(state="disabled")
        self.generation += 1
        self.tint_override = None
        self.clear_preview()
        cat, entry = self.category.get(), self.current
        item_mode = cat == "アイテム"
        self.viewbox.configure(state="readonly" if item_mode else "disabled")
        self.maskbox.configure(state="normal" if item_mode else "disabled")
        self.db_color_button.configure(state="normal" if cat == "MOB" else "disabled")
        self.color_button.configure(text="色を選ぶ" if item_mode else "全体の参考色")
        self.title.configure(text=f"Effect ID {entry}" if isinstance(entry, int) else entry.label)
        self.visual.set("")
        self.action.set("")
        self.visual_box.configure(values=(), state="disabled")
        self.action_box.configure(values=(), state="disabled")
        self.status.set("プレビューを準備しています…")
        if cat == "Visual ID":
            def ready(ids):
                self.visual_box.configure(values=[str(v) for v in ids], state="readonly")
                if ids:
                    requested = int(self.query.get()) if self.query.get().isdecimal() else None
                    self.visual.set(str(requested if requested in ids else ids[0]))
                    self.change_visual()
                else:
                    self.status.set("表示可能なVisual IDがありません。")
            self.submit(lambda: visual_ids(entry), ready, self.token())
        elif cat in ("MOB", "NPC"):
            self.set_actions(entry)
        else:
            self.render()

    def set_actions(self, entry, visual=None):
        def ready(actions):
            self.action_box.configure(values=[str(a) for a in actions], state="readonly" if actions else "disabled")
            self.all_save.configure(state="normal" if actions and self.category.get() == "MOB" else "disabled")
            if actions:
                preferred = preferred_action(actions, self.category.get())
                self.action.set(str(preferred))
                self.render()
            else:
                self.status.set("actionがありません。")
        self.submit(lambda: available_actions(entry, visual), ready, self.token())

    def change_visual(self, *_):
        self.generation += 1
        self.clear_preview()
        self.set_actions(self.current, int(self.visual.get()))

    def render(self, *_):
        if self.current is None:
            return
        self.generation += 1
        self.clear_preview()
        cat, entry = self.category.get(), self.current
        view, mask, tint = self.view.get(), self.mask.get(), self.tint_override
        visual, action = self.visual.get(), self.action.get()
        files = self.files
        self.status.set("プレビューを生成しています…")
        def job():
            if cat == "アイテム":
                images, times = preview_item(entry, view, mask, tint)
            elif cat == "Effect ID":
                sources = files.get("effects", [])
                if not sources:
                    return None, "EffectDATが見つかりません。"
                import json
                graph = None
                if files.get("graphs"):
                    graph = json.loads(files["graphs"][0].read_text(encoding="utf-8-sig")).get(str(entry))
                if graph is None:
                    graph, reason = effect_definition(sources, entry)
                    if graph is None:
                        return None, reason
                try:
                    images, times = effect_graph_preview(sources, {str(entry): graph}, entry)
                except ValueError as exc:
                    return None, "合成表示できません。 " + str(exc)
            else:
                images, times = preview_motion(entry, int(action), int(visual) if cat == "Visual ID" else None)
            if tint and cat != "アイテム":
                images = reference_tint(images, tint)
            return images, times
        def ready(value):
            if value[0] is None:
                self.status.set(value[1])
                return
            self.frames, self.durations = value
            self.frame_index = 0
            self.format.set("GIF" if len({im.tobytes() for im in self.frames}) > 1 else "PNG")
            self.save.configure(state="normal")
            note = " / 全体への参考色" if tint and cat != "アイテム" else ""
            self.status.set(f"{self.frames[0].width}×{self.frames[0].height} / {len(self.frames)}コマ / {sum(self.durations)/1000:.2f}秒" + note)
            self.play()
        self.submit(job, ready, self.token())

    def play(self):
        if not self.frames:
            return
        self.draw()
        if len(self.frames) > 1:
            delay = max(20, self.durations[self.frame_index])
            def advance():
                self.frame_index = (self.frame_index + 1) % len(self.frames)
                self.play()
            self.timer = self.root.after(delay, advance)

    def draw(self):
        w, h = max(1, self.canvas.winfo_width()), max(1, self.canvas.winfo_height())
        mode = self.background.get()
        key = (w, h, mode)
        if key != self.background_key:
            self.canvas.delete("background")
            color = {"白": "#ffffff", "黒": "#000000", "市松": "#dddddd"}[mode]
            self.canvas.configure(bg=color)
            if mode == "市松":
                for y in range(0, h, 12):
                    for x in range(0, w, 12):
                        if (x // 12 + y // 12) % 2:
                            self.canvas.create_rectangle(x, y, x+12, y+12, fill="#bbbbbb",
                                                         outline="", tags="background")
                self.canvas.tag_lower("background")
            self.background_key = key
        self.canvas.delete("sprite")
        if not self.frames:
            return
        im = self.frames[self.frame_index % len(self.frames)]
        ratio = min(w / im.width, h / im.height, 4)
        size = (max(1, int(im.width * ratio)), max(1, int(im.height * ratio)))
        self.photo = ImageTk.PhotoImage(im.resize(size, Image.Resampling.NEAREST).convert("RGBA"))
        self.canvas.create_image(w//2, h//2, image=self.photo, tags="sprite")
        if self.icon_border.get():
            x, y = w//2-size[0]/2, h//2-size[1]/2
            self.canvas.create_rectangle(x, y, x+size[0], y+size[1], outline="#e65d31", tags="sprite")

    def color(self):
        initial = self.tint_override or (self.current.tint if self.category.get() == "アイテム" and self.current else (255,255,255))
        rgb, _ = colorchooser.askcolor(color="#%02x%02x%02x" % initial, parent=self.root)
        if rgb:
            self.tint_override = tuple(round(v) for v in rgb)
            if self.category.get() == "アイテム":
                self.mask.set(True)
            self.render()

    def db_color(self):
        if self.category.get() in ("MOB", "NPC") and self.current:
            self.tint_override = None if self.current.tint == (255, 0, 255) else self.current.tint
            self.render()

    def reset_color(self):
        self.tint_override = None
        self.render()

    def export(self):
        if not self.frames:
            return
        from export_equipment_pngs import safe_component, truncate_units
        key = str(self.current) if isinstance(self.current, int) else self.current.key
        fmt = self.format.get().lower()
        filename = filedialog.asksaveasfilename(initialfile=truncate_units(safe_component(key), 60) + "." + fmt,
            defaultextension="." + fmt, filetypes=[(fmt.upper(), "*." + fmt)])
        if not filename:
            return
        frames, times, scale = self.frames[:], self.durations[:], int(self.scale.get())
        self.status.set("書き出しています…")
        self.submit(lambda: save_selection(frames, times, Path(filename), scale, fmt=fmt),
                    lambda _: self.status.set("保存しました " + filename), None)

    def export_all(self):
        if self.category.get() != "MOB" or self.current is None:
            return
        folder = filedialog.askdirectory(title="全アクションの保存先を選択", parent=self.root)
        if not folder:
            return
        entry, fmt, scale, tint = self.current, self.format.get().lower(), int(self.scale.get()), self.tint_override
        self.all_save.configure(state="disabled")
        self.status.set("選択したMOBの全アクションを書き出しています…")
        def ready(result):
            output, records = result
            failed = sum(r["status"] != "ok" for r in records)
            self.status.set(f"保存先 {output} / 成功 {len(records)-failed}件 / 失敗 {failed}件")
            if self.category.get() in ("MOB", "NPC") and self.current == entry:
                self.all_save.configure(state="normal")
        self.submit(lambda: export_mob_actions(entry, folder, fmt, scale, tint), ready, None)

    def bulk(self):
        script = Path(__file__).with_name("launcher.py")
        if not script.exists():
            script = Path(__file__).resolve().parent.parent / "launcher.py"
        subprocess.Popen(gui_command("main", script))

    def configure_folders(self, asgard, bifrost):
        self.folder.set(str(asgard))
        self.overrides = {"bifrost": Path(bifrost)} if bifrost else {}
        self.scan()

    def shutdown(self):
        self.pool.shutdown(wait=False, cancel_futures=True)

    def close(self):
        self.shutdown()
        self.root.destroy()


if __name__ == "__main__":
    from application import main
    main()
