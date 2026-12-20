"""Pick who the pet may talk to on QQ (friends + groups)."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk
from typing import Any, Callable

CARD = "#FFFFFF"
BG = "#EAF4F7"
TEXT = "#1F3B45"
MUTED = "#6B8A94"
ACCENT = "#2B8FA8"


class QQTrustDetail:
    """某个人的「小本子」详情：完整摘要 + 记住的事 + 手动操作。"""

    def __init__(self, app: Any, uid: str) -> None:
        self.app = app
        self.uid = str(uid)
        self.win = tk.Toplevel(app.root)
        self.win.title(f"QQ · {self.uid}")
        self.win.geometry("520x560")
        self.win.minsize(460, 480)
        self.win.configure(bg=BG)
        self._build()

    def _store(self):
        from . import qq_trust

        agent = getattr(self.app, "qq_agent", None)
        store = getattr(agent, "trust", None) if agent is not None else None
        return store or qq_trust.TrustStore()

    def _row(self) -> dict[str, Any]:
        for item in self._store().summary():
            if str(item.get("uid")) == self.uid:
                return item
        return {"uid": self.uid, "score": 0.0, "tier": "陌生", "digest": "", "notes": 0}

    def _build(self) -> None:
        from . import qq_trust

        row = self._row()
        store = self._store()
        head = tk.Frame(self.win, bg=BG)
        head.pack(fill="x", padx=16, pady=(14, 4))
        tk.Label(head, text=row["uid"], bg=BG, fg=TEXT,
                 font=("Microsoft YaHei UI", 14, "bold")).pack(side="left")
        blocked = bool(row.get("blocked"))
        badge = "⛔ 已拉黑" if blocked else f"{row['score']:.0f} 分 · {row['tier']}"
        tk.Label(head, text=badge, bg=BG,
                 fg="#C0504D" if blocked else ACCENT,
                 font=("Microsoft YaHei UI", 11, "bold")).pack(side="right")

        tk.Label(self.win, text="最近聊了什么", bg=BG, fg=MUTED,
                 font=("Microsoft YaHei UI", 10)).pack(anchor="w", padx=16, pady=(10, 2))
        digest = str(row.get("digest") or "").strip() or "还没有整理过（聊完静置 3 分钟会自动生成）。"
        tk.Label(self.win, text=digest, bg=CARD, fg=TEXT, justify="left", anchor="w",
                 wraplength=470, relief="flat", padx=12, pady=10,
                 font=("Microsoft YaHei UI", 11)).pack(fill="x", padx=16)

        tk.Label(self.win, text="它记着的事", bg=BG, fg=MUTED,
                 font=("Microsoft YaHei UI", 10)).pack(anchor="w", padx=16, pady=(12, 2))
        notes = store.notes(self.uid, 20)
        if notes:
            text = tk.Text(self.win, height=6, wrap="word", relief="flat", bg=CARD,
                           fg=TEXT, padx=12, pady=10, font=("Microsoft YaHei UI", 11))
            text.insert("1.0", "\n".join(f"· {n}" for n in notes))
            text.configure(state="disabled")
            text.pack(fill="x", padx=16)
        else:
            tk.Label(self.win, text="（空）", bg=CARD, fg=MUTED, anchor="w",
                     padx=12, pady=10, font=("Microsoft YaHei UI", 11)).pack(fill="x", padx=16)

        tk.Label(self.win, text="说明：分数由聊天内容自动增减；自然下降最低只到 24，"
                                "低于 12 就不再理这个人。", bg=BG, fg=MUTED,
                 wraplength=470, justify="left",
                 font=("Microsoft YaHei UI", 9)).pack(anchor="w", padx=16, pady=(10, 4))

        actions = tk.Frame(self.win, bg=BG)
        actions.pack(fill="x", padx=16, pady=(4, 12))
        ttk.Button(actions, text="调整分数…", command=self._adjust).pack(side="left")
        ttk.Button(actions, text="恢复默认", command=self._reset).pack(side="left", padx=6)
        ttk.Button(actions, text="从名单移除", command=self._forget).pack(side="left")
        ttk.Button(actions, text="关闭", command=self.win.destroy).pack(side="right")

    def _adjust(self) -> None:
        row = self._row()
        value = simpledialog.askfloat(
            "调整信赖度", f"{self.uid} 现在 {row['score']:.1f} 分，改成：",
            initialvalue=float(row["score"]), minvalue=0.0, maxvalue=95.0, parent=self.win,
        )
        if value is None:
            return
        self._store().set_score(self.uid, value)
        self._refresh()

    def _reset(self) -> None:
        self._store().reset(self.uid)
        self._refresh()

    def _forget(self) -> None:
        if not messagebox.askyesno("信赖度", f"把 {self.uid} 从名单里删掉？", parent=self.win):
            return
        self._store().forget(self.uid)
        self.win.destroy()

    def _refresh(self) -> None:
        for child in list(self.win.winfo_children()):
            child.destroy()
        self._build()


class QQTrustDialog:
    """信任值管理：只列**真的跟桌宠聊过**的账号，不给全群名单。"""

    def __init__(self, app: Any) -> None:
        self.app = app
        self.win = tk.Toplevel(app.root)
        self.win.title("QQ · 信赖度")
        self.win.geometry("560x520")
        self.win.minsize(520, 440)
        self.win.configure(bg=BG)
        self.rows: list[dict[str, Any]] = []
        self._build()
        self.reload()

    def _store(self):
        from . import qq_trust

        agent = getattr(self.app, "qq_agent", None)
        store = getattr(agent, "trust", None) if agent is not None else None
        return store or qq_trust.TrustStore()

    def _build(self) -> None:
        tk.Label(self.win, text="信赖度", bg=BG, fg=TEXT,
                 font=("Microsoft YaHei UI", 13, "bold")).pack(anchor="w", padx=16, pady=(12, 0))
        tk.Label(
            self.win,
            text="只列出真的跟它聊过的账号。主人恒为 100；底线以下不再互动；自然下降最低停在 24。",
            bg=BG, fg=MUTED, font=("Microsoft YaHei UI", 10), wraplength=520,
            justify="left",
        ).pack(anchor="w", padx=16, pady=(2, 6))

        self.listbox = tk.Listbox(self.win, relief="flat", bg="#FBFDFE", activestyle="none",
                                  font=("Microsoft YaHei UI", 10))
        scroll = ttk.Scrollbar(self.win, orient="vertical", command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=scroll.set)
        self.listbox.pack(side="left", fill="both", expand=True, padx=(16, 0), pady=(0, 8))
        scroll.pack(side="left", fill="y", pady=(0, 8), padx=(0, 16))

        actions = tk.Frame(self.win, bg=BG)
        actions.pack(fill="x", padx=16, pady=(0, 12))
        ttk.Button(actions, text="刷新", command=self.reload).pack(side="left")
        ttk.Button(actions, text="调整分数…", command=self._adjust).pack(side="left", padx=6)
        ttk.Button(actions, text="恢复默认", command=self._reset).pack(side="left")
        ttk.Button(actions, text="从名单移除", command=self._forget).pack(side="left", padx=6)
        ttk.Button(actions, text="关闭", command=self.win.destroy).pack(side="right")

    def reload(self) -> None:
        self.listbox.delete(0, "end")
        self.rows = self._store().summary()
        if not self.rows:
            self.listbox.insert("end", "还没有人跟它聊过。")
            return
        for row in self.rows:
            mark = "⛔ " if row.get("blocked") else ""
            self.listbox.insert(
                "end",
                f"{mark}{row['uid']}　{row['score']:.1f} 分 · {row['tier']}"
                f"　记得 {row['notes']} 条",
            )

    def _selected(self) -> dict[str, Any] | None:
        sel = self.listbox.curselection()
        if not sel or not self.rows:
            return None
        index = int(sel[0])
        if index >= len(self.rows):
            return None
        return self.rows[index]

    def _adjust(self) -> None:
        row = self._selected()
        if row is None:
            messagebox.showinfo("信赖度", "先选中一个账号。", parent=self.win)
            return
        value = simpledialog.askfloat(
            "调整信赖度", f"{row['uid']} 现在 {row['score']:.1f} 分，改成：",
            initialvalue=float(row["score"]), minvalue=0.0, maxvalue=95.0, parent=self.win,
        )
        if value is None:
            return
        self._store().set_score(row["uid"], value)
        self.reload()

    def _reset(self) -> None:
        row = self._selected()
        if row is None:
            return
        self._store().reset(row["uid"])
        self.reload()

    def _forget(self) -> None:
        row = self._selected()
        if row is None:
            return
        if not messagebox.askyesno("信任度", f"把 {row['uid']} 从名单里删掉？", parent=self.win):
            return
        self._store().forget(row["uid"])
        self.reload()


class QQContactsDialog:
    """A small window: refresh friend/group lists, allow or drop them, say hi."""

    def __init__(self, app: Any) -> None:
        self.app = app
        self.win = tk.Toplevel(app.root)
        self.win.title("QQ · 选择要交流的人 / 群")
        self.win.geometry("760x560")
        self.win.minsize(680, 480)
        self.win.configure(bg=BG)
        self.friends: list[dict[str, Any]] = []
        self.groups: list[dict[str, Any]] = []
        self._queue: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self._build()
        self.win.after(120, self._drain)
        self.refresh()

    def _drain(self) -> None:
        for _ in range(20):
            try:
                callback = self._queue.get_nowait()
            except queue.Empty:
                break
            try:
                callback()
            except Exception:   # noqa: BLE001
                pass
        try:
            if self.win.winfo_exists():
                self.win.after(120, self._drain)
        except tk.TclError:
            pass

    # ---------- ui ----------

    def _build(self) -> None:
        header = tk.Frame(self.win, bg=BG)
        header.pack(fill="x", padx=14, pady=(12, 4))
        self.status = tk.StringVar(value="")
        tk.Label(header, text="谁能找它说话 / 它能主动找谁", bg=BG, fg=TEXT,
                 font=("Microsoft YaHei UI", 13, "bold")).pack(anchor="w")
        tk.Label(header, textvariable=self.status, bg=BG, fg=MUTED,
                 font=("Microsoft YaHei UI", 10), wraplength=700, justify="left").pack(anchor="w", pady=(2, 0))

        lists = tk.Frame(self.win, bg=BG)
        lists.pack(fill="both", expand=True, padx=14, pady=(6, 0))
        lists.grid_columnconfigure(0, weight=1)
        lists.grid_columnconfigure(1, weight=1)
        lists.grid_rowconfigure(0, weight=1)

        self.friend_box, friend_frame = self._list_card(lists, "好友", "选中后点「允许」，它才会接这个人的私聊。")
        friend_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        self.group_box, group_frame = self._list_card(lists, "群", "选中后点「允许」，并把「允许群聊」打开。")
        group_frame.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

        manual = tk.Frame(self.win, bg=BG)
        manual.pack(fill="x", padx=14, pady=(8, 0))
        tk.Label(manual, text="手动加群号", bg=BG, fg=MUTED,
                 font=("Microsoft YaHei UI", 10)).pack(side="left")
        self.group_entry = tk.StringVar()
        ttk.Entry(manual, textvariable=self.group_entry, width=16).pack(side="left", padx=6)
        ttk.Button(manual, text="加进允许群", command=self._add_group_by_number).pack(side="left")
        ttk.Button(manual, text="让它在这个群打个招呼", command=lambda: self._say("group", self.group_entry.get())).pack(side="left", padx=6)

        actions = tk.Frame(self.win, bg=BG)
        actions.pack(fill="x", padx=14, pady=10)
        ttk.Button(actions, text="刷新列表", command=self.refresh).pack(side="left")
        ttk.Button(actions, text="允许选中", command=self._allow_selected).pack(side="left", padx=6)
        ttk.Button(actions, text="取消允许", command=self._deny_selected).pack(side="left")
        ttk.Button(actions, text="主动发一条…", command=self._say_selected).pack(side="left", padx=6)
        ttk.Button(actions, text="关闭", command=self.win.destroy).pack(side="right")

    def _list_card(self, parent: tk.Widget, title: str, hint: str) -> tuple[tk.Listbox, tk.Frame]:
        frame = tk.Frame(parent, bg=CARD, highlightthickness=1, highlightbackground="#D7E7EC")
        tk.Label(frame, text=title, bg=CARD, fg=TEXT,
                 font=("Microsoft YaHei UI", 11, "bold")).pack(anchor="w", padx=10, pady=(8, 0))
        tk.Label(frame, text=hint, bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 9),
                 wraplength=320, justify="left").pack(anchor="w", padx=10)
        box = tk.Listbox(frame, selectmode="extended", relief="flat", bg="#FBFDFE",
                         activestyle="none", font=("Microsoft YaHei UI", 10))
        scroll = ttk.Scrollbar(frame, orient="vertical", command=box.yview)
        box.configure(yscrollcommand=scroll.set)
        box.pack(side="left", fill="both", expand=True, padx=(10, 0), pady=8)
        scroll.pack(side="right", fill="y", pady=8, padx=(0, 6))
        return box, frame

    # ---------- data ----------

    def _agent(self):
        agent = getattr(self.app, "qq_agent", None)
        if agent is None or not getattr(agent, "connected", False):
            return None
        return agent

    def refresh(self) -> None:
        agent = self._agent()
        if agent is None:
            self.status.set("QQ 还没连上 NapCat：先在「QQ 交流」里保存并启动，再来选人。")
            # 刚登录完时连接可能还在建立，稍后自动再试几次。
            self._retries = getattr(self, "_retries", 0) + 1
            if self._retries <= 6:
                try:
                    self.win.after(1500, self.refresh)
                except tk.TclError:
                    pass
            return
        self._retries = 0
        self.status.set("正在取好友 / 群列表…")

        def work() -> None:
            try:
                data = agent.contacts()
            except Exception as exc:   # noqa: BLE001
                message = str(exc)
                self._ui(lambda: self.status.set(f"取列表失败：{message}"))
                return
            self._ui(lambda: self._apply(data))

        threading.Thread(target=work, daemon=True, name="qq-contacts").start()

    def _apply(self, data: dict[str, list[dict[str, Any]]]) -> None:
        self.friends = list(data.get("friends") or [])
        self.groups = list(data.get("groups") or [])
        allowed_users = set(self.app.cfg.get("qq_whitelist") or [])
        allowed_groups = set(self.app.cfg.get("qq_groups") or [])
        self.friend_box.delete(0, "end")
        for item in self.friends:
            mark = "● " if str(item["id"]) in allowed_users else "　"
            self.friend_box.insert("end", f"{mark}{item['name']}（{item['id']}）")
        self.group_box.delete(0, "end")
        for item in self.groups:
            mark = "● " if str(item["id"]) in allowed_groups else "　"
            self.group_box.insert("end", f"{mark}{item['name']}（{item['id']}）")
        self.status.set(
            f"好友 {len(self.friends)} 个 / 群 {len(self.groups)} 个；"
            f"已允许私聊 {len(allowed_users)} 人、组 {len(allowed_groups)} 个。● 表示已允许。"
        )

    def _selected(self, box: tk.Listbox) -> list[str]:
        return [str(i) for i in box.curselection()]

    def _allow_selected(self) -> None:
        cfg = self.app.cfg
        users = [str(x) for x in (cfg.get("qq_whitelist") or [])]
        groups = [str(x) for x in (cfg.get("qq_groups") or [])]
        for index in self._selected(self.friend_box):
            uid = self.friends[int(index)]["id"]
            if uid not in users:
                users.append(uid)
        for index in self._selected(self.group_box):
            gid = self.groups[int(index)]["id"]
            if gid not in groups:
                groups.append(gid)
        if not self._selected(self.friend_box) and not self._selected(self.group_box):
            messagebox.showinfo("QQ", "先选中要允许的好友或群。", parent=self.win)
            return
        cfg.set("qq_whitelist", users)
        cfg.set("qq_groups", groups)
        if groups:
            cfg.set("qq_allow_group", True)
        self._push()
        self._apply({"friends": self.friends, "groups": self.groups})

    def _deny_selected(self) -> None:
        cfg = self.app.cfg
        users = [str(x) for x in (cfg.get("qq_whitelist") or [])]
        groups = [str(x) for x in (cfg.get("qq_groups") or [])]
        for index in self._selected(self.friend_box):
            uid = self.friends[int(index)]["id"]
            users = [u for u in users if u != uid]
        for index in self._selected(self.group_box):
            gid = self.groups[int(index)]["id"]
            groups = [g for g in groups if g != gid]
        cfg.set("qq_whitelist", users)
        cfg.set("qq_groups", groups)
        self._push()
        self._apply({"friends": self.friends, "groups": self.groups})

    def _add_group_by_number(self) -> None:
        number = self.group_entry.get().strip()
        if not number.isdigit():
            messagebox.showinfo("QQ", "群号只能是数字。", parent=self.win)
            return
        groups = [str(x) for x in (self.app.cfg.get("qq_groups") or [])]
        if number not in groups:
            groups.append(number)
        self.app.cfg.set("qq_groups", groups)
        self.app.cfg.set("qq_allow_group", True)
        self._push()
        self._apply({"friends": self.friends, "groups": self.groups})
        self.status.set(f"已允许群 {number}（群聊开关也打开了）。")

    def _say_selected(self) -> None:
        if self._selected(self.friend_box):
            index = int(self._selected(self.friend_box)[0])
            self._say("private", self.friends[index]["id"], self.friends[index]["name"])
        elif self._selected(self.group_box):
            index = int(self._selected(self.group_box)[0])
            self._say("group", self.groups[index]["id"], self.groups[index]["name"])
        else:
            messagebox.showinfo("QQ", "先选中一个好友或群。", parent=self.win)

    def _say(self, kind: str, target: str, label: str = "") -> None:
        agent = self._agent()
        if agent is None:
            messagebox.showinfo("QQ", "QQ 还没连上。", parent=self.win)
            return
        target = str(target or "").strip()
        if not target:
            messagebox.showinfo("QQ", "没有目标。", parent=self.win)
            return
        text = simpledialog.askstring("主动发一条", f"发给 {label or target}：", parent=self.win)
        if not text:
            return
        try:
            sent = agent.send_to(kind, target, text)
        except Exception as exc:   # noqa: BLE001
            messagebox.showerror("QQ", f"发送失败：{exc}", parent=self.win)
            return
        self.status.set("发出去了。" if sent else "没发出去：连接断了？")
        if sent:
            self.app.memory.add_turn("（主动在 QQ 上发起对话）", text)

    def _push(self) -> None:
        try:
            self.app.qq_apply()
        except Exception:
            pass

    def _ui(self, call: Callable[[], None]) -> None:
        self._queue.put(call)
