#!/usr/bin/env python3.12
"""
Folly Remote — floating toolbar to control the DAKboard CXM display.
Run with: python3.12 folly_remote.py

Config: create folly_remote.conf next to this file with:
  PI_HOST=192.168.5.145
  PI_USER=dakboard
  PI_PASS=your_password_here
  CONTROL=/home/dakboard/cxm-native/cxm-control.sh
"""

import tkinter as tk
from tkinter import font as tkfont
import threading
import subprocess
import queue
import time
import os

# ── Config (loaded from folly_remote.conf) ───────────────────────────────────
def _load_config():
    cfg = {
        "PI_HOST":  "192.168.5.145",
        "PI_USER":  "dakboard",
        "PI_PASS":  "",
        "CONTROL":  "/home/dakboard/cxm-native/cxm-control.sh",
    }
    conf_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "folly_remote.conf")
    if os.path.exists(conf_path):
        with open(conf_path) as f:
            for line in f:
                line = line.strip()
                if "=" in line and not line.startswith("#"):
                    k, _, v = line.partition("=")
                    cfg[k.strip()] = v.strip()
    return cfg

_cfg     = _load_config()
PI_HOST  = _cfg["PI_HOST"]
PI_USER  = _cfg["PI_USER"]
PI_PASS  = _cfg["PI_PASS"]
CONTROL  = _cfg["CONTROL"]

TABS = ["Priority A", "Priority B", "Priority C", "Unprioritized", "Tasks"]

# ── Colors ───────────────────────────────────────────────────────────────────
BG        = "#0d0f18"
BG_HDR    = "#13151f"
BORDER    = "#252840"
ACTIVE    = "#6366f1"
ACTIVE_FG = "#ffffff"
IDLE_FG   = "#64748b"
BTN_HVR   = "#1a1d2e"
SEARCH_BG = "#1a1d2e"
SEARCH_FG = "#e2e8f0"
OK_COLOR  = "#22c55e"
ERR_COLOR = "#ef4444"
PENDING   = "#f59e0b"

# ── SSH helper ───────────────────────────────────────────────────────────────
_result_q = queue.Queue()

def ssh_run(cmd_args, callback=None):
    """Run a command on the Pi via sshpass in a background thread."""
    def _run():
        try:
            full = [
                "sshpass", f"-p{PI_PASS}",
                "ssh", "-o", "StrictHostKeyChecking=no",
                "-o", "ConnectTimeout=5",
                f"{PI_USER}@{PI_HOST}",
            ] + cmd_args
            r = subprocess.run(full, capture_output=True, text=True, timeout=8)
            result = r.stdout.strip() or r.stderr.strip() or "ok"
            _result_q.put(("ok", result))
            if callback:
                callback(True, result)
        except subprocess.TimeoutExpired:
            _result_q.put(("err", "timeout"))
            if callback:
                callback(False, "timeout")
        except Exception as e:
            _result_q.put(("err", str(e)))
            if callback:
                callback(False, str(e))
    threading.Thread(target=_run, daemon=True).start()

def pi_cmd(*args, callback=None):
    ssh_run([CONTROL] + list(args), callback=callback)

