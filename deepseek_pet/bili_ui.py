"""Bilibili read-only console: limits, balance guard and reports."""

from __future__ import annotations

import time
import tkinter as tk
from tkinter import messagebox, ttk
from typing import TYPE_CHECKING

from .bili_guard import BiliGuard
from .bili_runner import BiliRunner

if TYPE_CHECKING:
    from .application import PetApp


def open_bili_window(app: "PetApp") -> None:
    existing = getattr(app, "_bili_window", None)
    if existing is not None:
        try:
            existing.lift()
            return
        except tk.TclError:
            pass

    win = tk.Toplevel(app.root)
    win.title("刷B站 · 只读")
    win.geometry("780x820")
    win.minsize(700, 700)
    win.configure(bg="#F7FBFC")
    app._bili_window = win
    for name, size in (("TkDefaultFont", 11), ("TkTextFont", 11)):
        try:
            import tkinter.font as tkfont
            tkfont.nametofont(name).configure(size=size)
        except tk.TclError:
            pass

    guard = BiliGuard()
    runner = BiliRunner()
    settings = guard.settings
    style = ttk.Style(win)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.configure("TFrame", background="#F7FBFC")
    style.configure("TLabel", background="#F7FBFC", foreground="#334A52",
                    font=("Microsoft YaHei UI", 11))
    style.configure("Head.TLabel", font=("Microsoft YaHei UI", 18, "bold"), foreground="#0D5C6E")
    style.configure("Sub.TLabel", foreground="#6C838C", font=("Microsoft YaHei UI", 10))
    style.configure("Card.TLabelframe", background="#FFFFFF")
    style.configure("Card.TLabelframe.Label", background="#FFFFFF", foreground="#0D5C6E",
                    font=("Microsoft YaHei UI", 11, "bold"))
    style.configure("Accent.TButton", foreground="#FFFFFF", background="#0E8FA8")

    header = ttk.Frame(win)
    header.pack(fill="x", padx=18, pady=(14, 6))
    ttk.Label(header, text="刷B站", style="Head.TLabel").pack(side="left")
    ttk.Label(
        header,
        text="只读 · 不发评论 / 弹幕 / 私信",
        style="Sub.TLabel",
    ).pack(side="left", padx=12)

    status_var = tk.StringVar(value="")
    ttk.Label(win, textvariable=status_var, style="Sub.TLabel").pack(fill="x", padx=20, pady=(0, 8))

    notebook = ttk.Notebook(win)
    notebook.pack(fill="both", expand=True, padx=14, pady=(0, 12))

    settings_tab = ttk.Frame(notebook)
    run_tab = ttk.Frame(notebook)
    notebook.add(settings_tab, text="  设置  ")
    notebook.add(run_tab, text="  刷一轮 / 报告  ")

    values: dict[str, tk.StringVar] = {}

    def entry_row(parent: ttk.Frame, row: int, col: int, label: str, key: str, width: int = 12) -> None:
        box = ttk.Frame(parent)
        box.grid(row=row, column=col, sticky="w", padx=8, pady=6)
        ttk.Label(box, text=label).pack(anchor="w")
        var = tk.StringVar(value=str(settings.get(key, "")))
        values[key] = var
        ttk.Entry(box, textvariable=var, width=width).pack(anchor="w", pady=(3, 0))

    balance = ttk.LabelFrame(settings_tab, text=" 余额保护 ", style="Card.TLabelframe", padding=10)
    balance.pack(fill="x", padx=12, pady=(12, 6))
    entry_row(balance, 0, 0, "最低余额线（元）", "min_balance")
    entry_row(balance, 0, 1, "保留余额（元）", "reserve")
    entry_row(balance, 1, 0, "每日娱乐预算（元）", "daily_budget")
    entry_row(balance, 1, 1, "单次最少可用（元）", "min_run_budget")
    entry_row(balance, 2, 0, "余额最大过期（秒）", "max_balance_age")
    ttk.Label(
        balance,
        text="余额未同步、低于最低线或预算不足时，刷一轮会被拒绝。",
        style="Sub.TLabel",
    ).grid(row=3, column=0, columnspan=2, sticky="w", padx=8, pady=(6, 0))

    limits = ttk.LabelFrame(settings_tab, text=" 刷取限制 ", style="Card.TLabelframe", padding=10)
    limits.pack(fill="x", padx=12, pady=6)
    entry_row(limits, 0, 0, "每日视频上限", "daily_video_limit")
    entry_row(limits, 0, 1, "每轮最多挑", "per_run_limit")
    entry_row(limits, 1, 0, "两次间隔（分钟，0=不冷却）", "cooldown_minutes", 20)

    bottom = ttk.Frame(settings_tab)
    bottom.pack(fill="x", padx=12, pady=(4, 12))
    ttk.Label(bottom, text="评论 / 弹幕 / 私信 / 自动跑固定关闭", style="Sub.TLabel").pack(side="left")

    text_row = ttk.Frame(settings_tab)
    text_row.pack(fill="both", expand=True, padx=12, pady=6)
    kw_box = ttk.LabelFrame(text_row, text=" 关键词（每行一个） ", style="Card.TLabelframe", padding=8)
    kw_box.pack(side="left", fill="both", expand=True, padx=(0, 6))
    keywords = tk.Text(kw_box, height=6, wrap="word", relief="flat", bg="#FFFFFF")
    keywords.pack(fill="both", expand=True)
    keywords.insert("1.0", "\n".join(settings.get("keywords") or []))

    ex_box = ttk.LabelFrame(text_row, text=" 排除词（每行一个） ", style="Card.TLabelframe", padding=8)
    ex_box.pack(side="left", fill="both", expand=True, padx=(6, 0))
    excludes = tk.Text(ex_box, height=6, wrap="word", relief="flat", bg="#FFFFFF")
    excludes.pack(fill="both", expand=True)
    excludes.insert("1.0", "\n".join(settings.get("exclude_words") or []))

    def save() -> None:
        new = dict(guard.settings)
        for key, var in values.items():
            try:
                new[key] = (
                    float(var.get())
                    if key in {"min_balance", "reserve", "daily_budget", "min_run_budget"}
                    else int(var.get())
                )
            except ValueError:
                messagebox.showerror("设置", f"{key} 不是有效数字", parent=win)
                return
        new["keywords"] = [x.strip() for x in keywords.get("1.0", "end").splitlines() if x.strip()]
        new["exclude_words"] = [x.strip() for x in excludes.get("1.0", "end").splitlines() if x.strip()]
        guard.save_settings(new)
        app.bili_guard = BiliGuard()
        refresh_status()
        messagebox.showinfo("刷B站", "已保存。评论、私信、弹幕和自动跑保持关闭。", parent=win)

    ttk.Button(bottom, text="保存", command=save).pack(side="right", padx=(6, 0))

    status_card = ttk.LabelFrame(run_tab, text=" 当前状态 ", style="Card.TLabelframe", padding=12)
    status_card.pack(fill="x", padx=12, pady=(12, 6))
    run_status = tk.StringVar(value="尚未运行")
    balance_label = tk.StringVar(value="")
    budget_label = tk.StringVar(value="")
    ttk.Label(status_card, textvariable=balance_label).pack(anchor="w")
    ttk.Label(status_card, textvariable=budget_label, style="Sub.TLabel").pack(anchor="w", pady=(3, 0))
    ttk.Label(status_card, textvariable=run_status, style="Sub.TLabel").pack(anchor="w", pady=(6, 0))

    actions = ttk.Frame(run_tab)
    actions.pack(fill="x", padx=12, pady=4)
    ttk.Button(actions, text="强制同步余额", command=lambda: (app.refresh_balance(manual=True), win.after(1500, refresh_status))).pack(side="left")
    ttk.Button(actions, text="刷一轮", style="Accent.TButton", command=lambda: start_run()).pack(side="left", padx=8)
    ttk.Button(actions, text="刷新",
               command=lambda: (load_report(), refresh_status(),
                                run_status.set("已刷新"))).pack(side="left")

    report_box = ttk.LabelFrame(run_tab, text=" 今日报告 ", style="Card.TLabelframe", padding=8)
    report_box.pack(fill="both", expand=True, padx=12, pady=(6, 12))
    report_text = tk.Text(report_box, wrap="word", relief="flat", bg="#FFFFFF")
    scroll = ttk.Scrollbar(report_box, orient="vertical", command=report_text.yview)
    report_text.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    report_text.pack(side="left", fill="both", expand=True)

    run_state: dict[str, object] = {"started": 0.0, "accepted": False, "marked": False}

    def refresh_status() -> None:
        status = app.bili_status()
        bal = status.get("balance")
        balance_label.set(f"DSH 余额：{bal:.4f}" if isinstance(bal, (int, float)) else "DSH 余额：未同步")
        budget_label.set(
            f"今日已用 ¥{status.get('today_spent', 0):.2f} · "
            f"余额同步 {status.get('balance_age', 0)} 秒前 · "
            f"{status.get('reason') or '可运行'}"
        )
        status_var.set(f"余额同步：{status.get('balance_age', 0)} 秒前 · 今日已用 ¥{status.get('today_spent', 0):.2f}")

    def load_report() -> None:
        text = runner.read_report()
        report_text.delete("1.0", "end")
        report_text.insert("end", text or "今天还没有报告。")

    def poll_report() -> None:
        text = runner.read_report()
        bvs = runner.report_bvs()
        known = set(guard.usage.get("seen") or [])
        new_bvs = [bv for bv in bvs if bv not in known]
        if new_bvs and not run_state["marked"]:
            guard.mark_result(len(new_bvs), new_bvs)
            app.bili_guard = BiliGuard()
            run_state["marked"] = True
            report_text.delete("1.0", "end")
            report_text.insert("end", text)
            run_status.set(f"完成：本轮新增 {len(new_bvs)} 条")
            refresh_status()
            return
        if run_state["marked"]:
            report_text.delete("1.0", "end")
            report_text.insert("end", text)
            return
        if time.time() - float(run_state["started"]) > 20 * 60:
            run_status.set("等待超时，请查看 duty.log")
            return
        run_status.set("已开始，等待报告…")
        win.after(10000, poll_report)

    def poll_result() -> None:
        result = runner.result()
        if not result:
            win.after(4000, poll_result)
            return
        if not result.get("ok"):
            run_status.set(f"运行失败：{result.get('error') or '未知错误'}")
            return
        inner = result.get("result") or {}
        if inner.get("started") is False:
            run_status.set(f"未启动：{inner.get('error') or '插件拒绝运行'}")
            return
        if not run_state["accepted"]:
            guard.mark_started()
            app.bili_guard = BiliGuard()
            run_state["accepted"] = True
        run_status.set("已开始，等待报告…")
        win.after(10000, poll_report)

    def start_run() -> None:
        status = app.bili_status()
        if not status.get("allowed"):
            messagebox.showwarning("刷B站", str(status.get("reason") or "当前不可运行"), parent=win)
            return
        if not messagebox.askyesno(
            "刷B站",
            "将运行一轮只读刷B站。\n不会评论、发弹幕、发私信或自动关注。\n继续？",
            parent=win,
        ):
            return
        runner.clear_result()
        run_state.update({"started": time.time(), "accepted": False, "marked": False})
        current = guard.settings
        runner.request_run(
            {
                "keywords": current.get("keywords") or [],
                "excludeWords": current.get("exclude_words") or [],
                "perDay": min(5, int(current.get("daily_video_limit") or 5)),
                "manualMax": int(current.get("per_run_limit") or 3),
                "manualCooldownMin": int(current.get("cooldown_minutes", 30)),
                "searchPages": 1,
                "fetchPerRound": 5,
                "reportLevel": "full",
            }
        )
        run_status.set("已提交，等待 DSH 插件开始…")
        win.after(4000, poll_result)
        refresh_status()

    load_report()
    refresh_status()

    def close() -> None:
        app._bili_window = None
        win.destroy()

    win.protocol("WM_DELETE_WINDOW", close)
