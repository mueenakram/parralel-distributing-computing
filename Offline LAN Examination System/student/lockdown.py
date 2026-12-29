"""
student/lockdown.py - Kiosk lockdown and anti-cheating monitor for SecureExam.

Implements client-side anti-cheating enforcement without making any permanent
modifications to operating system settings:
1. Full-screen topmost kiosk mode with disabled window close button.
2. Focus-out detection (Tkinter <FocusOut> + Win32 foreground window verification).
3. Window-switch violation reporting with external window title capture on Windows.
4. Keyboard and clipboard restrictions (blocks Ctrl+C/V/X/A, Alt+Tab, Alt+F4, F1-F12,
   right-click context menus, and periodically clears clipboard while active).
5. Teacher-authorized exit mechanism (Ctrl+Shift+Q + passcode verification).

OS-LEVEL LIMITATIONS (Documented):
- Standard unprivileged desktop applications on Windows/Linux/macOS cannot block
  kernel-intercepted Secure Attention Sequences (Ctrl+Alt+Del), Win+L, or
  OS-level task-switcher hotkeys without kernel drivers or permanent registry/group
  policy edits. Because SecureExam strictly avoids permanent OS changes, it uses
  non-destructive kiosk enforcement paired with active foreground-window and
  focus-out monitoring so any switch away from the exam window is immediately
  detected, penalized toward the 3-strike limit, and pulled back to focus.
"""

from __future__ import annotations

import ctypes
import os
import sys
import time
from typing import Callable, Optional, Set
import customtkinter as ctk

from ui_theme import COLORS, FONTS


OS_LIMITATIONS_SUMMARY = (
    "OS-Level Limitation Notice: Kernel-reserved shortcuts (Ctrl+Alt+Del, Win+L) "
    "and system task switchers cannot be permanently disabled without altering OS "
    "policies. SecureExam never alters OS settings; instead, any focus loss or "
    "window switch is immediately detected, logged, and reported toward the 3-strike limit."
)


