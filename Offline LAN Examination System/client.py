"""
client.py - Student TCP Client & Secure Examination Portal launcher.

Connects to the Teacher Server over local Wi-Fi or Ethernet using 10-byte
framed UTF-8 JSON packets, receives randomized questions (without answer keys),
enforces kiosk lockdown with 3-strike violation reporting, and submits answers.
"""

from __future__ import annotations

import hashlib
import queue
import socket
import threading
import time
from typing import Any, Dict, Optional
import customtkinter as ctk

from protocol import (
    MSG_ACK,
    MSG_ERROR,
    MSG_QUIZ,
    MSG_REGISTER,
    MSG_SUBMIT,
    MSG_VIOLATION,
    ConnectionClosedError,
    ProtocolError,
    format_duration,
    make_ack,
    make_register,
    recv_message,
    send_message,
)
from student.exam_window import StudentExamView
from student.lockdown import ExamLockdownManager, TeacherExitDialog
from student.registration import StudentRegistrationView
from ui_theme import COLORS, init_ctk_theme


class StudentPortalApp(ctk.CTk):
    """Main Student Portal window managing registration, lobby, lockdown exam, and receipt."""

    def __init__(self) -> None:
        init_ctk_theme()
        super().__init__()

        self.title("SecureExam – Student Examination Portal")
        self.geometry("1080x680")
        self.minsize(960, 620)
        self.configure(fg_color=COLORS["bg_app"])

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._sock: Optional[socket.socket] = None
        self._send_lock = threading.Lock()
        self._recv_thread: Optional[threading.Thread] = None
        self._connected = False
        self._inbox: "queue.Queue[Dict[str, Any]]" = queue.Queue()
        self._after_id: Optional[str] = None

        self._student_name = ""
        self._roll_number = ""
        self._exam_title = "SecureExam Assessment"
        self._passcode_hash = hashlib.sha256(b"TEACHER123").hexdigest()
        self._in_exam = False
        self._submitted = False
        self._quiz_started_mono: Optional[float] = None

        self.lockdown = ExamLockdownManager(
            root=self,
            on_violation=self._handle_local_violation,
            on_teacher_exit_request=self._open_teacher_exit_dialog,
        )

        self.reg_view = StudentRegistrationView(
            self,
            on_register=self._connect_and_register,
            on_disconnect=self._disconnect_from_lobby,
        )
        self.exam_view = StudentExamView(
            self,
            on_answer_change=self._send_progress_sync,
            on_submit_exam=self._send_submission,
            on_teacher_exit=self._open_teacher_exit_dialog,
            on_modal_state=self.lockdown.set_internal_modal_open,
            on_exit_portal=self._clean_exit,
        )

        self.reg_view.grid(row=0, column=0, sticky="nsew")
        self.exam_view.grid(row=0, column=0, sticky="nsew")
        self.reg_view.tkraise()

        self.protocol("WM_DELETE_WINDOW", self._clean_exit)
        self._process_inbox()

    # ------------------------------------------------------------------ #
    # Networking                                                         #
    # ------------------------------------------------------------------ #
    def _connect_and_register(self, name: str, roll_number: str, host: str, port: int) -> None:
        self._close_socket()
        self._student_name = name
        self._roll_number = roll_number
        self._submitted = False

        def worker() -> None:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(6.0)
            try:
                sock.connect((host, port))
                sock.settimeout(1.5)
                send_message(sock, MSG_REGISTER, make_register(name, roll_number), send_lock=self._send_lock)
            except OSError as exc:
                try:
                    sock.close()
                except OSError:
                    pass
                self._inbox.put({"_local": "CONN_ERROR", "message": f"Connection failed ({host}:{port}): {exc}"})
                return

            self._sock = sock
            self._connected = True
            self._recv_loop(sock)

        threading.Thread(target=worker, daemon=True, name="StudentNetClient").start()

    def _recv_loop(self, sock: socket.socket) -> None:
        try:
            while self._connected and self._sock is sock:
                try:
                    msg = recv_message(sock)
                    self._inbox.put(msg)
                except socket.timeout:
                    continue
        except (ConnectionClosedError, ProtocolError, OSError):
            if self._connected and self._sock is sock:
                self._inbox.put({"_local": "DISCONNECTED"})

    def _send_packet(self, msg_type: str, payload: Dict[str, Any]) -> bool:
        sock = self._sock
        if sock is None or not self._connected:
            return False
        try:
            send_message(sock, msg_type, payload, send_lock=self._send_lock)
            return True
        except OSError:
            return False

    def _close_socket(self) -> None:
        self._connected = False
        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def _disconnect_from_lobby(self) -> None:
        self._close_socket()
        self.reg_view.show_form()

    # ------------------------------------------------------------------ #
    # Message Dispatch on UI Main Thread                                 #
    # ------------------------------------------------------------------ #
    def _process_inbox(self) -> None:
        if not self.winfo_exists():
            return

        while True:
            try:
                msg = self._inbox.get_nowait()
            except queue.Empty:
                break

            if "_local" in msg:
                self._handle_local_event(msg)
            else:
                self._handle_server_message(msg)

        self._after_id = self.after(80, self._process_inbox)

    def _handle_local_event(self, msg: Dict[str, Any]) -> None:
        kind = msg["_local"]
        if kind == "CONN_ERROR":
            self._close_socket()
            self.reg_view.set_error(msg.get("message", "Could not connect to Teacher Server."))
        elif kind == "DISCONNECTED":
            self._close_socket()
            if not self._in_exam:
                self.reg_view.show_form()
                self.reg_view.set_error("Disconnected from Teacher Server.")
            elif not self._submitted:
                self.exam_view.show_warning_banner(
                    "⚠ Connection to Teacher Server lost. Ask your instructor to check LAN status or use Teacher Exit (Ctrl+Shift+Q).",
                    critical=True,
                )

    def _handle_server_message(self, msg: Dict[str, Any]) -> None:
        m_type = msg.get("type")
        payload = msg.get("payload", {})

        if m_type == MSG_ERROR:
            err_msg = payload.get("message", "Server rejected request.")
            if not self._in_exam:
                self._close_socket()
                self.reg_view.show_form()
                self.reg_view.set_error(err_msg)
            else:
                self.exam_view.show_warning_banner(f"Server Notice: {err_msg}", critical=True)
            return

        if m_type == MSG_QUIZ:
            self._in_exam = True
            self._submitted = False
            self._quiz_started_mono = time.monotonic()
            self._exam_title = payload.get("exam_title", self._exam_title)
            if payload.get("passcode_hash"):
                self._passcode_hash = payload["passcode_hash"]

            self.exam_view.start_quiz(
                student_name=self._student_name,
                roll_number=self._roll_number,
                exam_title=self._exam_title,
                questions=payload.get("questions", []),
                remaining_seconds=int(payload.get("remaining_seconds", 0)),
                violation_limit=int(payload.get("violation_limit", 3)),
                existing_answers=payload.get("existing_answers") or {},
                existing_reasons=payload.get("existing_reasons") or {},
                existing_violations=int(payload.get("existing_violations", 0)),
            )
            self.exam_view.tkraise()
            self.lockdown.activate()
            return

        if m_type == MSG_ACK:
            action = payload.get("action")
            if action == "REGISTERED":
                self._student_name = payload.get("name", self._student_name)
                self._roll_number = payload.get("roll_number", self._roll_number)
                self._exam_title = payload.get("exam_title", self._exam_title)
                if payload.get("passcode_hash"):
                    self._passcode_hash = payload["passcode_hash"]
                self.reg_view.show_lobby(
                    name=self._student_name,
                    roll=self._roll_number,
                    exam_title=self._exam_title,
                    duration_minutes=int(payload.get("duration_minutes", 15)),
                )

            elif action == "TIME_SYNC":
                if self._in_exam and not self._submitted:
                    self.exam_view.sync_remaining_seconds(int(payload.get("remaining_seconds", 0)))

            elif action == "EXAM_PAUSED":
                if self._in_exam and not self._submitted:
                    self.exam_view.sync_remaining_seconds(int(payload.get("remaining_seconds", 0)))
                    self.exam_view.set_paused(True)

            elif action == "EXAM_RESUMED":
                if self._in_exam and not self._submitted:
                    self.exam_view.sync_remaining_seconds(int(payload.get("remaining_seconds", 0)))
                    self.exam_view.set_paused(False)

            elif action in {"TIME_EXPIRED", "EXAM_ENDED"}:
                if self._in_exam and not self._submitted:
                    reason = "TIME_EXPIRED" if action == "TIME_EXPIRED" else payload.get("reason", "TEACHER_ENDED")
                    self.exam_view.trigger_submit(reason)

            elif action == "VIOLATION_RECORDED":
                v_count = int(payload.get("violations", 0))
                v_limit = int(payload.get("limit", 3))
                self.exam_view.update_violation_badge(v_count, v_limit)
                if payload.get("limit_reached") and not self._submitted:
                    self.exam_view.show_warning_banner(
                        f"⚠ Violation {v_count}/{v_limit} reached! Auto-submitting examination now...",
                        critical=True,
                    )
                    self.exam_view.trigger_submit("VIOLATION_LIMIT")
                else:
                    self.exam_view.show_warning_banner(
                        f"⚠ Security Warning ({v_count}/{v_limit}): {payload.get('detail', 'Policy violation')} — "
                        f"3rd violation triggers automatic submission!",
                        critical=(v_count >= v_limit - 1),
                    )

            elif action == "SUBMIT_CONFIRMED":
                self._submitted = True
                self.lockdown.deactivate()
                self.exam_view.show_submission_receipt(payload)

    # ------------------------------------------------------------------ #
    # Student Exam Actions & Anti-Cheating Callbacks                     #
    # ------------------------------------------------------------------ #
    def _send_progress_sync(self, answers: Dict[str, str], reasons: Dict[str, str]) -> None:
        self._send_packet(MSG_ACK, make_ack("PROGRESS_SYNC", answers=answers, reasons=reasons))

    def _handle_local_violation(self, event_type: str, detail: str) -> None:
        if not self._in_exam or self._submitted:
            return
        # Update local counter immediately; server confirmation ensures authoritative limit enforcement
        next_count = min(self.exam_view.violation_limit, self.exam_view.violation_count + 1)
        self.exam_view.update_violation_badge(next_count, self.exam_view.violation_limit)
        self.exam_view.show_warning_banner(
            f"⚠ Integrity Alert ({next_count}/{self.exam_view.violation_limit}): {detail}",
            critical=(next_count >= self.exam_view.violation_limit - 1),
        )
        sent = self._send_packet(
            MSG_VIOLATION,
            {
                "event_type": event_type,
                "detail": detail,
                "answers": dict(self.exam_view.answers),
                "reasons": dict(self.exam_view.reasons),
            },
        )
        if not sent and next_count >= self.exam_view.violation_limit:
            self.exam_view.trigger_submit("VIOLATION_LIMIT")

    def _send_submission(
        self, answers: Dict[str, str], reasons: Dict[str, str], submission_reason: str
    ) -> None:
        self._submitted = True
        self.lockdown.deactivate()
        sent = self._send_packet(
            MSG_SUBMIT,
            {"answers": answers, "reasons": reasons, "reason": submission_reason},
        )
        if not sent:
            elapsed = int(time.monotonic() - self._quiz_started_mono) if self._quiz_started_mono else 0
            # Fallback local receipt if socket disconnected right as submission occurred
            self.exam_view.show_submission_receipt(
                {
                    "name": self._student_name,
                    "roll_number": self._roll_number,
                    "total_questions": len(self.exam_view.questions),
                    "attempted": len(answers),
                    "unattempted": max(0, len(self.exam_view.questions) - len(answers)),
                    "violations": self.exam_view.violation_count,
                    "submission_reason": submission_reason,
                    "submitted_at": "Offline / Disconnected",
                    "duration_used_seconds": elapsed,
                    "duration_formatted": format_duration(elapsed),
                    "show_score": False,
                }
            )

    def _open_teacher_exit_dialog(self) -> None:
        self.lockdown.set_internal_modal_open(True)

        def verify(code: str) -> bool:
            return hashlib.sha256(code.encode("utf-8")).hexdigest() == self._passcode_hash

        TeacherExitDialog(
            self,
            on_verify=verify,
            on_unlock_success=self._clean_exit,
            on_close_modal=lambda: self.lockdown.set_internal_modal_open(False),
        )

    def _clean_exit(self) -> None:
        if self._in_exam and not self._submitted and self.lockdown.active:
            # Block accidental window close during active exam unless Teacher Exit unlocked it
            return
        self.lockdown.deactivate()
        self._close_socket()
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except Exception:
                pass
        self.destroy()


def main() -> None:
    app = StudentPortalApp()
    app.mainloop()


if __name__ == "__main__":
    main()
