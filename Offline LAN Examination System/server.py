"""
server.py - Multi-threaded TCP Examination Server & Teacher Dashboard launcher.

Runs a thread-safe TCP server supporting 30+ concurrent LAN student clients
using 10-byte zero-padded JSON message framing. Never transmits answer keys to
student clients, enforces single-session registration and server-authoritative
timing, grades submissions automatically, and launches the Teacher Dashboard GUI.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import socket
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from grading import GradeRecord, compute_cohort_statistics, format_duration, grade_submission
from protocol import (
    DEFAULT_PORT,
    MSG_ACK,
    MSG_ERROR,
    MSG_QUIZ,
    MSG_REGISTER,
    MSG_SUBMIT,
    MSG_VIOLATION,
    ConnectionClosedError,
    ProtocolError,
    get_local_lan_ip,
    make_ack,
    make_error,
    recv_message,
    send_message,
)
from question_manager import QuestionManager, ValidationIssue, ValidationReport


@dataclass
class StudentSession:
    """Server-side authoritative state for a single registered student."""

    roll_number: str
    name: str
    ip_address: str
    port: int
    sock: Optional[socket.socket]
    send_lock: threading.Lock = field(default_factory=threading.Lock)
    status: str = "WAITING"  # WAITING, IN PROGRESS, PAUSED, SUBMITTED, VIOLATION_LIMIT, DISCONNECTED
    connected_at: str = field(default_factory=lambda: datetime.now().strftime("%H:%M:%S"))
    last_seen: str = field(default_factory=lambda: datetime.now().strftime("%H:%M:%S"))
    violations: int = 0
    violation_events: List[Dict[str, Any]] = field(default_factory=list)
    client_questions: List[Dict[str, Any]] = field(default_factory=list)
    server_answer_key: Dict[str, str] = field(default_factory=dict)
    question_marks: Dict[str, float] = field(default_factory=dict)
    latest_answers: Dict[str, str] = field(default_factory=dict)
    latest_reasons: Dict[str, str] = field(default_factory=dict)
    connection_locked: bool = False
    started_mono: Optional[float] = None


class SecureExamServer:
    """Thread-safe TCP server orchestrating SecureExam LAN examinations."""

    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = DEFAULT_PORT,
        max_clients: int = 100,
    ) -> None:
        self.host = host
        self.port = port
        self.lan_ip = get_local_lan_ip()
        self.max_clients = max_clients

        self._lock = threading.RLock()
        self._running = False
        self._server_sock: Optional[socket.socket] = None
        self._accept_thread: Optional[threading.Thread] = None
        self._timer_thread: Optional[threading.Thread] = None

        self.question_manager = QuestionManager()
        self.exam_title = "CSC-334 Parallel & Distributed Computing Quiz"
        self.exam_state = "IDLE"  # IDLE, READY, RUNNING, PAUSED, ENDED
        self.duration_minutes = 15
        self.remaining_seconds = 15 * 60
        self.violation_limit = 3
        self.pass_percentage = 50.0
        self.teacher_exit_passcode = "TEACHER123"
        self.show_score_to_student = True

        self._last_tick_mono: Optional[float] = None
        self._last_sync_broadcast_mono: float = 0.0
        self._session_gen: int = 0

        self.students: Dict[str, StudentSession] = {}
        self.grade_records: Dict[str, GradeRecord] = {}
        self.global_violation_log: List[Dict[str, Any]] = []
        self._activity_logs: List[str] = []

    # ------------------------------------------------------------------ #
    # Lifecycle                                                          #
    # ------------------------------------------------------------------ #
    def start(self) -> None:
        """Bind TCP socket and start listener + authoritative timer threads."""
        with self._lock:
            if self._running:
                return
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            if sys.platform.startswith("win") and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((self.host, self.port))
            sock.listen(64)
            sock.settimeout(1.0)
            self._server_sock = sock
            self._running = True

            self._accept_thread = threading.Thread(target=self._accept_loop, daemon=True, name="AcceptLoop")
            self._timer_thread = threading.Thread(target=self._timer_loop, daemon=True, name="TimerLoop")
            self._accept_thread.start()
            self._timer_thread.start()
            self._append_log(f"TCP Server started on {self.lan_ip}:{self.port} (backlog 64, max {self.max_clients} clients)")

    def stop(self) -> None:
        """Gracefully close all student sockets and stop background threads."""
        sockets_to_close: List[socket.socket] = []
        with self._lock:
            if not self._running:
                return
            self._running = False
            if self._server_sock is not None:
                sockets_to_close.append(self._server_sock)
                self._server_sock = None
            for session in self.students.values():
                if session.sock is not None:
                    sockets_to_close.append(session.sock)
                    session.sock = None

        for s in sockets_to_close:
            try:
                s.close()
            except OSError:
                pass

    def _append_log(self, text: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        self._activity_logs.append(f"[{stamp}] {text}")
        if len(self._activity_logs) > 200:
            self._activity_logs = self._activity_logs[-200:]

    def _passcode_hash(self) -> str:
        return hashlib.sha256(self.teacher_exit_passcode.encode("utf-8")).hexdigest()

    # ------------------------------------------------------------------ #
    # Teacher Configuration & Exam Control                               #
    # ------------------------------------------------------------------ #
    def load_question_bank(self, filepath: str, max_questions: int = 15) -> Tuple[bool, ValidationReport]:
        with self._lock:
            if self.exam_state in {"RUNNING", "PAUSED"}:
                blocked = ValidationReport(
                    filepath=filepath,
                    is_valid=False,
                    total_rows=0,
                    valid_count=0,
                    issues=[
                        ValidationIssue(
                            0,
                            "Exam State",
                            "Cannot change or reload question bank while examination is RUNNING or PAUSED.",
                        )
                    ],
                )
                return False, blocked
            report = self.question_manager.load_document(filepath, max_questions=max_questions)
            if report.is_valid:
                if self.exam_state == "IDLE":
                    self.exam_state = "READY"
                mode_label = "Auto-generated" if report.source_mode == "auto_generated" else "Validated"
                self._append_log(
                    f"{mode_label} {report.valid_count} MCQs ({report.total_marks:g} marks) from {os.path.basename(filepath)}"
                )
            else:
                self._append_log(f"Question bank load/generation failed ({len(report.issues)} issue(s)).")
            return report.is_valid, report

    def remove_question(self, question_id: str) -> Tuple[bool, Optional[ValidationReport]]:
        with self._lock:
            if self.exam_state in {"RUNNING", "PAUSED"}:
                return False, self.question_manager.last_report
            removed = self.question_manager.remove_question(question_id)
            if self.question_manager.question_count == 0 and self.exam_state == "READY":
                self.exam_state = "IDLE"
            if removed:
                self._append_log(f"Removed question {question_id} from active bank.")
            return removed, self.question_manager.last_report

    def export_active_question_bank(self, filepath: str) -> str:
        with self._lock:
            saved = self.question_manager.export_questions_to_excel(filepath)
            self._append_log(f"Exported generated question bank to {os.path.basename(saved)}")
            return saved

    def set_exam_title(self, title: str) -> None:
        with self._lock:
            self.exam_title = title.strip()
            self._append_log(f"Exam title updated: {self.exam_title}")

    def set_duration_minutes(self, minutes: int) -> Tuple[bool, str]:
        with self._lock:
            if self.exam_state in {"RUNNING", "PAUSED"}:
                return False, "Cannot change duration while an examination is in progress."
            self.duration_minutes = int(minutes)
            self.remaining_seconds = self.duration_minutes * 60
            self._append_log(f"Exam duration set to {self.duration_minutes} minutes.")
            return True, "Duration updated."

    def update_security_settings(
        self, passcode: str, pass_percentage: float, show_score_to_student: bool
    ) -> None:
        with self._lock:
            self.teacher_exit_passcode = passcode
            self.pass_percentage = pass_percentage
            self.show_score_to_student = show_score_to_student
            self._append_log(f"Updated security settings (Pass >= {pass_percentage:.0f}%).")

    def start_exam(self) -> Tuple[bool, str]:
        dispatches: List[Tuple[socket.socket, threading.Lock, Dict[str, Any]]] = []
        with self._lock:
            if self.question_manager.question_count == 0:
                return False, "Upload and validate an Excel question bank before starting."
            if self.exam_state not in {"IDLE", "READY"}:
                return False, f"Cannot start exam from state '{self.exam_state}'."

            self.exam_state = "RUNNING"
            self.remaining_seconds = self.duration_minutes * 60
            self._last_tick_mono = time.monotonic()
            self._last_sync_broadcast_mono = self._last_tick_mono

            for session in self.students.values():
                if session.sock is not None and session.status == "WAITING":
                    quiz_payload = self._prepare_session_quiz_locked(session)
                    session.status = "IN PROGRESS"
                    session.started_mono = self._last_tick_mono
                    dispatches.append((session.sock, session.send_lock, quiz_payload))

            self._append_log(f"EXAM STARTED ({self.duration_minutes}m) — Dispatched quiz to {len(dispatches)} student(s).")

        for sock, lock, payload in dispatches:
            self._safe_send(sock, lock, MSG_QUIZ, payload)
        return True, "Examination started."

    def pause_exam(self) -> Tuple[bool, str]:
        dispatches: List[Tuple[socket.socket, threading.Lock]] = []
        with self._lock:
            if self.exam_state != "RUNNING":
                return False, "Exam is not currently running."
            self._sync_clock_locked()
            self.exam_state = "PAUSED"
            self._last_tick_mono = None
            rem = self.remaining_seconds
            for session in self.students.values():
                if session.status == "IN PROGRESS":
                    session.status = "PAUSED"
                if session.sock is not None and session.status in {"PAUSED", "WAITING"}:
                    dispatches.append((session.sock, session.send_lock))
            self._append_log(f"EXAM PAUSED with {rem}s remaining.")

        for sock, lock in dispatches:
            self._safe_send(sock, lock, MSG_ACK, make_ack("EXAM_PAUSED", remaining_seconds=rem))
        return True, "Examination paused."

    def resume_exam(self) -> Tuple[bool, str]:
        dispatches: List[Tuple[socket.socket, threading.Lock]] = []
        with self._lock:
            if self.exam_state != "PAUSED":
                return False, "Exam is not paused."
            self.exam_state = "RUNNING"
            self._last_tick_mono = time.monotonic()
            rem = self.remaining_seconds
            for session in self.students.values():
                if session.status == "PAUSED":
                    session.status = "IN PROGRESS"
                if session.sock is not None and session.status == "IN PROGRESS":
                    dispatches.append((session.sock, session.send_lock))
            self._append_log(f"EXAM RESUMED with {rem}s remaining.")

        for sock, lock in dispatches:
            self._safe_send(sock, lock, MSG_ACK, make_ack("EXAM_RESUMED", remaining_seconds=rem))
        return True, "Examination resumed."

    def end_exam(self, reason: str = "TEACHER_ENDED") -> Tuple[bool, str]:
        dispatches: List[Tuple[socket.socket, threading.Lock]] = []
        with self._lock:
            if self.exam_state not in {"RUNNING", "PAUSED"}:
                return False, "No active examination is running."
            self.exam_state = "ENDED"
            self._last_tick_mono = None
            if reason == "TIME_EXPIRED":
                self.remaining_seconds = 0
            for session in self.students.values():
                if session.sock is not None and session.status in {"IN PROGRESS", "PAUSED", "WAITING"}:
                    dispatches.append((session.sock, session.send_lock))
            self._append_log(f"EXAM ENDED ({reason}). Notifying {len(dispatches)} active client(s).")

            action = "TIME_EXPIRED" if reason == "TIME_EXPIRED" else "EXAM_ENDED"
            gen = self._session_gen

        for sock, lock in dispatches:
            self._safe_send(sock, lock, MSG_ACK, make_ack(action, remaining_seconds=0, reason=reason))

        # Allow brief grace window for live clients to push final SUBMIT before server auto-grades stragglers
        threading.Thread(
            target=self._finalize_unsubmitted_after_grace,
            args=(reason, 1.4, gen),
            daemon=True,
        ).start()
        return True, "Examination ended."

    def reset_session(self) -> None:
        sockets: List[socket.socket] = []
        with self._lock:
            self._session_gen += 1
            for session in self.students.values():
                if session.sock is not None:
                    sockets.append(session.sock)
                    session.sock = None
            self.students.clear()
            self.grade_records.clear()
            self.global_violation_log.clear()
            self.remaining_seconds = self.duration_minutes * 60
            self._last_tick_mono = None
            self.exam_state = "READY" if self.question_manager.question_count > 0 else "IDLE"
            self._append_log("Session reset for a new examination run.")

        for s in sockets:
            try:
                s.close()
            except OSError:
                pass

    def force_submit_student(self, roll_number: str, reason: str = "TEACHER_ENDED") -> Tuple[bool, str]:
        with self._lock:
            session = self.students.get(roll_number)
            if not session:
                return False, "Student session not found."
            if roll_number in self.grade_records:
                return False, "Student has already submitted."
            if session.status == "WAITING" or not session.server_answer_key:
                return False, "Student is still waiting in lobby and has not started the exam yet."
            sock = session.sock
            send_lock = session.send_lock

        if sock is not None:
            self._safe_send(sock, send_lock, MSG_ACK, make_ack("EXAM_ENDED", remaining_seconds=0, reason=reason))

        with self._lock:
            session = self.students.get(roll_number)
            if session and roll_number not in self.grade_records:
                rec = self._finalize_student_locked(session, session.latest_answers, reason)
                if session.sock is not None:
                    self._safe_send(
                        session.sock,
                        session.send_lock,
                        MSG_ACK,
                        self._build_submit_receipt_payload(rec),
                    )
                return True, f"Force-submitted {roll_number}."
        return True, f"{roll_number} submitted."

    def reset_student_connection_lock(self, roll_number: str) -> Tuple[bool, str]:
        with self._lock:
            session = self.students.get(roll_number)
            if not session:
                return False, "Student session not found."
            if roll_number in self.grade_records:
                return False, "Student already submitted; cannot reopen completed exam."
            if session.sock is not None:
                try:
                    session.sock.close()
                except OSError:
                    pass
                session.sock = None
            session.status = "DISCONNECTED"
            session.connection_locked = False
            self._append_log(f"Teacher unlocked reconnection for {roll_number}.")
            return True, f"Connection lock cleared for {roll_number}. Student may now reconnect."

    # ------------------------------------------------------------------ #
    # Internal Clock & Finalization                                      #
    # ------------------------------------------------------------------ #
    def _prepare_session_quiz_locked(self, session: StudentSession) -> Dict[str, Any]:
        if not session.client_questions:
            c_questions, ans_key, q_marks = self.question_manager.build_student_quiz()
            session.client_questions = c_questions
            session.server_answer_key = ans_key
            session.question_marks = q_marks
        return {
            "exam_title": self.exam_title,
            "questions": session.client_questions,
            "duration_seconds": self.duration_minutes * 60,
            "remaining_seconds": self.remaining_seconds,
            "violation_limit": self.violation_limit,
            "passcode_hash": self._passcode_hash(),
            "existing_answers": dict(session.latest_answers),
            "existing_reasons": dict(session.latest_reasons),
            "existing_violations": session.violations,
        }

    def _sync_clock_locked(self) -> None:
        if self.exam_state == "RUNNING" and self._last_tick_mono is not None:
            now = time.monotonic()
            elapsed = int(now - self._last_tick_mono)
            if elapsed >= 1:
                self.remaining_seconds = max(0, self.remaining_seconds - elapsed)
                self._last_tick_mono += elapsed

    def _timer_loop(self) -> None:
        while self._running:
            time.sleep(0.5)
            expired = False
            sync_targets: List[Tuple[socket.socket, threading.Lock, int]] = []

            with self._lock:
                if self.exam_state == "RUNNING":
                    self._sync_clock_locked()
                    if self.remaining_seconds <= 0:
                        expired = True
                    else:
                        now = time.monotonic()
                        if now - self._last_sync_broadcast_mono >= 3.0:
                            self._last_sync_broadcast_mono = now
                            rem = self.remaining_seconds
                            for session in self.students.values():
                                if session.sock is not None and session.status == "IN PROGRESS":
                                    sync_targets.append((session.sock, session.send_lock, rem))

            if expired:
                self.end_exam(reason="TIME_EXPIRED")
            elif sync_targets:
                for sock, lock, rem in sync_targets:
                    self._safe_send(sock, lock, MSG_ACK, make_ack("TIME_SYNC", remaining_seconds=rem))

    def _finalize_unsubmitted_after_grace(
        self, reason: str, delay_seconds: float, session_gen: Optional[int] = None
    ) -> None:
        time.sleep(delay_seconds)
        notifications: List[Tuple[socket.socket, threading.Lock, Dict[str, Any]]] = []
        with self._lock:
            if session_gen is not None and session_gen != self._session_gen:
                return
            for roll, session in self.students.items():
                if roll not in self.grade_records:
                    if session.server_answer_key:
                        rec = self._finalize_student_locked(session, session.latest_answers, reason)
                        if session.sock is not None:
                            notifications.append(
                                (session.sock, session.send_lock, self._build_submit_receipt_payload(rec))
                            )
                    else:
                        session.status = "NOT STARTED"

        for sock, lock, payload in notifications:
            self._safe_send(sock, lock, MSG_ACK, payload)

    def _finalize_student_locked(
        self,
        session: StudentSession,
        answers: Dict[str, str],
        reason: str,
        student_reasons: Optional[Dict[str, str]] = None,
    ) -> GradeRecord:
        if session.roll_number in self.grade_records:
            return self.grade_records[session.roll_number]

        used_seconds = 0
        if session.started_mono is not None:
            used_seconds = min(self.duration_minutes * 60, max(0, int(time.monotonic() - session.started_mono)))

        session.latest_answers = dict(answers)
        if student_reasons is not None:
            session.latest_reasons = dict(student_reasons)
        q_lookup = {q["question_id"]: q for q in session.client_questions}

        record = grade_submission(
            roll_number=session.roll_number,
            name=session.name,
            ip_address=session.ip_address,
            server_answer_key=session.server_answer_key,
            question_marks=session.question_marks,
            submitted_answers=answers,
            violations=session.violations,
            submission_reason=reason,
            duration_used_seconds=used_seconds,
            pass_percentage=self.pass_percentage,
            submitted_reasons=session.latest_reasons,
            question_lookup=q_lookup,
        )
        self.grade_records[session.roll_number] = record
        session.status = "VIOLATION_LIMIT" if reason == "VIOLATION_LIMIT" else "SUBMITTED"
        self._append_log(
            f"Graded {session.roll_number} ({session.name}): {record.score}/{record.max_score} "
            f"({record.percentage}%) in {format_duration(used_seconds)} [{reason}]"
        )
        return record

    def _build_submit_receipt_payload(self, rec: GradeRecord) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "action": "SUBMIT_CONFIRMED",
            "roll_number": rec.roll_number,
            "name": rec.name,
            "total_questions": rec.total_questions,
            "attempted": rec.attempted,
            "unattempted": rec.unattempted,
            "violations": rec.violations,
            "submission_reason": rec.submission_reason,
            "submitted_at": rec.submitted_at,
            "duration_used_seconds": rec.duration_used_seconds,
            "duration_formatted": format_duration(rec.duration_used_seconds),
            "show_score": self.show_score_to_student,
        }
        if self.show_score_to_student:
            # Never transmit expected answer key letters to client; expose only correctness + written reason
            safe_breakdown = [
                {
                    "question_id": d.get("question_id", ""),
                    "topic": d.get("topic", "General"),
                    "question": d.get("question", ""),
                    "selected": d.get("selected", "-"),
                    "status": d.get("status", "UNATTEMPTED"),
                    "student_reason": d.get("student_reason", ""),
                }
                for d in rec.question_details
            ]
            payload.update(
                {
                    "correct": rec.correct,
                    "wrong": rec.wrong,
                    "score": rec.score,
                    "max_score": rec.max_score,
                    "percentage": rec.percentage,
                    "result_status": rec.result_status,
                    "question_breakdown": safe_breakdown,
                }
            )
        return payload

    # ------------------------------------------------------------------ #
    # Socket Accept & Client Handler                                     #
    # ------------------------------------------------------------------ #
    def _accept_loop(self) -> None:
        while self._running and self._server_sock is not None:
            try:
                conn, addr = self._server_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break

            t = threading.Thread(
                target=self._handle_client,
                args=(conn, addr),
                daemon=True,
                name=f"Client-{addr[0]}:{addr[1]}",
            )
            t.start()

    def _safe_send(
        self, sock: socket.socket, send_lock: threading.Lock, msg_type: str, payload: Dict[str, Any]
    ) -> bool:
        try:
            send_message(sock, msg_type, payload, send_lock=send_lock)
            return True
        except OSError:
            return False

    def _handle_client(self, conn: socket.socket, addr: Tuple[str, int]) -> None:
        conn.settimeout(2.0)
        send_lock = threading.Lock()
        registered_roll: Optional[str] = None

        try:
            # First message must be REGISTER
            while self._running:
                try:
                    msg = recv_message(conn)
                    break
                except socket.timeout:
                    continue

            if not self._running:
                return

            if msg["type"] != MSG_REGISTER:
                self._safe_send(
                    conn, send_lock, MSG_ERROR, make_error("PROTOCOL_ERROR", "First message must be REGISTER.")
                )
                return

            payload = msg["payload"]
            name = " ".join(str(payload.get("name", "")).strip().split())
            roll = str(payload.get("roll_number", "")).strip().upper()
            if len(name) < 2 or len(roll) < 2:
                self._safe_send(
                    conn,
                    send_lock,
                    MSG_ERROR,
                    make_error("INVALID_CREDENTIALS", "Valid full name and roll number are required."),
                )
                return

            quiz_to_send: Optional[Dict[str, Any]] = None
            paused_after_quiz = False

            with self._lock:
                active_count = sum(1 for s in self.students.values() if s.sock is not None)
                if active_count >= self.max_clients:
                    self._safe_send(
                        conn,
                        send_lock,
                        MSG_ERROR,
                        make_error("SERVER_FULL", "Examination server has reached maximum client capacity."),
                    )
                    return

                if self.exam_state == "ENDED":
                    self._safe_send(
                        conn,
                        send_lock,
                        MSG_ERROR,
                        make_error("EXAM_ENDED", "This examination session has already ended."),
                    )
                    return

                existing = self.students.get(roll)
                if existing is not None:
                    if existing.status in {"SUBMITTED", "VIOLATION_LIMIT"} or roll in self.grade_records:
                        self._safe_send(
                            conn,
                            send_lock,
                            MSG_ERROR,
                            make_error("ALREADY_SUBMITTED", f"Roll number {roll} has already submitted this exam."),
                        )
                        return

                    if existing.sock is not None:
                        self._safe_send(
                            conn,
                            send_lock,
                            MSG_ERROR,
                            make_error(
                                "DUPLICATE_SESSION",
                                f"Single-session violation: {roll} is already active on {existing.ip_address}.",
                            ),
                        )
                        return

                    if existing.connection_locked:
                        self._safe_send(
                            conn,
                            send_lock,
                            MSG_ERROR,
                            make_error(
                                "SESSION_LOCKED",
                                f"Session for {roll} was locked after disconnect. Ask your teacher to reset connection lock.",
                            ),
                        )
                        return

                    # Re-attach approved reconnection preserving prior questions, answers, and violations
                    session = existing
                    session.sock = conn
                    session.send_lock = send_lock
                    session.ip_address = addr[0]
                    session.port = addr[1]
                    session.last_seen = datetime.now().strftime("%H:%M:%S")
                else:
                    session = StudentSession(
                        roll_number=roll,
                        name=name,
                        ip_address=addr[0],
                        port=addr[1],
                        sock=conn,
                        send_lock=send_lock,
                    )
                    self.students[roll] = session

                registered_roll = roll
                ack_payload = make_ack(
                    "REGISTERED",
                    name=session.name,
                    roll_number=session.roll_number,
                    exam_title=self.exam_title,
                    exam_state=self.exam_state,
                    duration_minutes=self.duration_minutes,
                    remaining_seconds=self.remaining_seconds,
                    violation_limit=self.violation_limit,
                    passcode_hash=self._passcode_hash(),
                )
                self._append_log(f"Registered {session.roll_number} ({session.name}) from {addr[0]}:{addr[1]}")

                if self.exam_state in {"RUNNING", "PAUSED"}:
                    quiz_to_send = self._prepare_session_quiz_locked(session)
                    session.status = "IN PROGRESS" if self.exam_state == "RUNNING" else "PAUSED"
                    if session.started_mono is None:
                        session.started_mono = time.monotonic()
                    paused_after_quiz = self.exam_state == "PAUSED"

            if not self._safe_send(conn, send_lock, MSG_ACK, ack_payload):
                return

            if quiz_to_send is not None:
                if not self._safe_send(conn, send_lock, MSG_QUIZ, quiz_to_send):
                    return
                if paused_after_quiz:
                    self._safe_send(
                        conn,
                        send_lock,
                        MSG_ACK,
                        make_ack("EXAM_PAUSED", remaining_seconds=self.remaining_seconds),
                    )

            # Main message processing loop for registered student
            while self._running:
                try:
                    msg = recv_message(conn)
                except socket.timeout:
                    continue

                m_type = msg["type"]
                m_payload = msg["payload"]

                if m_type == MSG_ACK:
                    if m_payload.get("action") == "PROGRESS_SYNC":
                        answers = m_payload.get("answers", {})
                        reasons = m_payload.get("reasons", {})
                        if isinstance(answers, dict):
                            with self._lock:
                                sess = self.students.get(registered_roll)
                                if sess is not None and registered_roll not in self.grade_records:
                                    sess.latest_answers = {str(k): str(v) for k, v in answers.items()}
                                    if isinstance(reasons, dict):
                                        sess.latest_reasons = {str(k): str(v) for k, v in reasons.items()}
                                    sess.last_seen = datetime.now().strftime("%H:%M:%S")

                elif m_type == MSG_VIOLATION:
                    event_type = str(m_payload.get("event_type", "FOCUS_OUT"))
                    detail = str(m_payload.get("detail", "Focus violation detected."))
                    snap_answers = m_payload.get("answers")
                    snap_reasons = m_payload.get("reasons")

                    with self._lock:
                        sess = self.students.get(registered_roll)
                        if sess is None or registered_roll in self.grade_records:
                            continue
                        if isinstance(snap_answers, dict):
                            sess.latest_answers = {str(k): str(v) for k, v in snap_answers.items()}
                        if isinstance(snap_reasons, dict):
                            sess.latest_reasons = {str(k): str(v) for k, v in snap_reasons.items()}

                        sess.violations += 1
                        sess.last_seen = datetime.now().strftime("%H:%M:%S")
                        ts_str = datetime.now().strftime("%H:%M:%S")
                        entry = {
                            "timestamp": ts_str,
                            "roll_number": sess.roll_number,
                            "name": sess.name,
                            "ip_address": sess.ip_address,
                            "count": sess.violations,
                            "event_type": event_type,
                            "detail": detail,
                        }
                        sess.violation_events.append(entry)
                        self.global_violation_log.append(entry)
                        v_count = sess.violations
                        v_limit = self.violation_limit
                        reached = v_count >= v_limit
                        self._append_log(
                            f"VIOLATION #{v_count}/{v_limit} [{sess.roll_number}]: {event_type} — {detail}"
                        )

                    self._safe_send(
                        conn,
                        send_lock,
                        MSG_ACK,
                        make_ack(
                            "VIOLATION_RECORDED",
                            violations=v_count,
                            limit=v_limit,
                            limit_reached=reached,
                            event_type=event_type,
                            detail=detail,
                        ),
                    )

                elif m_type == MSG_SUBMIT:
                    answers = m_payload.get("answers", {})
                    if not isinstance(answers, dict):
                        answers = {}
                    reasons = m_payload.get("reasons", {})
                    if not isinstance(reasons, dict):
                        reasons = {}
                    reason = str(m_payload.get("reason", "MANUAL")).upper()
                    clean_answers = {str(k): str(v) for k, v in answers.items()}
                    clean_reasons = {str(k): str(v).strip() for k, v in reasons.items() if str(v).strip()}

                    with self._lock:
                        sess = self.students.get(registered_roll)
                        if sess is None:
                            continue
                        rec = self._finalize_student_locked(
                            sess, clean_answers, reason, student_reasons=clean_reasons
                        )
                        receipt = self._build_submit_receipt_payload(rec)

                    self._safe_send(conn, send_lock, MSG_ACK, receipt)

        except (ConnectionClosedError, ProtocolError, OSError):
            pass
        finally:
            if registered_roll is not None:
                with self._lock:
                    sess = self.students.get(registered_roll)
                    if sess is not None and sess.sock is conn:
                        sess.sock = None
                        if registered_roll not in self.grade_records:
                            if self.exam_state in {"IDLE", "READY"} and not sess.client_questions:
                                del self.students[registered_roll]
                                self._append_log(f"Disconnected lobby client {registered_roll}.")
                            else:
                                sess.status = "DISCONNECTED"
                                sess.connection_locked = True
                                self._append_log(f"Student {registered_roll} disconnected mid-session.")
            try:
                conn.close()
            except OSError:
                pass

    # ------------------------------------------------------------------ #
    # Read-Only Thread-Safe Snapshots for Teacher GUI                    #
    # ------------------------------------------------------------------ #
    def get_overview_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            self._sync_clock_locked()
            statuses = [s.status for s in self.students.values()]
            records = list(self.grade_records.values())
            stats = compute_cohort_statistics(records)

            return {
                "exam_state": self.exam_state,
                "remaining_seconds": self.remaining_seconds,
                "question_count": self.question_manager.question_count,
                "total_marks": self.question_manager.total_marks,
                "total_students": len(self.students),
                "connected_count": sum(1 for s in self.students.values() if s.sock is not None),
                "waiting_count": statuses.count("WAITING"),
                "in_progress_count": statuses.count("IN PROGRESS"),
                "paused_count": statuses.count("PAUSED"),
                "submitted_count": statuses.count("SUBMITTED"),
                "terminated_count": statuses.count("VIOLATION_LIMIT"),
                "disconnected_count": statuses.count("DISCONNECTED"),
                "graded_count": len(records),
                "average_percentage": stats["average_percentage"],
                "total_violations": sum(s.violations for s in self.students.values()),
                "recent_logs": list(self._activity_logs[-80:]),
            }

    def get_students_snapshot(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = []
            for s in self.students.values():
                rows.append(
                    {
                        "roll_number": s.roll_number,
                        "name": s.name,
                        "ip_address": s.ip_address,
                        "port": s.port,
                        "status": s.status,
                        "answered_count": len(s.latest_answers),
                        "total_questions": len(s.client_questions) or self.question_manager.question_count,
                        "violations": s.violations,
                        "violation_limit": self.violation_limit,
                        "connected": s.sock is not None,
                    }
                )
            return sorted(rows, key=lambda r: r["roll_number"])

    def get_student_detail(self, roll_number: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            s = self.students.get(roll_number)
            if not s:
                return None
            rec = self.grade_records.get(roll_number)
            grade_summary = None
            if rec:
                grade_summary = {
                    "score": rec.score,
                    "max_score": rec.max_score,
                    "percentage": rec.percentage,
                    "result_status": rec.result_status,
                    "correct": rec.correct,
                    "wrong": rec.wrong,
                    "duration_formatted": format_duration(rec.duration_used_seconds),
                    "question_details": list(rec.question_details),
                }
            return {
                "roll_number": s.roll_number,
                "name": s.name,
                "ip_address": s.ip_address,
                "port": s.port,
                "status": s.status,
                "connected_at": s.connected_at,
                "last_seen": s.last_seen,
                "answered_count": len(s.latest_answers),
                "total_questions": len(s.client_questions) or self.question_manager.question_count,
                "has_quiz": bool(s.server_answer_key),
                "violations": s.violations,
                "violation_limit": self.violation_limit,
                "violation_events": list(s.violation_events),
                "grade_summary": grade_summary,
                "latest_answers": dict(s.latest_answers),
                "latest_reasons": dict(s.latest_reasons),
            }

    def get_grade_records(self) -> List[GradeRecord]:
        with self._lock:
            return sorted(self.grade_records.values(), key=lambda r: r.roll_number)

    def get_all_violation_logs(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self.global_violation_log)


def main() -> None:
    parser = argparse.ArgumentParser(description="SecureExam Teacher Server & Admin Dashboard")
    parser.add_argument("--host", default="0.0.0.0", help="Bind IP address (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"TCP port (default: {DEFAULT_PORT})")
    parser.add_argument("--headless", action="store_true", help="Run server without GUI (for automated testing)")
    args = parser.parse_args()

    if getattr(sys, "frozen", False):
        base_dir = os.path.dirname(os.path.abspath(sys.executable))
        bundle_dir = getattr(sys, "_MEIPASS", base_dir)
    else:
        base_dir = os.path.dirname(os.path.abspath(__file__))
        bundle_dir = base_dir

    data_dir = os.path.join(base_dir, "data")
    results_dir = os.path.join(base_dir, "results")
    os.makedirs(data_dir, exist_ok=True)
    os.makedirs(results_dir, exist_ok=True)

    # Copy bundled sample question bank into writable data/ folder next to EXE if missing
    target_sample = os.path.join(data_dir, "questions.xlsx")
    bundled_sample = os.path.join(bundle_dir, "data", "questions.xlsx")
    if not os.path.isfile(target_sample) and os.path.isfile(bundled_sample):
        import shutil

        shutil.copy2(bundled_sample, target_sample)

    server = SecureExamServer(host=args.host, port=args.port)
    try:
        server.start()
    except OSError as exc:
        err_text = (
            f"Could not bind TCP server on {args.host}:{args.port}.\n"
            f"Make sure no other SecureExam server window is already running.\n\nDetails: {exc}"
        )
        print(f"[ERROR] {err_text}", file=sys.stderr)
        if not args.headless:
            import tkinter as tk
            from tkinter import messagebox

            tmp_root = tk.Tk()
            tmp_root.withdraw()
            messagebox.showerror("SecureExam Server Port Busy", err_text)
            tmp_root.destroy()
        sys.exit(1)

    if args.headless:
        sample = os.path.join(base_dir, "data", "questions.xlsx")
        if os.path.isfile(sample):
            server.load_question_bank(sample)
        print(f"SecureExam Server running headless on {server.lan_ip}:{server.port}. Press Ctrl+C to stop.")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            server.stop()
        return

    from teacher.dashboard import TeacherDashboardApp

    app = TeacherDashboardApp(server=server, base_dir=base_dir)
    app.mainloop()
    server.stop()


if __name__ == "__main__":
    main()