class ExamLockdownManager:
    """Manages non-destructive kiosk lockdown and anti-cheating event hooks."""

    RESTRICTED_KEYS = (
        "<Control-c>",
        "<Control-C>",
        "<Control-v>",
        "<Control-V>",
        "<Control-x>",
        "<Control-X>",
        "<Control-a>",
        "<Control-A>",
        "<Control-Insert>",
        "<Shift-Insert>",
        "<Alt-Tab>",
        "<Alt-F4>",
        "<Alt-Escape>",
        "<Control-Escape>",
        "<Super_L>",
        "<Super_R>",
        "<Print>",
    )

    def __init__(
        self,
        root: ctk.CTk,
        on_violation: Callable[[str, str], None],
        on_teacher_exit_request: Callable[[], None],
    ) -> None:
        self.root = root
        self.on_violation = on_violation
        self.on_teacher_exit_request = on_teacher_exit_request

        self.active = False
        self._internal_modal_open = False
        self._armed = False
        self._activate_ts = 0.0
        self._is_outside_focus = False
        self._outside_since = 0.0
        self._last_violation_ts = 0.0
        self._cooldown_seconds = 3.0
        self._sustained_outside_seconds = 10.0
        self._startup_grace_seconds = 2.0
        self._startup_arm_cap_seconds = 8.0
        self._poll_after_id: Optional[str] = None
        self._clipboard_after_id: Optional[str] = None
        self._focus_check_after_id: Optional[str] = None
        self._bound_sequences: Set[str] = set()
        self._own_pid = os.getpid()

        self._is_windows = sys.platform.startswith("win")
        if self._is_windows:
            self._user32 = ctypes.windll.user32
            self._kernel32 = ctypes.windll.kernel32
        else:
            self._user32 = None
            self._kernel32 = None

    def set_internal_modal_open(self, is_open: bool) -> None:
        """Pause external focus-loss triggers while an in-app modal dialog is shown."""
        self._internal_modal_open = is_open
        if not is_open and self.active:
            self._is_outside_focus = False
            self._reclaim_focus()

    def activate(self) -> None:
        """Enable full-screen kiosk mode, keyboard/clipboard guards, and focus monitoring."""
        if self.active:
            return
        self.active = True
        self._armed = False
        self._activate_ts = time.monotonic()
        self._is_outside_focus = False
        self._outside_since = 0.0
        self._last_violation_ts = 0.0

        self.root.update_idletasks()
        self.root.deiconify()
        self.root.attributes("-fullscreen", True)
        self.root.attributes("-topmost", True)
        self.root.resizable(False, False)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close_attempt)
        self._reclaim_focus()

        # Bind restricted shortcuts
        for seq in self.RESTRICTED_KEYS:
            self.root.bind_all(seq, lambda e, s=seq: self._handle_restricted_key(e, s))
            self._bound_sequences.add(seq)

        for f_idx in range(1, 13):
            seq = f"<F{f_idx}>"
            self.root.bind_all(seq, lambda e, s=seq: self._handle_restricted_key(e, s))
            self._bound_sequences.add(seq)

        # Disable right-click context menus
        self.root.bind_all("<Button-3>", lambda _e: "break")
        self._bound_sequences.add("<Button-3>")

        # Teacher-authorized exit shortcut: Ctrl+Shift+Q
        for seq in ("<Control-Shift-Q>", "<Control-Shift-q>"):
            self.root.bind_all(seq, self._handle_teacher_shortcut)
            self._bound_sequences.add(seq)

        # Focus-out detection
        self.root.bind("<FocusOut>", self._on_focus_out)

        self._clear_clipboard_loop()
        self._poll_after_id = self.root.after(700, self._poll_foreground_window)

    def deactivate(self) -> None:
        """Cleanly restore normal window behavior without touching OS settings."""
        if not self.active:
            return
        self.active = False

        for after_attr in ("_poll_after_id", "_clipboard_after_id", "_focus_check_after_id"):
            after_id = getattr(self, after_attr)
            if after_id is not None:
                try:
                    self.root.after_cancel(after_id)
                except Exception:
                    pass
                setattr(self, after_attr, None)

        for seq in list(self._bound_sequences):
            try:
                self.root.unbind_all(seq)
            except Exception:
                pass
        self._bound_sequences.clear()

        try:
            self.root.unbind("<FocusOut>")
        except Exception:
            pass

        try:
            self.root.attributes("-topmost", False)
            self.root.attributes("-fullscreen", False)
            self.root.resizable(True, True)
        except Exception:
            pass

    def _on_close_attempt(self) -> None:
        if not self.active:
            self.root.destroy()
            return
        self._emit_violation("WINDOW_CLOSE_ATTEMPT", "Attempted to close locked examination window.")

    def _handle_teacher_shortcut(self, _event: object) -> str:
        if self.active:
            self.on_teacher_exit_request()
        return "break"

    def _handle_restricted_key(self, _event: object, seq: str) -> str:
        if not self.active or self._internal_modal_open:
            return "break"

        clean_name = seq.strip("<>")
        if any(k in clean_name.lower() for k in ("-c", "-v", "-x", "insert")):
            self._emit_violation("CLIPBOARD_ATTEMPT", f"Blocked restricted clipboard shortcut ({clean_name}).")
        else:
            self._emit_violation("RESTRICTED_KEY", f"Blocked restricted system shortcut ({clean_name}).")
        return "break"

    def _is_own_foreground(self) -> tuple[bool, str]:
        """Return (is_own_app_in_foreground, external_window_title)."""
        if self._is_windows and self._user32 is not None:
            fg_hwnd = self._user32.GetForegroundWindow()
            if fg_hwnd:
                pid = ctypes.c_ulong()
                self._user32.GetWindowThreadProcessId(fg_hwnd, ctypes.byref(pid))
                if pid.value == self._own_pid:
                    return True, ""
                return False, self._get_window_title(fg_hwnd)
            return False, ""
        return (self.root.focus_get() is not None), ""

    def _on_focus_out(self, event: object) -> None:
        if not self.active or self._internal_modal_open or not self._armed:
            return
        if getattr(event, "widget", None) is not self.root:
            return
        # Debounce briefly so clicking internal widgets never triggers a false violation
        if self._focus_check_after_id is not None:
            try:
                self.root.after_cancel(self._focus_check_after_id)
            except Exception:
                pass
        self._focus_check_after_id = self.root.after(260, self._verify_focus_loss)

    def _verify_focus_loss(self) -> None:
        self._focus_check_after_id = None
        if not self.active or self._internal_modal_open or not self._armed:
            return

        is_own, title = self._is_own_foreground()
        if is_own:
            self._is_outside_focus = False
            return

        detail = (
            f"Window switch / focus lost to: {title}"
            if title
            else "Application focus left the examination window."
        )
        self._handle_outside_focus("WINDOW_SWITCH" if title else "FOCUS_OUT", detail)

    def _poll_foreground_window(self) -> None:
        if not self.active or not self.root.winfo_exists():
            return

        now = time.monotonic()
        if not self._internal_modal_open:
            is_own, title = self._is_own_foreground()

            # Startup arming: wait for fullscreen transition & initial foreground focus
            if not self._armed:
                elapsed = now - self._activate_ts
                if is_own and elapsed >= self._startup_grace_seconds:
                    self._armed = True
                    self._is_outside_focus = False
                elif elapsed >= self._startup_arm_cap_seconds:
                    self._armed = True
                    self._is_outside_focus = False
                elif not is_own:
                    self._reclaim_focus()
            else:
                if is_own:
                    self._is_outside_focus = False
                else:
                    detail = (
                        f"Switched foreground window to: {title}"
                        if title
                        else "External application gained foreground focus."
                    )
                    self._handle_outside_focus("WINDOW_SWITCH", detail)

        self._poll_after_id = self.root.after(600, self._poll_foreground_window)

    def _handle_outside_focus(self, event_type: str, detail: str) -> None:
        """
        Record 1 violation on focus-out transition and escalate only after sustained
        external focus (>=10s), preventing a single switch from burning all 3 strikes.
        """
        now = time.monotonic()
        if not self._is_outside_focus:
            self._is_outside_focus = True
            self._outside_since = now
            self._emit_violation(event_type, detail)
            self._reclaim_focus()
            return

        if now - self._outside_since >= self._sustained_outside_seconds:
            self._outside_since = now
            self._emit_violation(event_type, f"Sustained focus outside exam ({detail})")
            self._reclaim_focus()

    def _get_window_title(self, hwnd: int) -> str:
        if not self._user32:
            return ""
        try:
            length = self._user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return ""
            buf = ctypes.create_unicode_buffer(length + 1)
            self._user32.GetWindowTextW(hwnd, buf, length + 1)
            return buf.value.strip()
        except Exception:
            return ""

    def _reclaim_focus(self) -> None:
        if not self.active or self._internal_modal_open:
            return
        try:
            self.root.lift()
            self.root.attributes("-topmost", True)
            if self._is_windows and self._user32 is not None and self._kernel32 is not None:
                GA_ROOT = 2
                SW_SHOW = 5
                top_hwnd = self._user32.GetAncestor(self.root.winfo_id(), GA_ROOT)
                if top_hwnd:
                    fg_hwnd = self._user32.GetForegroundWindow()
                    fg_tid = self._user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
                    cur_tid = self._kernel32.GetCurrentThreadId()
                    attached = False
                    if fg_tid and fg_tid != cur_tid:
                        attached = bool(self._user32.AttachThreadInput(fg_tid, cur_tid, True))
                    try:
                        self._user32.ShowWindow(top_hwnd, SW_SHOW)
                        self._user32.BringWindowToTop(top_hwnd)
                        self._user32.SetForegroundWindow(top_hwnd)
                    finally:
                        if attached:
                            self._user32.AttachThreadInput(fg_tid, cur_tid, False)
            self.root.focus_force()
        except Exception:
            pass

    def _clear_clipboard_loop(self) -> None:
        if not self.active or not self.root.winfo_exists():
            return
        try:
            self.root.clipboard_clear()
        except Exception:
            pass
        self._clipboard_after_id = self.root.after(2000, self._clear_clipboard_loop)

    def _emit_violation(self, event_type: str, detail: str) -> None:
        now = time.monotonic()
        if now - self._last_violation_ts < self._cooldown_seconds:
            return
        self._last_violation_ts = now
        self.on_violation(event_type, detail)


