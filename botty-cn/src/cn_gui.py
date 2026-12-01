"""Chinese Tk control panel. The UI itself never imports or drives the game."""

import csv
import json
import os
import subprocess
import sys
import time
import tkinter as tk
import uuid
from collections import deque
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from cn_gui_model import InstanceLock, LineTail, LockSettings, pickup_row
from cn_runtime import application_root
from cn_runs import ROUTE_ORDER, RunSettings
from cn_state import CNState

STATES = {
    "idle": "就绪 · 未启动",
    "loading": "正在加载运行器",
    "ready": "运行器已就绪",
    "starting": "正在检测游戏窗口",
    "running": "运行中",
    "pause_requested": "已请求暂停 · 当前步骤结束后生效",
    "stopping": "正在停止脚本",
    "stopped": "已停止",
    "error": "运行器出错",
}


def worker_command(status, max_routes=None):
    if getattr(sys, "frozen", False):
        executable = application_root() / "BottyCN-Console.exe"
        command = [str(executable), "--worker", "--status", str(status)]
    else:
        command = [
            str(Path(sys.executable).with_name("python.exe"))
            if Path(sys.executable).name.lower() == "pythonw.exe"
            else sys.executable,
            str(Path(__file__).with_name("cn_launcher.py")),
            "--worker",
            "--status",
            str(status),
        ]
    if max_routes is not None:
        command += ["--max-routes", str(max_routes)]
    return command


