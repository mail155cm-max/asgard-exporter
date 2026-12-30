"""Skill and spell reference panel. Phases are previewed independently."""
import os
import shutil
import subprocess
import tempfile
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from PIL import ImageTk
from asset_browser import (effect_definition, effect_graph_preview, preview_motion,
                           save_selection, search_key)
from skill_assets import (PHASES, export_skill_set, human_entry, skill_records, sound_wave, equipment_choices,
                          visual_number, skill_sound_candidates, equipment_index, preview_cast_default)
from human_scene import human_track, motion_action, build_skill_scene
from scene_audio import mix_scene_audio, mux_audio


def pick_equipment(parent, paths, index, title, on_select, allow_none=False):
    """Search local DATs by candidate equipment name, key or filename."""
    win = tk.Toplevel(parent)
    win.title(title)
    win.geometry("720x450")
    win.minsize(420, 280)
    win.transient(parent.winfo_toplevel())
    frame = ttk.Frame(win, padding=10)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(2, weight=1)
    query = tk.StringVar()
    ttk.Label(frame, text="装備名・キー・DAT名で検索").grid(row=0, column=0, sticky="w")
    entry = ttk.Entry(frame, textvariable=query)
    entry.grid(row=1, column=0, sticky="ew", pady=4)
    table = ttk.Treeview(frame, columns=("name", "key", "file"), show="headings", selectmode="browse")
    for col, label, width in (("name", "装備名候補", 180), ("key", "キー", 150), ("file", "DAT", 110)):
        table.heading(col, text=label)
        table.column(col, width=width, minwidth=65)
    table.grid(row=2, column=0, sticky="nsew")
    scroll = ttk.Scrollbar(frame, orient="vertical", command=table.yview)
    scroll.grid(row=2, column=1, sticky="ns")
    table.configure(yscrollcommand=scroll.set)
    detail = tk.StringVar(value="候補名はItemDBとDAT名の対応から推定しています。")
    ttk.Label(frame, textvariable=detail, wraplength=650).grid(row=3, column=0, columnspan=2, sticky="ew", pady=5)
    rows = []
    for path in paths:
        path = str(path)
        name = Path(path).name
        for item, key in index.get(name.lower(), []) or [("名称未対応", "")]:
            rows.append((item, key, name, path))
    rows.sort(key=lambda r: (r[0], r[2], r[1], r[3]))
    if allow_none:
        rows.insert(0, ("なし", "", "", ""))
    visible = {}
    def refresh(*_):
        q = search_key(query.get()).strip()
        table.delete(*table.get_children())
        visible.clear()
        for i, row in enumerate(rows):
            if q and q not in search_key(" ".join(row[:3])):
                continue
            iid = str(i)
            visible[iid] = row
            table.insert("", "end", iid=iid, values=row[:3])
    def selected(*_):
        sel = table.selection()
        if sel and sel[0] in visible:
            detail.set(visible[sel[0]][3] or "Headを合成しません。")
    def accept(*_):
        sel = table.selection()
        if sel and sel[0] in visible:
            on_select(visible[sel[0]][3])
            win.destroy()
    table.bind("<<TreeviewSelect>>", selected)
    table.bind("<Double-1>", accept)
    table.bind("<Return>", accept)
    entry.bind("<Return>", lambda _: table.focus_set())
    actions = ttk.Frame(frame)
    actions.grid(row=4, column=0, columnspan=2, sticky="e")
    ttk.Button(actions, text="選択", command=accept).pack(side="left", padx=4)
    ttk.Button(actions, text="閉じる", command=win.destroy).pack(side="left")
    query.trace_add("write", refresh)
    refresh()
    entry.focus_set()