class TeacherExitDialog(ctk.CTkToplevel):
    """In-app passcode prompt allowing teacher-authorized exit from kiosk mode."""

    def __init__(
        self,
        parent: ctk.CTkBaseClass,
        on_verify: Callable[[str], bool],
        on_unlock_success: Callable[[], None],
        on_close_modal: Callable[[], None],
    ) -> None:
        super().__init__(parent)
        self.on_verify = on_verify
        self.on_unlock_success = on_unlock_success
        self.on_close_modal = on_close_modal

        self.title("Teacher-Authorized Exit")
        self.geometry("440x250")
        self.resizable(False, False)
        self.configure(fg_color=COLORS["bg_card"])
        self.attributes("-topmost", True)
        self.transient(parent)
        self.grab_set()

        self.protocol("WM_DELETE_WINDOW", self._cancel)

        ctk.CTkLabel(
            self,
            text="🔒 Teacher-Authorized Kiosk Exit",
            font=FONTS["section"],
            text_color=COLORS["primary_dark"],
        ).pack(anchor="w", padx=22, pady=(20, 4))

        ctk.CTkLabel(
            self,
            text="Enter the Teacher Override Passcode to safely exit lockdown mode.",
            font=FONTS["small"],
            text_color=COLORS["text_secondary"],
            wraplength=390,
            justify="left",
        ).pack(anchor="w", padx=22, pady=(0, 12))

        self.entry_code = ctk.CTkEntry(
            self,
            placeholder_text="Enter Teacher Passcode",
            show="*",
            height=38,
            font=FONTS["mono_bold"],
        )
        self.entry_code.pack(fill="x", padx=22, pady=(0, 8))
        self.entry_code.bind("<Return>", lambda _e: self._submit())
        self.entry_code.focus_set()

        self.lbl_error = ctk.CTkLabel(
            self, text="", font=FONTS["small_bold"], text_color=COLORS["danger"]
        )
        self.lbl_error.pack(anchor="w", padx=22, pady=(0, 8))

        btns = ctk.CTkFrame(self, fg_color="transparent")
        btns.pack(fill="x", padx=22, pady=(4, 18))

        ctk.CTkButton(
            btns,
            text="Unlock & Exit",
            fg_color=COLORS["danger"],
            hover_color=COLORS["danger_hover"],
            font=FONTS["body_bold"],
            height=36,
            command=self._submit,
        ).pack(side="left", expand=True, fill="x", padx=(0, 8))

        ctk.CTkButton(
            btns,
            text="Cancel",
            fg_color=COLORS["neutral"],
            hover_color="#475569",
            font=FONTS["body_bold"],
            height=36,
            command=self._cancel,
        ).pack(side="left", expand=True, fill="x")

    def _submit(self) -> None:
        code = self.entry_code.get().strip()
        if self.on_verify(code):
            self.on_close_modal()
            self.destroy()
            self.on_unlock_success()
        else:
            self.lbl_error.configure(text="Incorrect Teacher Passcode. Please try again.")
            self.entry_code.delete(0, "end")

    def _cancel(self) -> None:
        self.on_close_modal()
        self.destroy()
