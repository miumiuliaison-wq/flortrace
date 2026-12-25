# -*- coding: utf-8 -*-
"""桌面面板（tkinter）。

与安卓端共用同一套引擎/调度/配置，只是把交互换成窗口：
开关、进度、一次性执行、探接口、设置、文档、检查更新。
"""
from __future__ import annotations

import json
import os
import threading
import time
import tkinter as tk
import urllib.request
import webbrowser
from tkinter import messagebox, ttk

from . import APP_NAME, __version__, config as config_mod
from .engine import RunEngine
from .usage import DOC as DOC_TEXT, DISCLAIMER as DISCLAIMER_TEXT, DISCLAIMER_LEAD

POLL_LOG_MS = 1500


class Panel:
    def __init__(self, base_dir: str):
        self.base_dir = base_dir
        self.engine = RunEngine(base_dir, logger=self.append_log)
        self.engine.disable_legacy_auto()
        self.auto_job = None
        self.running = False
        self.map_server = None

        self.root = tk.Tk()
        self.root.title("%s %s" % (APP_NAME, __version__))
        self.root.geometry("420x560")
        self.root.minsize(380, 480)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self._apply_theme()

        self._build_widgets()
        self.refresh()
        self.root.after(200, self.maybe_show_disclaimer)
        self.root.after(1000, self.poll_status)

    # ------------------------------------------------------------ UI
    def _apply_theme(self) -> None:
        self.root.configure(background="#f4f7fb")
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", background="#f4f7fb", foreground="#182b55", font=("Microsoft YaHei", 10))
        style.configure("TButton", background="#ffffff", foreground="#2547a8", padding=(8, 7), bordercolor="#dce4f0")
        style.map("TButton", background=[("active", "#e8edf8")], foreground=[("disabled", "#62718b")])
        style.configure("TProgressbar", background="#2547a8", troughcolor="#e1e7f2", borderwidth=0)
        style.configure("TEntry", fieldbackground="#ffffff", foreground="#182b55")
        style.configure("TLabelframe", bordercolor="#dce4f0")
        brand = os.path.join(os.path.dirname(__file__), "assets", "web", "brand")
        self._icon = tk.PhotoImage(file=os.path.join(brand, "lily-icon.png"))
        self.root.iconphoto(True, self._icon)
        if os.name == "nt":
            self.root.iconbitmap(os.path.join(brand, "lily.ico"))

    def _build_widgets(self) -> None:
        pad = {"padx": 12, "pady": 6}

        header = ttk.Frame(self.root)
        header.pack(fill="x", **pad)
        ttk.Label(header, text=APP_NAME, font=("", 18, "bold")).pack(side="left")
        ttk.Label(header, text="v" + __version__, foreground="#888").pack(side="right")

        box = ttk.LabelFrame(self.root, text="手动运行")
        box.pack(fill="x", **pad)

        self.progress = ttk.Progressbar(box, maximum=config_mod.DEFAULT_CONFIG["per_week"], value=0)
        self.progress.pack(fill="x", padx=8, pady=(0, 4))
        self.status_var = tk.StringVar(value="—")
        ttk.Label(box, textvariable=self.status_var, foreground="#555").pack(
            anchor="w", padx=8, pady=(0, 6))

        actions = ttk.Frame(self.root)
        actions.pack(fill="x", **pad)
        for index, (text, command) in enumerate([
            ("跑一次", self.run_once),
            ("探接口", self.probe),
            ("重新登录并检查", self.reauthenticate),
            ("查看并复制诊断", self.show_diagnostics),
            ("使用文档", self.show_doc),
            ("设置", self.show_settings),
            ("检查更新", self.check_update),
            ("打开日志", self.open_log),
            ("地图路线", self.open_map),
        ]):
            button = ttk.Button(actions, text=text, command=command)
            button.grid(row=index // 3, column=index % 3, sticky="ew", padx=4, pady=4)
            if text == "跑一次":
                self.run_button = button
            if text == "探接口":
                self.probe_button = button
            if text == "重新登录并检查":
                self.reauth_button = button
            actions.columnconfigure(index % 3, weight=1)

        log_box = ttk.LabelFrame(self.root, text="运行日志")
        log_box.pack(fill="both", expand=True, **pad)
        self.log_text = tk.Text(log_box, height=10, wrap="word", state="disabled",
                                font=("Consolas", 9), background="#ffffff", foreground="#182b55",
                                relief="flat", padx=8, pady=8)
        self.log_text.pack(fill="both", expand=True, padx=6, pady=6)

        ttk.Button(self.root, text="退出", command=self.close).pack(
            anchor="e", padx=12, pady=(0, 12))

    def open_map(self):
        from .server import start_map_server
        if self.map_server is None:
            self.map_server = start_map_server(self.engine)
        webbrowser.open("http://127.0.0.1:%d/map" % self.map_server.server_address[1])

    def close(self):
        if self.map_server is not None:
            self.map_server.shutdown()
            self.map_server.server_close()
        self.root.destroy()

    # ------------------------------------------------------------ 日志
    def append_log(self, line: str) -> None:
        line = self.engine.redact(line)
        if threading.current_thread() is not threading.main_thread():
            self.root.after(0, lambda: self.append_log(line))
            return
        self.log_text.configure(state="normal")
        self.log_text.insert("end", line + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    # ------------------------------------------------------------ 状态
    def refresh(self) -> None:
        state = self.engine.state()
        done = self.engine.week_count(state)
        self.running = self.engine.running
        self.progress.configure(maximum=7, value=min(done, 7))
        self.status_var.set("本周 %s：已完成 %d 天　今天%s" % (
            self.engine.iso_week(), done, "已打卡" if self.engine.done_today(state) else "未打卡"))
        self.run_button.configure(text="运行中…" if self.running else "跑一次",
                                  state="disabled" if self.running or self.engine.checking or self.engine.auth_state == "expired" else "normal")
        for button in (self.probe_button, self.reauth_button):
            button.configure(state="disabled" if self.running or self.engine.checking else "normal")
        if self.engine.checking:
            self.status_var.set("正在检查：" + self.engine.diagnostics().get("phase", "准备"))
        elif self.engine.auth_state == "expired":
            self.status_var.set("登录已失效，请点击重新登录并检查")

    def poll_status(self):
        self.refresh()
        self.root.after(1000, self.poll_status)

    # ------------------------------------------------------------ 动作
    def run_once(self) -> None:
        if not self.engine.submit_run():
            self.append_log("已有任务运行中，请等待结束后重试")
        self.refresh()

    def probe(self) -> None:
        if not self.engine.submit_probe():
            self.append_log("已有运行或检查进行中")
        self.refresh()

    def reauthenticate(self):
        if messagebox.askyesno(APP_NAME, "将重新登录并只读检查，可能使官方云运动旧会话失效。是否继续？"):
            if not self.engine.submit_probe(reauth=True):
                self.append_log("已有运行或检查进行中")
            self.refresh()

    def show_diagnostics(self):
        win = tk.Toplevel(self.root)
        win.title("脱敏诊断 · 不含账号与令牌")
        content = json.dumps(self.engine.diagnostics(), ensure_ascii=False, indent=2)
        text = tk.Text(win, wrap="word", width=54, height=20)
        text.insert("1.0", content)
        text.configure(state="disabled")
        text.pack(fill="both", expand=True, padx=12, pady=12)
        def copy():
            win.clipboard_clear()
            win.clipboard_append(content)
        ttk.Button(win, text="复制诊断", command=copy).pack(pady=10)

    def _safe(self, func) -> None:
        try:
            func()
        except Exception as exc:
            self.append_log("出错：%s" % exc)

    # ------------------------------------------------------------ 设置
    def show_settings(self) -> None:
        cfg = self.engine.cfg()
        form = config_mod.flatten(cfg)

        win = tk.Toplevel(self.root)
        win.transient(self.root)
        win.grab_set()
        win.title("设置")
        win.geometry("420x520")
        canvas = tk.Canvas(win, background="#f4f7fb", highlightthickness=0)
        scroll = ttk.Scrollbar(win, orient="vertical", command=canvas.yview)
        inner = ttk.Frame(canvas)
        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        entries = {}
        for key, label in config_mod.FORM_FIELDS:
            ttk.Label(inner, text=label).pack(anchor="w", padx=10, pady=(8, 0))
            entry = ttk.Entry(inner, width=40, show="*" if key == "password" else "")
            entry.insert(0, form.get(key, ""))
            entry.pack(fill="x", padx=10)
            entries[key] = entry

        def save():
            values = {key: entry.get() for key, entry in entries.items()}
            try:
                self.engine.save_cfg(config_mod.apply_form(cfg, values))
            except (OSError, ValueError, RuntimeError) as exc:
                messagebox.showerror(APP_NAME, str(exc), parent=win)
                return
            self.append_log("配置已保存")
            win.destroy()
            self.refresh()

        ttk.Button(inner, text="保存", command=save).pack(pady=14)
        ttk.Button(inner, text="使用说明", command=self.show_doc).pack(pady=(0, 14))

    # ------------------------------------------------------------ 文档
    def show_doc(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("使用文档")
        win.geometry("460x520")
        text = tk.Text(win, wrap="word", font=("", 10))
        text.pack(fill="both", expand=True)
        text.insert("1.0", DOC_TEXT)
        text.tag_configure("important", foreground="#aa2435", font=("Microsoft YaHei", 10, "bold"))
        for number, line in enumerate(DOC_TEXT.splitlines(), 1):
            if line == "【重要提醒】" or line.startswith("1. 千万不要申诉"):
                text.tag_add("important", f"{number}.0", f"{number}.end")
            elif 5 <= number <= 7:
                text.tag_add("important", f"{number}.0", f"{number}.2")
        text.configure(state="disabled")

    def open_log(self) -> None:
        if os.path.exists(self.engine.log_path):
            os.startfile(self.engine.log_path)      # noqa: S606 - 桌面端打开文本日志

    # ------------------------------------------------------------ 更新
    def check_update(self) -> None:
        url = (self.engine.cfg().get("update_url") or "").strip()
        if not url:
            messagebox.showinfo(APP_NAME, "未配置更新地址")
            return
        try:
            with urllib.request.urlopen(url, timeout=10) as response:
                info = json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            messagebox.showerror(APP_NAME, "检查失败：%s" % exc)
            return
        newest = str(info.get("version") or "0")
        if newest > __version__ and info.get("url"):
            if messagebox.askyesno(APP_NAME, "发现新版本 %s，打开下载页？" % newest):
                import webbrowser
                webbrowser.open(info["url"])
        else:
            messagebox.showinfo(APP_NAME, "已是最新（%s）" % __version__)

    # ------------------------------------------------------------ 免责
    def maybe_show_disclaimer(self) -> None:
        path = os.path.join(self.base_dir, ".disclaimer")
        try:
            with open(path) as fh:
                stamp = float(fh.read().strip() or 0)
            if 0 <= time.time() - stamp < 24 * 3600:
                return
        except (OSError, ValueError):
            pass

        win = tk.Toplevel(self.root)
        win.title("flortrace · 使用前请阅读")
        win.geometry("460x520")
        tk.Label(win, text=DISCLAIMER_LEAD, foreground="#aa2435", background="#f4f7fb",
                 wraplength=420, justify="left", font=("Microsoft YaHei", 11, "bold")).pack(fill="x", padx=12, pady=12)
        ttk.Button(win, text="查看使用说明", command=self.show_doc).pack(anchor="w", padx=12)
        text = tk.Text(win, wrap="word", font=("", 10))
        text.pack(fill="both", expand=True)
        text.insert("1.0", DISCLAIMER_TEXT)
        text.configure(state="disabled")

        var = tk.BooleanVar(value=False)
        ttk.Checkbutton(win, text="我已阅读并理解以上说明", variable=var).pack(anchor="w", padx=12)

        def accept():
            if not var.get():
                return
            try:
                with open(path, "w") as fh:
                    fh.write(str(time.time()))
            except OSError:
                messagebox.showerror(APP_NAME, "确认保存失败，请重试。", parent=win)
                return
            win.destroy()

        ttk.Button(win, text="同意", command=accept).pack(anchor="e", padx=12, pady=8)

    # ------------------------------------------------------------ 启动
    def run(self) -> None:
        self.root.mainloop()



def main(base_dir: str = None) -> None:
    base = base_dir or os.path.dirname(os.path.abspath(__file__))
    Panel(base).run()


if __name__ == "__main__":
    main()