class SkillPanel:
    def __init__(self, parent, browser):
        self.browser = browser
        self.root = parent
        self.files, self.skills, self.visible = {}, [], []
        self.current = self.human = None
        self.frames, self.times = [], []
        self.index, self.generation, self.timer = 0, 0, None
        self.temp = tempfile.TemporaryDirectory(prefix="asgard_skill_")
        self.audio_process = None
        self.selection_serial = 0
        self.sound_ids = {}
        self.head = None
        self.humans, self.heads = {}, []
        self.equipment_index, self.body_choices, self.head_choices = {}, {}, {}
        self.head_path = tk.StringVar()
        self.direction = tk.StringVar(value="2")
        self.direct = tk.BooleanVar(value=False)
        self.action_override = tk.StringVar(value="34")
        self.sound_choice = tk.StringVar()
        self.query, self.phase, self.body = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.status = tk.StringVar(value="BifrostのSkillDBとSkillVisualDBを読み込みます。")
        frame = ttk.Frame(parent, padding=12)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(0, weight=1)
        left, right = ttk.Frame(frame), ttk.Frame(frame, padding=(12, 0))
        left.grid(row=0, column=0, sticky="nsew")
        right.grid(row=0, column=1, sticky="nsew")
        left.rowconfigure(2, weight=1)
        left.columnconfigure(0, weight=1)
        ttk.Label(left, text="スキル・スペルを検索").grid(row=0, column=0, sticky="w")
        ttk.Entry(left, textvariable=self.query).grid(row=1, column=0, sticky="ew", pady=4)
        self.listbox = tk.Listbox(left, width=25, exportselection=False)
        self.listbox.grid(row=2, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(left, command=self.listbox.yview)
        scroll.grid(row=2, column=1, sticky="ns")
        self.listbox.configure(yscrollcommand=scroll.set)
        self.listbox.bind("<<ListboxSelect>>", self.select)
        self.query.trace_add("write", self.refresh)
        right.columnconfigure(0, weight=1)
        right.rowconfigure(6, weight=1)
        titlebar = ttk.Frame(right)
        titlebar.grid(row=0, column=0, sticky="ew")
        self.title = ttk.Label(titlebar, text="スキル・スペルを選択", font=("", 12, "bold"))
        self.title.pack(side="left")
        self.copy_button = ttk.Button(titlebar, text="名前をコピー", command=self.copy_name, state="disabled")
        self.copy_button.pack(side="right")
        self.listbox.bind("<Control-c>", self.copy_name)
        self.details = tk.Text(right, height=5, width=55, wrap="word", relief="flat", takefocus=True)
        self.details.grid(row=1, column=0, sticky="ew", pady=5)
        self.details.configure(state="disabled")
        self.bodybox, self.body_detail = self.equipment_bar(right, 2, "body", "人体DAT", self.body)
        self.headbox, self.head_detail = self.equipment_bar(right, 3, "head", "Head", self.head_path)
        headbar = ttk.Frame(right)
        headbar.grid(row=4, column=0, sticky="ew", pady=3)
        ttk.Label(headbar, text="方向").pack(side="left")
        direction = ttk.Combobox(headbar, textvariable=self.direction, values=tuple(map(str, range(8))),
                                  state="readonly", width=3)
        direction.pack(side="left")
        direction.bind("<<ComboboxSelected>>", self.preview)
        ttk.Checkbutton(headbar, text="action直接", variable=self.direct, command=self.preview).pack(side="left")
        override = ttk.Entry(headbar, textvariable=self.action_override, width=5)
        override.pack(side="left")
        override.bind("<Return>", self.preview)
        self.phasebox = ttk.Combobox(right, textvariable=self.phase, state="readonly",
                                    values=[x[0] for x in PHASES])
        self.phasebox.grid(row=5, column=0, sticky="ew", pady=6)
        self.phasebox.bind("<<ComboboxSelected>>", self.preview)
        self.canvas = tk.Canvas(right, bg="#cccccc", highlightthickness=0)
        self.canvas.grid(row=6, column=0, sticky="nsew")
        self.canvas.bind("<Configure>", lambda _: self.draw())
        buttons = ttk.Frame(right)
        buttons.grid(row=7, column=0, sticky="ew", pady=5)
        audio_controls = ttk.Frame(buttons)
        audio_controls.grid(row=0, column=0, sticky="w")
        self.soundbox = ttk.Combobox(audio_controls, textvariable=self.sound_choice, state="readonly", width=15)
        self.soundbox.pack(side="left")
        ttk.Button(audio_controls, text="音を再生", command=self.play_sound).pack(side="left")
        ttk.Button(audio_controls, text="WAV保存", command=self.save_sound).pack(side="left", padx=4)
        export_controls = ttk.Frame(buttons)
        export_controls.grid(row=1, column=0, sticky="w", pady=2)
        self.fmt = tk.StringVar(value="GIF")
        ttk.Combobox(export_controls, textvariable=self.fmt, values=("PNG", "GIF", "MP4"),
                     state="readonly", width=6).pack(side="left", padx=(0, 4))
        ttk.Button(export_controls, text="表示画像を保存", command=self.save_image).pack(side="left")
        ttk.Button(export_controls, text="演出セットを保存", command=self.save_set).pack(side="left", padx=4)
        ttk.Button(buttons, text="発動者・命中者を合成", command=self.scene_dialog).grid(row=2, column=0, sticky="w")
        ttk.Label(frame, textvariable=self.status, wraplength=960).grid(row=1, column=0, columnspan=2, sticky="w")

    def equipment_bar(self, parent, row, kind, label, variable):
        frame = ttk.Frame(parent)
        frame.grid(row=row, column=0, sticky="ew", pady=3)
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame, text=label).grid(row=0, column=0, sticky="w", padx=(0, 5))
        box = ttk.Combobox(frame, textvariable=variable, state="readonly", width=12)
        box.grid(row=0, column=1, sticky="ew")
        box.bind("<<ComboboxSelected>>", self.change_body if kind == "body" else self.change_head)
        controls = ttk.Frame(frame)
        controls.grid(row=1, column=1, sticky="w", pady=2)
        ttk.Button(controls, text="装備名で検索", command=lambda: self.search_equipment(kind)).pack(side="left")
        ttk.Button(controls, text="DAT選択", command=self.choose_body if kind == "body" else self.choose_head).pack(side="left", padx=4)
        detail = tk.StringVar()
        label_widget = ttk.Label(frame, textvariable=detail, wraplength=400)
        label_widget.grid(row=2, column=1, sticky="ew")
        label_widget.bind("<Configure>", lambda e: label_widget.configure(wraplength=max(120, e.width)))
        return box, detail

    def update_equipment_detail(self, kind):
        choices, variable, detail = ((self.body_choices, self.body, self.body_detail) if kind == "body"
                                     else (self.head_choices, self.head_path, self.head_detail))
        path = choices.get(variable.get())
        if not path:
            detail.set("未選択" if kind == "body" else "Headなし")
            return
        names = list(dict.fromkeys(n for n, _ in self.equipment_index.get(Path(path).name.lower(), [])))
        shown = " / ".join(names[:2]) if names else "対応名なし"
        if len(names) > 2:
            shown += f" ほか{len(names)-2}件（装備名で検索）"
        detail.set("装備名候補　" + shown + "\n" + Path(path).name)

    def set_equipment(self, kind, path):
        if kind == "body":
            if path and path not in self.body_choices.values():
                self.humans[path] = Path(path)
                self.body_choices = equipment_choices(self.humans, index=self.equipment_index)
                self.bodybox.configure(values=list(self.body_choices))
            choices, var, change = self.body_choices, self.body, self.change_body
        else:
            if path and path not in self.head_choices.values():
                if Path(path) not in self.heads:
                    self.heads.append(Path(path))
                self.head_choices = equipment_choices(list(self.head_choices.values()) + [path], index=self.equipment_index)
                self.headbox.configure(values=["なし"] + list(self.head_choices))
            choices, var, change = self.head_choices, self.head_path, self.change_head
        label = next((label for label, value in choices.items() if value == path), None)
        if label or (kind == "head" and not path):
            var.set(label or "なし")
            change()

    def search_equipment(self, kind):
        paths = list(self.humans) if kind == "body" else self.heads
        pick_equipment(self.root, paths, self.equipment_index,
                       "人体装備を検索" if kind == "body" else "Head装備を検索",
                       lambda p: self.set_equipment(kind, p), allow_none=kind == "head")

    def configure_sources(self, files):
        self.files = files
        self.generation += 1
        self.current = None
        self.selection_serial += 1
        self.clear()
        pick = lambda k: next(iter(files.get(k, [])), None)
        self.skills = skill_records(pick("skilldb"), pick("skillvisual"))
        try:
            self.equipment_index = equipment_index(pick("itemdb"))
        except (ValueError, OSError):
            self.equipment_index = {}
        humans = sorted(files.get("humans", []), key=lambda p: (p.name.lower() != "mb000.dat", str(p)))
        self.humans = {str(p): p for p in humans}
        self.body_choices = equipment_choices(self.humans, index=self.equipment_index)
        self.bodybox.configure(values=list(self.body_choices))
        self.body.set(next(iter(self.body_choices), ""))
        self.heads = sorted(files.get("heads", []), key=str)
        self.change_body()
        self.refresh()
        self.status.set(f"定義 {len(self.skills)}件。各演出は個別プレビューです。装備名は候補です。")

    def update_heads(self):
        path = self.body_choices.get(self.body.get(), "")
        prefix = Path(path).name[:1].lower() if path else ""
        candidates = [p for p in self.heads if prefix and p.name.lower().startswith(prefix + "h")]
        candidates.sort(key=lambda p: (p.name.lower() != prefix + "h000.dat", str(p)))
        self.head_choices = equipment_choices(candidates, index=self.equipment_index)
        self.headbox.configure(values=["なし"] + list(self.head_choices))
        self.head_path.set(next(iter(self.head_choices), "なし"))
        self.load_head()

    def load_head(self):
        self.head = None
        path = self.head_choices.get(self.head_path.get())
        if path:
            try:
                self.head = human_entry(path)
            except (ValueError, OSError) as exc:
                self.status.set(str(exc))
        self.update_equipment_detail("head")

    def change_head(self, *_):
        self.load_head()
        if self.current:
            self.preview()

    def choose_head(self):
        p = filedialog.askopenfilename(parent=self.root, filetypes=[("DAT", "*.dat")])
        if p:
            self.set_equipment("head", p)

    def change_body(self, *_):
        self.human = None
        self.update_heads()
        path = self.body_choices.get(self.body.get())
        if path:
            try:
                self.human = human_entry(path)
            except (ValueError, OSError) as exc:
                self.status.set(str(exc))
        self.update_equipment_detail("body")
        if self.current:
            self.preview()

    def choose_body(self):
        p = filedialog.askopenfilename(parent=self.root, filetypes=[("DAT", "*.dat")])
        if p:
            self.set_equipment("body", p)

    def refresh(self, *_):
        q = search_key(self.query.get()).strip()
        self.visible = [s for s in self.skills if q in search_key(s.name + " " + s.key)]
        self.listbox.delete(0, "end")
        for s in self.visible:
            self.listbox.insert("end", f"{s.name}  /  {s.key}")

    def select(self, *_):
        sel = self.listbox.curselection()
        if not sel:
            return
        self.current = self.visible[sel[0]]
        self.selection_serial += 1
        serial = self.selection_serial
        self.sound_ids = {}
        self.soundbox.configure(values=())
        self.sound_choice.set("")
        s = self.current
        def sounds_ready(found):
            if serial != self.selection_serial:
                return
            self.sound_ids = {f"{n} / {', '.join(labels)}": n for n, labels in found.items()}
            self.soundbox.configure(values=list(self.sound_ids))
            if self.sound_ids:
                self.soundbox.current(0)
                if not self.files.get("sounds"):
                    self.status.set("音声候補があります。AsgardフォルダにSoundN.datが見つかりません。")
            else:
                self.status.set("定義から音声候補を検出できませんでした。")
        self.browser.submit(lambda: skill_sound_candidates(s, self.files), sounds_ready, None)
        self.title.configure(text=s.name + "  /  " + s.key)
        self.copy_button.configure(state="normal")
        detail_text = ("\n".join("  ".join(f"{label} {s.values.get(key, '0')}" for label, key in PHASES[i:i+2])
                                  for i in range(0, len(PHASES), 2)) +
                       "\n" + preview_cast_default(s)[1] +
                       "\n演出後の効果確定まで " + s.values.get("EffectApplicationDelayMilliseconds", "0") + " ms")
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        self.details.insert("1.0", s.name + "  /  " + s.key + "\n" + detail_text)
        self.details.configure(state="disabled")
        available = [label for label, key in PHASES if visual_number(s, key)]
        self.phasebox.configure(values=available)
        self.phase.set(available[0] if available else "")
        self.preview()

    def copy_name(self, event=None):
        if self.current:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.current.name + " / " + self.current.key)
            self.status.set("スペル名とキーをコピーしました。")
        return "break"

    def clear(self):
        if self.timer:
            self.root.after_cancel(self.timer)
            self.timer = None
        self.frames, self.times = [], []
        self.canvas.delete("all")

    def preview(self, *_):
        self.generation += 1
        token = self.generation
        self.clear()
        if not self.current or not self.phase.get():
            return
        field = dict(PHASES)[self.phase.get()]
        number = visual_number(self.current, field)
        if field == "TargetSound":
            self.status.set(f"Sound ID {number}。音を再生・WAV保存できます。")
            return
        human, head, files = self.human, self.head, self.files
        direction, direct, override = int(self.direction.get()), self.direct.get(), self.action_override.get()
        self.status.set("演出を読み込んでいます…")
        def job():
            try:
                if field.endswith("Motion"):
                    if not human:
                        return None, "人体DATを選択してください。"
                    action = int(override) if direct else motion_action(number, direction)
                    track = human_track(human, head, action)
                    return track.frames, track.durations
                paths = files.get("effects", [])
                graph, reason = effect_definition(paths, number)
                if graph is None:
                    return None, reason
                return effect_graph_preview(paths, {str(number): graph}, number)
            except (ValueError, OSError, IndexError, KeyError) as exc:
                return None, str(exc)
        def ready(result):
            if token != self.generation:
                return
            if result[0] is None:
                self.status.set(result[1])
                return
            self.frames, self.times = result
            self.index = 0
            ref = ""
            if field.endswith("Motion"):
                action = int(override) if direct else motion_action(number, direction)
                ref = f" / DAT action {action}" + ("（直接指定）" if direct else "（番号×8＋方向の仮対応）")
            self.status.set(f"{field} {number}{ref} / {len(self.frames)}コマ / {sum(self.times)/1000:.2f}秒")
            self.fmt.set("GIF" if len(self.frames)>1 else "PNG")
            self.play()
        self.browser.submit(job, ready, None)

    def play(self):
        self.draw()
        field = dict(PHASES).get(self.phase.get(), "")
        if len(self.frames) > 1 or (self.frames and field.endswith("Effect")):
            def advance():
                self.index = (self.index+1) % len(self.frames)
                self.play()
            def cooldown():
                self.canvas.delete("all")
                self.index = 0
                self.timer = self.root.after(2000, self.play)
            delay = max(20, self.times[self.index])
            if field.endswith("Effect") and self.index == len(self.frames)-1:
                self.timer = self.root.after(delay, cooldown)
            else:
                self.timer = self.root.after(delay, advance)

    def draw(self):
        if not self.frames:
            return
        im = self.frames[self.index]
        w, h = max(1, self.canvas.winfo_width()), max(1, self.canvas.winfo_height())
        ratio = min(w/im.width, h/im.height, 4)
        from PIL import Image
        self.photo = ImageTk.PhotoImage(im.resize((max(1,int(im.width*ratio)), max(1,int(im.height*ratio))), Image.Resampling.NEAREST))
        self.canvas.delete("all")
        self.canvas.create_image(w//2, h//2, image=self.photo)

    def wave(self):
        n = self.sound_ids.get(self.sound_choice.get())
        if not n:
            raise ValueError("対応する音声IDがありません。Effect内の音声候補も未確認です。")
        return sound_wave(self.files.get("sounds", []), n)

    def play_sound(self):
        try:
            raw = self.wave()
            p = Path(self.temp.name) / "target.wav"
            p.write_bytes(raw)
            if os.name == "nt":
                import winsound
                winsound.PlaySound(str(p), winsound.SND_FILENAME | winsound.SND_ASYNC)
            elif shutil.which("ffplay"):
                if self.audio_process and self.audio_process.poll() is None:
                    self.audio_process.terminate()
                self.audio_process = subprocess.Popen(["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", str(p)])
            else:
                raise ValueError("この環境には音声再生機能がありません。WAV保存を利用してください。")
            self.status.set("音声を再生しています。")
        except (ValueError, OSError) as exc:
            self.status.set(str(exc))

    def save_sound(self):
        try:
            raw = self.wave()
            name = filedialog.asksaveasfilename(parent=self.root, defaultextension=".wav",
                initialfile=f"sound_{self.sound_ids.get(self.sound_choice.get())}.wav", filetypes=[("WAV", "*.wav")])
            if name:
                Path(name).write_bytes(raw)
                self.status.set("WAVを保存しました。")
        except (ValueError, OSError) as exc:
            self.status.set(str(exc))

    def save_image(self):
        if not self.frames:
            return
        fmt = self.fmt.get().lower()
        name = filedialog.asksaveasfilename(parent=self.root, defaultextension="."+fmt,
                                           filetypes=[(fmt.upper(), "*."+fmt)])
        if name:
            try:
                save_selection(self.frames, self.times, Path(name), fmt=fmt)
                self.status.set("表示画像を保存しました。")
            except (ValueError, OSError, RuntimeError) as exc:
                self.status.set(str(exc))

    def scene_dialog(self):
        if not self.current or not self.human:
            self.status.set("スキルと人体DATを選択してください。")
            return
        scene_skill, scene_files = self.current, self.files
        scene_body, scene_head, scene_direction = self.human, self.head, int(self.direction.get())
        initial_cast, cast_source = preview_cast_default(scene_skill)
        win = tk.Toplevel(self.root)
        win.title("発動者・命中者の合成プレビュー："+scene_skill.name)
        win.geometry("860x640")
        bar = ttk.Frame(win, padding=8)
        bar.pack(fill="x")
        cast, hit, distance = tk.StringVar(value=str(initial_cast)), tk.StringVar(value="400"), tk.StringVar(value="160")
        flight = tk.BooleanVar(value=False)
        for label, var in (("発動までms", cast), ("着弾までms", hit), ("横距離px", distance)):
            ttk.Label(bar, text=label).pack(side="left")
            ttk.Entry(bar, textvariable=var, width=6).pack(side="left", padx=3)
        ttk.Checkbutton(bar, text="飛翔を仮表示", variable=flight).pack(side="left")
        ttk.Label(win, text=cast_source+"。発動・着弾時間は手入力で変更可。着弾400msは仮値。",
                  wraplength=800).pack(fill="x", padx=8)
        review_path = tk.StringVar()
        review_bar = ttk.Frame(win, padding=(8, 0))
        review_bar.pack(fill="x")
        ttk.Label(review_bar, text="レビューJSON（任意）").pack(side="left")
        ttk.Entry(review_bar, textvariable=review_path, state="readonly").pack(side="left", fill="x", expand=True)
        def choose_review():
            chosen = filedialog.askopenfilename(parent=win, filetypes=[("レビューJSON", "*.json")])
            if chosen:
                review_path.set(chosen)
                flight.set(False)
                include_audio.set(False)
                build()
        def clear_review():
            review_path.set("")
            build()
        ttk.Button(review_bar, text="読み込む", command=choose_review).pack(side="left")
        ttk.Button(review_bar, text="解除", command=clear_review).pack(side="left")
        ttk.Label(win, text="レビュー指定時は開始・深度・XYだけを反映。DBは変更しません。",
                  wraplength=800).pack(fill="x", padx=8)
        targetbar = ttk.Frame(win, padding=8)
        targetbar.pack(fill="x")
        target_body = tk.StringVar(value="発動者と同じ")
        target_head = tk.StringVar(value="自動")
        body_choices = self.body_choices
        head_choices = equipment_choices(self.heads, index=self.equipment_index)
        targetbar.columnconfigure(1, weight=1)
        ttk.Label(targetbar, text="対象人体").grid(row=0, column=0, sticky="w")
        ttk.Combobox(targetbar, textvariable=target_body, values=["発動者と同じ"] + list(body_choices),
                     state="readonly", width=12).grid(row=0, column=1, sticky="ew", padx=6)
        ttk.Button(targetbar, text="装備名で検索", command=lambda: pick_equipment(
            win, self.humans, self.equipment_index, "対象人体を検索",
            lambda path: target_body.set(next((k for k, v in body_choices.items() if v == path), "発動者と同じ"))
        )).grid(row=0, column=2)
        ttk.Label(targetbar, text="対象Head").grid(row=1, column=0, sticky="w")
        ttk.Combobox(targetbar, textvariable=target_head, values=["自動", "なし"] + list(head_choices),
                     state="readonly", width=12).grid(row=1, column=1, sticky="ew", padx=6)
        ttk.Button(targetbar, text="装備名で検索", command=lambda: pick_equipment(
            win, self.heads, self.equipment_index, "対象Headを検索",
            lambda path: target_head.set(next((k for k, v in head_choices.items() if v == path), "なし")),
            allow_none=True)).grid(row=1, column=2)
        include_audio = tk.BooleanVar(value=True)
        ttk.Checkbutton(targetbar, text="音声合成", variable=include_audio).grid(row=2, column=1, sticky="w")
        canvas = tk.Canvas(win, bg="#cccccc", highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        status = tk.StringVar(value="時間・距離・描画順は仮設定です。音声は別途WAV保存できます。")
        ttk.Label(win, textvariable=status, wraplength=720).pack(fill="x", padx=8)
        controls = ttk.Frame(win, padding=8)
        controls.pack(fill="x")
        fmt = tk.StringVar(value="GIF")
        ttk.Combobox(controls, textvariable=fmt, values=("GIF", "MP4", "PNG"), state="readonly", width=6).pack(side="left")
        state = {"frames": [], "times": [], "timer": None, "index": 0, "closed": False, "generation": 0,
                 "audio": None, "process": None, "temp": tempfile.TemporaryDirectory(prefix="scene_", dir=self.temp.name)}
        def draw():
            if state["closed"] or not state["frames"]:
                return
            from PIL import Image
            im = state["frames"][state["index"]]
            w, h = max(1, canvas.winfo_width()), max(1, canvas.winfo_height())
            ratio = min(w/im.width, h/im.height, 3)
            state["photo"] = ImageTk.PhotoImage(im.resize((max(1, int(im.width*ratio)),
                max(1, int(im.height*ratio))), Image.Resampling.NEAREST))
            canvas.delete("all")
            canvas.create_image(w//2, h//2, image=state["photo"])
        def stop_audio():
            if state["process"] and state["process"].poll() is None:
                state["process"].terminate()
            state["process"] = None
            if os.name == "nt":
                import winsound
                winsound.PlaySound(None, 0)
        def play_audio():
            if not state["audio"]:
                return
            try:
                path = Path(state["temp"].name) / "scene.wav"
                path.write_bytes(state["audio"])
                if os.name == "nt":
                    import winsound
                    winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC)
                elif shutil.which("ffplay"):
                    state["process"] = subprocess.Popen(["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", str(path)])
            except OSError as exc:
                status.set(str(exc))
        def restart():
            if state["closed"]:
                return
            stop_audio()
            state["index"] = 0
            play_audio()
            tick()
        def tick():
            if state["closed"] or not state["frames"]:
                return
            draw()
            index = state["index"]
            delay = max(20, state["times"][index])
            if index == len(state["frames"])-1:
                def rest():
                    canvas.delete("all")
                    from scene_audio import wav_duration_ms
                    tail = max(0, wav_duration_ms(state["audio"]) - sum(state["times"])) if state["audio"] else 0
                    state["timer"] = win.after(2000 + tail, restart)
                state["timer"] = win.after(delay, rest)
            else:
                state["index"] += 1
                state["timer"] = win.after(delay, tick)
        def stop():
            if state["timer"]:
                win.after_cancel(state["timer"])
                state["timer"] = None
        def build():
            # Invalidate old output and pending jobs before validating the input.
            # Otherwise switching manifests with invalid timing can save stale frames.
            stop()
            stop_audio()
            canvas.delete("all")
            state["frames"], state["times"], state["audio"] = [], [], None
            state["generation"] += 1
            generation = state["generation"]
            try:
                c, h, d = int(cast.get()), int(hit.get()), int(distance.get())
            except ValueError:
                status.set("時間と距離を整数で指定してください。")
                return
            skill, files, body, head, direction, f = (scene_skill, scene_files, scene_body, scene_head,
                                                       scene_direction, flight.get())
            tb, th = target_body.get(), target_head.get()
            try:
                if tb == "発動者と同じ":
                    target_b, target_h = body, head
                else:
                    target_path = body_choices[tb]
                    target_b = human_entry(target_path)
                    prefix = Path(target_path).name[:1].lower() + "h"
                    matches = [p for p in head_choices.values() if Path(p).name.lower().startswith(prefix)]
                    matches.sort(key=lambda p: (Path(p).name.lower() != prefix + "000.dat", p))
                    target_h = human_entry(matches[0]) if matches else None
                if th == "なし":
                    target_h = None
                elif th != "自動":
                    target_h = human_entry(head_choices[th])
            except (ValueError, OSError) as exc:
                status.set(str(exc))
                return
            review_file = review_path.get()
            use_audio = include_audio.get() and not review_file
            status.set("合成しています…")
            def job():
                try:
                    review = None
                    if review_file:
                        from review_scene import load_review
                        review = load_review(review_file, skill, files)
                    frames, times, warnings = build_skill_scene(skill, files, body, head, direction, c, h, d,
                                                               f and not review_file, target_b, target_h, review=review)
                    audio, audio_warnings = mix_scene_audio(skill, files, c, h, sum(times)) if use_audio else (None, [])
                    return (frames, times, warnings + audio_warnings, audio), None
                except (ValueError, OSError, KeyError, IndexError, TypeError) as exc:
                    return None, str(exc)
            def ready(result):
                if state["closed"] or generation != state["generation"]:
                    return
                value, error = result
                if error:
                    status.set(error)
                    return
                frames, times, warnings, audio = value
                state.update(frames=frames, times=times, index=0, audio=audio)
                status.set("仮配置・仮タイミング / " + (" / ".join(warnings) if warnings else "素材読み込み成功"))
                restart()
            self.browser.submit(job, ready, None)
        def save():
            if not state["frames"]:
                return
            extension = fmt.get().lower()
            p = filedialog.asksaveasfilename(parent=win, defaultextension="."+extension,
                filetypes=[(extension.upper(), "*."+extension)])
            if p:
                try:
                    if extension == "mp4" and state["audio"]:
                        with tempfile.TemporaryDirectory() as d:
                            video = Path(d)/"video.mp4"
                            from scene_audio import wav_duration_ms
                            frames, times = list(state["frames"]), list(state["times"])
                            tail = wav_duration_ms(state["audio"]) - sum(times)
                            if tail > 0:
                                frames.append(frames[-1])
                                times.append(tail)
                            save_selection(frames, times, video, fmt="mp4")
                            mux_audio(video, state["audio"], Path(p))
                    else:
                        save_selection(state["frames"], state["times"], Path(p), fmt=extension)
                    status.set("保存しました。GIFには音声が入りません。必要なら合成WAVを保存してください。")
                except (ValueError, OSError, RuntimeError) as exc:
                    status.set(str(exc))
        def save_wav():
            if not state["audio"]:
                status.set("合成音声がありません。Sound DATと演出の音声候補を確認してください。")
                return
            p = filedialog.asksaveasfilename(parent=win, defaultextension=".wav", filetypes=[("WAV", "*.wav")])
            if p:
                try:
                    Path(p).write_bytes(state["audio"])
                    status.set("合成WAVを保存しました。")
                except OSError as exc:
                    status.set(str(exc))
        def close():
            state["closed"] = True
            stop()
            stop_audio()
            state["temp"].cleanup()
            win.destroy()
        ttk.Button(controls, text="合成し直す", command=build).pack(side="left", padx=6)
        ttk.Button(controls, text="合成画像を保存", command=save).pack(side="left")
        ttk.Button(controls, text="合成WAVを保存", command=save_wav).pack(side="left", padx=6)
        canvas.bind("<Configure>", lambda _: draw())
        win.protocol("WM_DELETE_WINDOW", close)
        build()

    def save_set(self):
        if not self.current:
            return
        folder = filedialog.askdirectory(parent=self.root, title="演出セットの保存先")
        if not folder:
            return
        skill, files, human, fmt = self.current, self.files, self.human, self.fmt.get()
        head, direction = self.head, int(self.direction.get())
        self.status.set("演出セットを保存しています…")
        def job():
            return export_skill_set(skill, files, human, folder, fmt, head, direction)
        def ready(result):
            output, records = result
            failed = sum(r["status"] != "ok" for r in records)
            self.status.set(f"保存先 {output} / 成功 {len(records)-failed}件 / 失敗 {failed}件")
        self.browser.submit(job, ready, None)

    def close(self):
        self.generation += 1
        self.clear()
        if self.audio_process and self.audio_process.poll() is None:
            self.audio_process.terminate()
        if os.name == "nt":
            import winsound
            winsound.PlaySound(None, 0)
        self.temp.cleanup()