# ── App ───────────────────────────────────────────────────────────────────────
class FollyRemote:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Folly Remote")
        self.root.configure(bg=BG)
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.96)
        self.root.overrideredirect(False)

        # Position: top-right corner with small margin
        self.root.update_idletasks()
        sw = self.root.winfo_screenwidth()
        self.root.geometry(f"+{sw - 680}+4")

        self._current_tab = 0
        self._tab_btns = []
        self._drag_x = 0
        self._drag_y = 0

        self._build_ui()
        self._poll_queue()

        # Check connection on startup
        self.set_status("connecting…", PENDING)
        pi_cmd("status", callback=lambda ok, msg: self.root.after(
            0, lambda: self.set_status("connected" if ok else f"error: {msg}",
                                       OK_COLOR if ok else ERR_COLOR)
        ))

    # ── UI build ─────────────────────────────────────────────────────────────
    def _build_ui(self):
        root = self.root

        # Drag handle — click title to drag
        title_bar = tk.Frame(root, bg=BG_HDR, height=28)
        title_bar.pack(fill="x")
        title_bar.pack_propagate(False)

        tk.Label(
            title_bar, text="⚡ Folly Remote", bg=BG_HDR,
            fg=ACTIVE, font=("Segoe UI", 9, "bold"), anchor="w", padx=10
        ).pack(side="left", fill="y")

        self.lbl_status = tk.Label(
            title_bar, text="…", bg=BG_HDR,
            fg=IDLE_FG, font=("Segoe UI", 8), anchor="e", padx=10
        )
        self.lbl_status.pack(side="right", fill="y")

        # Close button
        btn_close = tk.Label(
            title_bar, text="✕", bg=BG_HDR, fg=IDLE_FG,
            font=("Segoe UI", 9), padx=8, cursor="hand2"
        )
        btn_close.pack(side="right", fill="y")
        btn_close.bind("<Button-1>", lambda e: root.destroy())
        btn_close.bind("<Enter>", lambda e: btn_close.config(fg="#ef4444"))
        btn_close.bind("<Leave>", lambda e: btn_close.config(fg=IDLE_FG))

        # Drag behaviour on title bar
        title_bar.bind("<ButtonPress-1>",   self._on_drag_start)
        title_bar.bind("<B1-Motion>",        self._on_drag)

        # Tab buttons row
        tab_frame = tk.Frame(root, bg=BG, pady=5)
        tab_frame.pack(fill="x", padx=8)

        for i, name in enumerate(TABS):
            short = name.replace("Priority ", "Pri ").replace("Unprioritized", "Unprio")
            btn = tk.Label(
                tab_frame, text=short, bg=BG, fg=IDLE_FG,
                font=("Segoe UI", 8, "bold"), padx=9, pady=5,
                cursor="hand2", relief="flat"
            )
            btn.grid(row=0, column=i, padx=2)
            btn.bind("<Button-1>",  lambda e, idx=i: self._on_tab(idx))
            btn.bind("<Enter>",     lambda e, b=btn, idx=i: b.config(
                bg=BTN_HVR if idx != self._current_tab else ACTIVE))
            btn.bind("<Leave>",     lambda e, b=btn, idx=i: b.config(
                bg=BG if idx != self._current_tab else ACTIVE))
            self._tab_btns.append(btn)

        self._highlight_tab(0)

        # Divider
        tk.Frame(root, bg=BORDER, height=1).pack(fill="x", padx=0)

        # Search row
        search_frame = tk.Frame(root, bg=BG, pady=6)
        search_frame.pack(fill="x", padx=8)

        tk.Label(
            search_frame, text="Search:", bg=BG, fg=IDLE_FG,
            font=("Segoe UI", 8)
        ).pack(side="left", padx=(0, 4))

        self.search_var = tk.StringVar()
        self.search_entry = tk.Entry(
            search_frame, textvariable=self.search_var,
            bg=SEARCH_BG, fg=SEARCH_FG, insertbackground=SEARCH_FG,
            relief="flat", font=("Segoe UI", 9), width=24,
            highlightthickness=1, highlightcolor=ACTIVE,
            highlightbackground=BORDER
        )
        self.search_entry.pack(side="left", ipady=3)
        self.search_entry.bind("<Return>",  self._on_search_enter)
        self.search_entry.bind("<Escape>",  self._on_search_clear)

        # Clear button
        btn_clr = tk.Label(
            search_frame, text="✕", bg=BG, fg=IDLE_FG,
            font=("Segoe UI", 9), padx=6, cursor="hand2"
        )
        btn_clr.pack(side="left")
        btn_clr.bind("<Button-1>", self._on_search_clear)

        # Raise / Refresh buttons
        btn_raise = tk.Label(
            search_frame, text="▲ Raise", bg=BG, fg=IDLE_FG,
            font=("Segoe UI", 8), padx=7, pady=4, cursor="hand2"
        )
        btn_raise.pack(side="right", padx=(4, 0))
        btn_raise.bind("<Button-1>", lambda e: self._send("raise"))
        btn_raise.bind("<Enter>",    lambda e: btn_raise.config(fg=ACTIVE_FG))
        btn_raise.bind("<Leave>",    lambda e: btn_raise.config(fg=IDLE_FG))

        # Keep-on-top toggle
        self.ontop_var = tk.BooleanVar(value=True)
        chk = tk.Checkbutton(
            search_frame, text="On Top", variable=self.ontop_var,
            command=self._toggle_ontop,
            bg=BG, fg=IDLE_FG, activebackground=BG, activeforeground=ACTIVE_FG,
            selectcolor=SEARCH_BG, font=("Segoe UI", 8),
            relief="flat", borderwidth=0, cursor="hand2"
        )
        chk.pack(side="right", padx=(4, 0))

    # ── Drag ─────────────────────────────────────────────────────────────────
    def _on_drag_start(self, event):
        self._drag_x = event.x_root - self.root.winfo_x()
        self._drag_y = event.y_root - self.root.winfo_y()

    def _on_drag(self, event):
        x = event.x_root - self._drag_x
        y = event.y_root - self._drag_y
        self.root.geometry(f"+{x}+{y}")

    # ── Actions ───────────────────────────────────────────────────────────────
    def _on_tab(self, idx):
        self._current_tab = idx
        self._highlight_tab(idx)
        self.set_status(f"switching to {TABS[idx]}…", PENDING)
        pi_cmd("tab", str(idx), callback=lambda ok, msg: self.root.after(
            0, lambda: self.set_status(
                f"{TABS[idx]}" if ok else f"error: {msg}",
                OK_COLOR if ok else ERR_COLOR
            )
        ))

    def _on_search_enter(self, event=None):
        q = self.search_var.get().strip()
        if q:
            self.set_status(f"searching '{q}'…", PENDING)
            pi_cmd("search", q, callback=lambda ok, msg: self.root.after(
                0, lambda: self.set_status(
                    f"search: {q}" if ok else f"error: {msg}",
                    OK_COLOR if ok else ERR_COLOR
                )
            ))
        else:
            self._on_search_clear()

    def _on_search_clear(self, event=None):
        self.search_var.set("")
        self.set_status("clearing search…", PENDING)
        pi_cmd("clear", callback=lambda ok, msg: self.root.after(
            0, lambda: self.set_status(
                "search cleared" if ok else f"error: {msg}",
                OK_COLOR if ok else ERR_COLOR
            )
        ))

    def _send(self, cmd, *args):
        self.set_status(f"{cmd}…", PENDING)
        pi_cmd(cmd, *args, callback=lambda ok, msg: self.root.after(
            0, lambda: self.set_status(
                "ok" if ok else f"error: {msg}",
                OK_COLOR if ok else ERR_COLOR
            )
        ))

    def _toggle_ontop(self):
        self.root.attributes("-topmost", self.ontop_var.get())

    # ── UI helpers ────────────────────────────────────────────────────────────
    def _highlight_tab(self, active_idx):
        for i, btn in enumerate(self._tab_btns):
            if i == active_idx:
                btn.config(bg=ACTIVE, fg=ACTIVE_FG)
            else:
                btn.config(bg=BG, fg=IDLE_FG)

    def set_status(self, text, color=IDLE_FG):
        self.lbl_status.config(text=text, fg=color)

    def _poll_queue(self):
        """Drain the result queue (not used directly, callbacks handle updates)."""
        try:
            while True:
                _result_q.get_nowait()
        except queue.Empty:
            pass
        self.root.after(500, self._poll_queue)

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    FollyRemote().run()