class Panel:
    def __init__(self, root, max_routes=None):
        self.root = root
        self.base = application_root()
        self.log_dir = self.base / "log"
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.lock_settings = LockSettings()
        self.lock_error = ""
        try:
            self.saved_locks = set(self.lock_settings.load())
        except (ValueError, OSError) as exc:
            self.saved_locks = set()
            self.lock_error = str(exc)
        self.run_settings = RunSettings(self.lock_settings.path.with_name("run-settings.json"))
        self.run_error = ""
        try:
            self.saved_routes = self.run_settings.load()
        except (ValueError, OSError) as exc:
            self.saved_routes = ()
            self.run_error = str(exc)
        self.locks = set(self.saved_locks)
        self.process = None
        self.process_output = None
        self.status_path = None
        self.state = "idle"
        self.stop_deadline = None
        self.closing = False
        self.destroyed = False
        self.logs = deque(maxlen=4000)
        self.rows = deque(maxlen=2000)
        self.tails = [
            (LineTail(self.log_dir / "log.txt"), ""),
            (LineTail(self.log_dir / "gui-worker.txt"), "[运行器] "),
        ]
        self.events = LineTail(self.log_dir / "cn-events.jsonl")
        self.malformed = 0
        self.last_summary = 0
        self._build(max_routes)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self._tick()

    @property
    def alive(self):
        return self.process is not None and self.process.poll() is None

    def _build(self, max_routes):
        from cn_launcher import VERSION

        self.root.title("Botty CN · 国服 KP / K3C 控制台 " + VERSION)
        height = max(700, min(790, self.root.winfo_screenheight() - 110))
        self.root.geometry(f"1080x{height}+40+20")
        self.root.minsize(960, 700)
        self.root.option_add("*Font", ("Microsoft YaHei UI", 10))
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TButton", padding=(12, 6))
        style.configure("TNotebook.Tab", padding=(18, 8))
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 19, "bold"))
        style.configure("Card.TLabel", font=("Microsoft YaHei UI", 12, "bold"))
        outer = ttk.Frame(self.root, padding=18)
        outer.pack(fill="both", expand=True)
        header = ttk.Frame(outer)
        header.pack(fill="x")
        ttk.Label(header, text="BOTTY CN  /  新星女巫 · KP / K3C", style="Title.TLabel").pack(side="left")
        ttk.Button(header, text="使用说明", command=self.help).pack(side="right")
        ttk.Label(
            outer,
            text="线上角色 · CTA / 能量护盾 / 雷暴    |    打开界面不自动开刷",
            foreground="#536477",
        ).pack(anchor="w", pady=(7, 12))
        self.status_var = tk.StringVar(value=STATES["idle"])
        self.summary = tk.StringVar(value="正在读取本地记录…")
        box = ttk.LabelFrame(outer, text="运行控制", padding=12)
        box.pack(fill="x")
        ttk.Label(box, textvariable=self.status_var, style="Card.TLabel").pack(anchor="w")
        ttk.Label(box, textvariable=self.summary).pack(anchor="w", pady=(5, 9))
        routes = ttk.Frame(box)
        routes.pack(fill="x", pady=(0, 8))
        ttk.Label(routes, text="运行线路：").pack(side="left")
        self.route_vars = {r: tk.BooleanVar(value=r in self.saved_routes) for r in ROUTE_ORDER}
        self.route_widgets = []
        for route, label in (("run_trav", "K3C（崔凡克议会，先运行）"), ("run_pindle", "KP（暴躁外皮）")):
            widget = ttk.Checkbutton(routes, text=label, variable=self.route_vars[route])
            widget.pack(side="left", padx=(0, 12))
            self.route_widgets.append(widget)
        self.route_save_button = ttk.Button(routes, text="保存线路", command=self.save_runs)
        self.route_save_button.pack(side="left")
        self.character_var = tk.StringVar(value="目标：游戏当前选中的线上角色 · 不切换、不识别角色名")
        ttk.Label(box, textvariable=self.character_var, foreground="#536477").pack(anchor="w", pady=(0, 8))
        bar = ttk.Frame(box)
        bar.pack(fill="x")
        self.start_button = ttk.Button(bar, text="开始 / 继续", command=self.start)
        self.start_button.pack(side="left")
        self.pause_button = ttk.Button(bar, text="请求暂停", command=lambda: self.send("pause"))
        self.pause_button.pack(side="left", padx=8)
        self.stop_button = ttk.Button(bar, text="停止脚本", command=self.stop)
        self.stop_button.pack(side="left")
        ttk.Label(bar, text="本次最多轮数（0=不限）").pack(side="left", padx=(20, 6))
        self.limit_var = tk.StringVar(value=str(max_routes or 0))
        self.limit_widget = ttk.Spinbox(
            bar, from_=0, to=99999, width=7, textvariable=self.limit_var
        )
        self.limit_widget.pack(side="left")
        ttk.Label(
            box,
            text="F11 开始/暂停（运行器启动后生效） · F12 停止脚本。暂停不是即时保护，停止不保证保存退出。",
            foreground="#8b591a",
        ).pack(anchor="w", pady=(9, 0))
        book = ttk.Notebook(outer)
        book.pack(fill="both", expand=True, pady=(14, 8))
        self.book = book
        lock_page = ttk.Frame(book, padding=16)
        log_page = ttk.Frame(book, padding=12)
        loot_page = ttk.Frame(book, padding=12)
        book.add(lock_page, text="背包锁定")
        book.add(log_page, text="运行日志")
        book.add(loot_page, text="拾取记录")
        self._build_locks(lock_page)
        self._build_logs(log_page)
        self._build_loot(loot_page)
        footer = ttk.Frame(outer)
        footer.pack(fill="x", side="bottom", before=book)
        ttk.Label(
            footer, text="实验版 · 先单轮试跑；非长时间实机验收版本", foreground="#8b591a"
        ).pack(side="left")
        ttk.Button(footer, text="打开日志目录", command=lambda: os.startfile(self.log_dir)).pack(
            side="right"
        )
        self._refresh_buttons()

    def _build_locks(self, page):
        # Keep every control reachable at 125/150% display scaling and small windows.
        canvas = tk.Canvas(page, highlightthickness=0, height=180)
        scrollbar = ttk.Scrollbar(page, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        canvas.pack(fill="both", expand=True)
        content = ttk.Frame(canvas)
        item = canvas.create_window((0, 0), window=content, anchor="nw")
        content.bind("<Configure>", lambda event: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(item, width=event.width))
        self.lock_canvas = canvas
        page = content
        ttk.Label(page, text="人物背包 · 与游戏内方向一致（左 → 右）", style="Card.TLabel").pack(
            anchor="w"
        )
        ttk.Label(
            page, text="点击左侧格子切换保护。橙色=锁定；浅色=可拾取/转存；灰色=固定保护区。"
        ).pack(anchor="w", pady=(6, 10))
        grid = ttk.Frame(page)
        grid.pack(anchor="w")
        self.cell_buttons = {}
        for c in range(10):
            ttk.Label(grid, text=str(c + 1), anchor="center", width=7).grid(
                row=0, column=c, pady=(0, 5)
            )
        for r in range(4):
            for c in range(10):
                b = tk.Button(
                    grid,
                    width=6,
                    height=2,
                    relief="flat",
                    borderwidth=1,
                    command=lambda c=c, r=r: self.toggle_cell(c, r),
                )
                b.grid(row=r + 1, column=c, padx=3, pady=3)
                self.cell_buttons[c, r] = b
        self.lock_count = tk.StringVar()
        ttk.Label(page, textvariable=self.lock_count).pack(anchor="w", pady=10)
        controls = ttk.Frame(page)
        controls.pack(anchor="w")
        self.save_button = ttk.Button(controls, text="保存锁定设置", command=self.save_locks)
        self.save_button.pack(side="left")
        self.reset_button = ttk.Button(
            controls, text="恢复默认（仅右两列）", command=self.reset_locks
        )
        self.reset_button.pack(side="left", padx=8)
        ttk.Label(
            page,
            text="• 右两列尚无空格校准样本，本版不支持解锁。\n• 锁定是脚本保护，不是游戏保留空位：新增锁定格必须已有护符等保护物品。\n• 任一新增锁定格被识别为空时，运行器拒绝拾取/维护；跨格物品须锁定全部占格。\n• 只能停止后保存；存在待拾尸或待转存暗金记录时，先按原设置完成恢复。",
            foreground="#745421",
            justify="left",
        ).pack(anchor="w", pady=(14, 4))
        self.lock_message = tk.StringVar(
            value=self.lock_error or "设置文件：" + str(self.lock_settings.path)
        )
        ttk.Label(page, textvariable=self.lock_message, foreground="#7b4050", wraplength=950).pack(
            anchor="w"
        )
        self.paint_cells()

    def paint_cells(self):
        for (c, r), button in self.cell_buttons.items():
            fixed = c >= 8
            selected = fixed or (c, r) in self.locks
            button.configure(
                text="固定" if fixed else ("锁定" if selected else "可用"),
                bg="#a7b0bb" if fixed else ("#efbb73" if selected else "#e8eef4"),
                fg="#273646",
                disabledforeground="#3b4652",
                state="disabled" if fixed or self.alive else "normal",
            )
        dirty = self.locks != self.saved_locks
        self.lock_count.set(
            f"保护 {8 + len(self.locks)} / 40 格 · 可用 {32 - len(self.locks)} 格"
            + ("  · 有未保存修改" if dirty else "  · 已保存/默认")
        )

    def toggle_cell(self, c, r):
        if self.alive or c >= 8:
            return
        cell = (c, r)
        if cell in self.locks:
            self.locks.remove(cell)
        else:
            self.locks.add(cell)
        self.paint_cells()

    def reset_locks(self):
        if not self.alive:
            self.locks.clear()
            self.paint_cells()

    def save_locks(self):
        try:
            self.lock_settings.save(
                tuple(sorted(self.locks)), log_dir=self.log_dir, running=self.alive
            )
            self.saved_locks = set(self.locks)
            self.lock_error = ""
            self.lock_message.set("已保存，下次启动运行器生效。新增锁定格须已有保护物品。")
            self.paint_cells()
            return True
        except (ValueError, RuntimeError, OSError) as exc:
            messagebox.showerror("无法保存", str(exc), parent=self.root)
            return False

    def _build_logs(self, page):
        bar = ttk.Frame(page)
        bar.pack(fill="x", pady=(0, 8))
        ttk.Label(bar, text="筛选").pack(side="left")
        self.filter_var = tk.StringVar()
        search = ttk.Entry(bar, textvariable=self.filter_var, width=36)
        search.pack(side="left", padx=8)
        search.bind("<KeyRelease>", lambda event: self.render_logs())
        self.follow_logs = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text="自动滚动", variable=self.follow_logs).pack(side="left")
        ttk.Button(bar, text="清空界面", command=self.clear_logs).pack(side="right")
        frame = ttk.Frame(page)
        frame.pack(fill="both", expand=True)
        self.log_text = tk.Text(
            frame, wrap="none", state="disabled", bg="#152333", fg="#d9e6ee", font=("Consolas", 10)
        )
        sy = ttk.Scrollbar(frame, orient="vertical", command=self.log_text.yview)
        sx = ttk.Scrollbar(frame, orient="horizontal", command=self.log_text.xview)
        self.log_text.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        sy.pack(side="right", fill="y")
        sx.pack(side="bottom", fill="x")
        self.log_text.pack(fill="both", expand=True)
        ttk.Label(
            page,
            text="增量读取 log.txt 与 gui-worker.txt；仅保留最近 4000 行。清空界面不会删除原始日志。",
        ).pack(anchor="w", pady=(6, 0))

    def render_logs(self):
        query = self.filter_var.get().casefold()
        old_position = self.log_text.yview()[0]
        text = "\n".join(line for line in self.logs if query in line.casefold())
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.insert("end", text)
        self.log_text.configure(state="disabled")
        if self.follow_logs.get():
            self.log_text.see("end")
        else:
            self.log_text.yview_moveto(old_position)

    def clear_logs(self):
        self.logs.clear()
        self.render_logs()

    def _build_loot(self, page):
        bar = ttk.Frame(page)
        bar.pack(fill="x", pady=(0, 8))
        self.verified_only = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            bar, text="仅看已确认拾取", variable=self.verified_only, command=self.render_loot
        ).pack(side="left")
        self.loot_summary = tk.StringVar(value="等待拾取事件")
        ttk.Label(bar, textvariable=self.loot_summary).pack(side="left", padx=15)
        ttk.Button(bar, text="导出当前列表 CSV", command=self.export).pack(side="right")
        frame = ttk.Frame(page)
        frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(
            frame, columns=("time", "name", "key", "action", "result"), show="headings"
        )
        for key, title, width in [
            ("time", "时间", 145),
            ("name", "物品名称", 210),
            ("key", "代码", 70),
            ("action", "动作", 100),
            ("result", "验证结果", 250),
        ]:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, minwidth=60)
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.tag_configure("verified", foreground="#167253")
        ttk.Label(
            page,
            text="读取 cn-events.jsonl 最近数据（最多 2000 条）。仅 verified 是确认拾取；不是所有地面掉落的扫描清单。",
        ).pack(anchor="w", pady=(7, 0))

    def visible_rows(self):
        return [row for row in self.rows if not self.verified_only.get() or row["collected"]]

    def render_loot(self):
        children = self.tree.get_children()
        if children:
            self.tree.delete(*children)
        for row in self.visible_rows():
            self.tree.insert(
                "",
                "end",
                values=tuple(row[k] for k in ("time", "name", "key", "action", "result")),
                tags=("verified",) if row["collected"] else (),
            )
        self.loot_summary.set(
            f"已加载 {len(self.rows)} 条 · 确认拾取 {sum(r['collected'] for r in self.rows)}"
            + (f" · 无效行 {self.malformed}" if self.malformed else "")
        )

    def export(self):
        destination = filedialog.asksaveasfilename(
            parent=self.root,
            title="导出当前显示的拾取记录",
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv")],
        )
        if not destination:
            return
        try:
            with open(destination, "w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(["时间", "物品名称", "代码", "动作", "验证结果"])
                for row in self.visible_rows():
                    values = [row[k] for k in ("time", "name", "key", "action", "result")]
                    writer.writerow(
                        [
                            "'" + value if value.startswith(("=", "+", "-", "@")) else value
                            for value in values
                        ]
                    )
        except OSError as exc:
            messagebox.showerror("导出失败", str(exc), parent=self.root)

    def help(self):
        path = self.base / "使用说明.html"
        if not path.exists():
            path = self.base.parent / "docs/安装版使用说明.html"
        if path.exists():
            os.startfile(path)
        else:
            messagebox.showinfo(
                "使用说明",
                "先在已登录的线上角色菜单选好要运行的角色；脚本使用当前选择，不更换角色。保持1280×720客户区，先限制1轮。停止脚本不保证保存退出。",
                parent=self.root,
            )

    def selected_routes(self):
        return RunSettings.validate([r for r in ROUTE_ORDER if self.route_vars[r].get()])

    def save_runs(self):
        try:
            self.saved_routes = self.run_settings.save(
                self.selected_routes(), log_dir=self.log_dir, running=self.alive
            )
            self.run_error = ""
            return True
        except (ValueError, OSError, RuntimeError) as exc:
            messagebox.showerror("线路配置", str(exc), parent=self.root)
            return False

    def start(self):
        if self.closing:
            return
        if self.alive:
            self.send("resume")
            return
        if self.run_error:
            messagebox.showerror("线路配置错误", self.run_error + "；请检查后保存线路", parent=self.root)
            return
        try:
            routes = self.selected_routes()
        except ValueError as exc:
            messagebox.showerror("线路配置", str(exc), parent=self.root)
            return
        if "run_trav" in routes:
            try:
                from cn_trav import WaypointCalibration
                WaypointCalibration(self.run_settings.path.parent).load()
            except (ValueError, OSError) as exc:
                messagebox.showerror("K3C尚未就绪", str(exc), parent=self.root)
                return
        if self.locks != self.saved_locks:
            messagebox.showwarning(
                "请先保存", "背包锁定有未保存修改，请先保存或恢复。", parent=self.root
            )
            return
        if self.lock_error:
            messagebox.showerror("锁定配置错误", self.lock_error, parent=self.root)
            return
        try:
            limit = int(self.limit_var.get())
            if not 0 <= limit <= 99999:
                raise ValueError()
        except ValueError:
            messagebox.showerror("路线次数", "填写0至99999的整数，0表示不限。", parent=self.root)
            return
        if not self.save_runs():
            return
        try:
            # Catch another console/worker, but release before the owned worker takes over.
            check = InstanceLock(self.log_dir / "worker.lock")
            check.acquire()
            check.close()
            self.status_path = self.log_dir / "gui" / ("status-" + uuid.uuid4().hex + ".json")
            self.status_path.parent.mkdir(parents=True, exist_ok=True)
            self.process_output = (self.log_dir / "gui-worker.txt").open("ab", buffering=0)
            self.process = subprocess.Popen(
                worker_command(self.status_path, limit or None),
                cwd=self.base,
                stdin=subprocess.PIPE,
                stdout=self.process_output,
                stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
            )
            self.state = "loading"
            self.send("start")
            self._refresh_buttons()
        except (OSError, RuntimeError) as exc:
            self.state = "error"
            self.status_var.set(str(exc))
            if self.process_output:
                self.process_output.close()
                self.process_output = None
            messagebox.showerror("无法启动", str(exc), parent=self.root)

    def send(self, command):
        if not self.alive:
            return
        try:
            self.process.stdin.write((json.dumps({"command": command}) + "\n").encode())
            self.process.stdin.flush()
        except (BrokenPipeError, OSError):
            self.logs.append("[GUI] 运行器连接已断开")

    def stop(self):
        if self.alive and self.stop_deadline is None:
            self.send("stop")
            self.process.stdin.close()
            self.state = "stopping"
            self.stop_deadline = time.monotonic() + 15
            self._refresh_buttons()

    def close(self):
        if self.closing:
            return
        if self.alive and not messagebox.askyesno(
            "停止并关闭",
            "关闭窗口将停止所属脚本，但不保证保存退出游戏。确认关闭？",
            parent=self.root,
        ):
            return
        self.closing = True
        if self.alive:
            self.stop()
        else:
            self.destroyed = True
            self.root.destroy()

    def _refresh_buttons(self):
        alive = self.alive
        self.start_button.configure(
            state="normal" if not alive or self.state == "pause_requested" else "disabled"
        )
        self.pause_button.configure(
            state="normal" if alive and self.state == "running" else "disabled"
        )
        self.stop_button.configure(
            state="normal" if alive and self.state != "stopping" else "disabled"
        )
        for widget in (*self.route_widgets, self.route_save_button):
            widget.configure(state="disabled" if alive else "normal")
        self.limit_widget.configure(state="disabled" if alive else "normal")
        self.save_button.configure(state="disabled" if alive else "normal")
        self.reset_button.configure(state="disabled" if alive else "normal")
        self.status_var.set(STATES.get(self.state, self.state))
        self.character_var.set("目标：游戏当前选中的线上角色 · 不切换、不识别角色名")
        self.paint_cells()

    def _tick(self):
        if self.destroyed:
            return
        try:
            changed = False
            for tail, prefix in self.tails:
                lines = tail.read()
                if lines:
                    self.logs.extend(prefix + line for line in lines)
                    changed = True
            if changed:
                self.render_logs()
            events_changed = False
            for line in self.events.read():
                try:
                    row = pickup_row(json.loads(line))
                except ValueError:
                    self.malformed += 1
                    events_changed = True
                    continue
                if row is not None:
                    self.rows.append(row)
                    events_changed = True
            if events_changed:
                self.render_loot()
            if self.alive:
                if self.stop_deadline is not None:
                    if time.monotonic() >= self.stop_deadline:
                        # Only terminate this Popen child, never D2R or arbitrary Python processes.
                        subprocess.Popen(
                            ["taskkill", "/PID", str(self.process.pid), "/T", "/F"],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                        )
                        self.logs.append(
                            "[GUI] 运行器未及时退出，已终止所属进程；请确认游戏内安全并松开按键。"
                        )
                        self.stop_deadline = time.monotonic() + 5
                elif self.status_path and self.status_path.exists():
                    try:
                        status = json.loads(self.status_path.read_text(encoding="utf-8"))
                        # Windows venv launchers wrap a second Python process; its
                        # pid differs from Popen.pid. This per-run UUID path cannot
                        # contain a prior session's status.
                        if type(status.get("pid")) is int and status["pid"] > 0:
                            self.state = status["state"]
                            if status.get("error"):
                                self.logs.append("[GUI] " + status["error"])
                    except (ValueError, KeyError, TypeError, AttributeError, OSError):
                        pass
            elif self.process is not None:
                code = self.process.returncode
                if self.process.stdin and not self.process.stdin.closed:
                    self.process.stdin.close()
                if self.process_output:
                    self.process_output.close()
                    self.process_output = None
                self.process = None
                self.stop_deadline = None
                self.state = "stopped" if code == 0 else "error"
                self.logs.append(f"[GUI] 运行器退出，代码 {code}；未自动重启。")
                self.render_logs()
                if self.closing:
                    self.destroyed = True
                    self.root.destroy()
                    return
            now = time.monotonic()
            if now - self.last_summary > 2:
                self.last_summary = now
                try:
                    path = self.log_dir / "cn-state.json"
                    counters = CNState(path)
                    routes = counters.completed_routes
                    games = counters.finished_games
                    last = counters.last_finished_maintenance
                    self.summary.set(
                        f"累计完成并保存轮数：{routes}    |    维护计数（含失败局）：{games}    |    "
                        f"距下次20局维护：{max(0, 20 - (games - last))}    |    数据目录：{self.log_dir}"
                    )
                except (ValueError, TypeError, OSError):
                    self.summary.set("路线记录不可读；未重置计数。请查看日志。")
            self._refresh_buttons()
        except OSError as exc:
            self.status_var.set("日志读取失败：" + str(exc))
        finally:
            if not self.destroyed:
                self.root.after(500, self._tick)


def launch(max_routes=None, auto_start=False):
    lock = InstanceLock(application_root() / "log/gui.lock")
    root = tk.Tk()
    try:
        lock.acquire()
        panel = Panel(root, max_routes=max_routes)
        if auto_start:
            root.after(1000, panel.start)
        root.mainloop()
        return 0
    except Exception as exc:
        messagebox.showerror("Botty CN", str(exc), parent=root)
        return 1
    finally:
        lock.close()
        try:
            root.destroy()
        except tk.TclError:
            pass
