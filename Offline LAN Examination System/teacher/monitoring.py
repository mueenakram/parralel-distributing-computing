"""
teacher/monitoring.py - Live Student Monitoring & Individual Inspection UI.

Displays real-time connected students, their roll numbers, IP addresses,
examination statuses, answer progress, violation counters, and provides an
individual student inspection modal with timestamped anti-cheating logs and
teacher control actions.
"""

from __future__ import annotations

from tkinter import messagebox
from typing import Any, Dict, List, Optional
import customtkinter as ctk

from ui_theme import (
    COLORS,
    FONTS,
    create_card,
    create_status_pill,
    update_status_pill,
)


class StudentDetailModal(ctk.CTkToplevel):
    """Modal window for monitoring and managing a single student session."""

    def __init__(self, parent: ctk.CTkBaseClass, server: Any, roll_number: str) -> None:
        super().__init__(parent)
        self.server = server
        self.roll_number = roll_number

        self.title(f"Individual Student Monitor — {roll_number}")
        self.geometry("720x560")
        self.minsize(640, 480)
        self.configure(fg_color=COLORS["bg_app"])
        self.transient(parent)
        self.grab_set()

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        # Header card
        header_card = create_card(self)
        header_card.grid(row=0, column=0, sticky="ew", padx=18, pady=(18, 10))
        header_card.grid_columnconfigure(0, weight=1)

        top_row = ctk.CTkFrame(header_card, fg_color="transparent")
        top_row.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 6))
        top_row.grid_columnconfigure(0, weight=1)

        self.lbl_name = ctk.CTkLabel(
            top_row, text="Student", font=FONTS["title"], text_color=COLORS["text_primary"], anchor="w"
        )
        self.lbl_name.grid(row=0, column=0, sticky="w")

        self.status_pill = create_status_pill(top_row, "WAITING", "WAITING")
        self.status_pill.grid(row=0, column=1, sticky="e")

        self.lbl_meta = ctk.CTkLabel(
            header_card,
            text="",
            font=FONTS["mono"],
            text_color=COLORS["text_secondary"],
            anchor="w",
        )
        self.lbl_meta.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 14))

        # Metrics row
        metrics_frame = ctk.CTkFrame(self, fg_color="transparent")
        metrics_frame.grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 10))
        for col in range(3):
            metrics_frame.grid_columnconfigure(col, weight=1)

        self.card_progress = create_card(metrics_frame)
        self.card_progress.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        ctk.CTkLabel(
            self.card_progress, text="ANSWER PROGRESS", font=FONTS["small_bold"], text_color=COLORS["text_muted"]
        ).pack(anchor="w", padx=14, pady=(10, 2))
        self.lbl_progress = ctk.CTkLabel(
            self.card_progress, text="0 / 0", font=FONTS["title"], text_color=COLORS["primary"]
        )
        self.lbl_progress.pack(anchor="w", padx=14, pady=(0, 10))

        self.card_violations = create_card(metrics_frame)
        self.card_violations.grid(row=0, column=1, sticky="ew", padx=6)
        ctk.CTkLabel(
            self.card_violations, text="VIOLATION COUNT", font=FONTS["small_bold"], text_color=COLORS["text_muted"]
        ).pack(anchor="w", padx=14, pady=(10, 2))
        self.lbl_violations = ctk.CTkLabel(
            self.card_violations, text="0 / 3", font=FONTS["title"], text_color=COLORS["text_primary"]
        )
        self.lbl_violations.pack(anchor="w", padx=14, pady=(0, 10))

        self.card_score = create_card(metrics_frame)
        self.card_score.grid(row=0, column=2, sticky="ew", padx=(6, 0))
        ctk.CTkLabel(
            self.card_score, text="GRADED RESULT", font=FONTS["small_bold"], text_color=COLORS["text_muted"]
        ).pack(anchor="w", padx=14, pady=(10, 2))
        self.lbl_score = ctk.CTkLabel(
            self.card_score, text="Pending", font=FONTS["title"], text_color=COLORS["text_secondary"]
        )
        self.lbl_score.pack(anchor="w", padx=14, pady=(0, 10))

        # Tabbed Inspection Panel: Proctoring Timeline + Student Reasoning
        detail_tabs = ctk.CTkTabview(
            self,
            fg_color=COLORS["bg_card"],
            segmented_button_fg_color=COLORS["bg_blue_tint"],
            segmented_button_selected_color=COLORS["primary"],
            segmented_button_selected_hover_color=COLORS["primary_hover"],
            segmented_button_unselected_color=COLORS["bg_blue_tint"],
            segmented_button_unselected_hover_color=COLORS["bg_blue_soft"],
            text_color=COLORS["text_primary"],
            corner_radius=12,
        )
        detail_tabs.grid(row=2, column=0, sticky="nsew", padx=18, pady=(0, 10))
        tab_logs = detail_tabs.add("Proctoring & Violations")
        tab_reasons = detail_tabs.add("Answers & Reasoning")
        tab_logs.grid_columnconfigure(0, weight=1)
        tab_logs.grid_rowconfigure(0, weight=1)
        tab_reasons.grid_columnconfigure(0, weight=1)
        tab_reasons.grid_rowconfigure(0, weight=1)

        self.log_scroll = ctk.CTkScrollableFrame(
            tab_logs, fg_color=COLORS["bg_subtle"], corner_radius=8
        )
        self.log_scroll.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)
        self.log_scroll.grid_columnconfigure(0, weight=1)

        self.reason_scroll = ctk.CTkScrollableFrame(
            tab_reasons, fg_color=COLORS["bg_subtle"], corner_radius=8
        )
        self.reason_scroll.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)
        self.reason_scroll.grid_columnconfigure(0, weight=1)

        # Action bar
        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.grid(row=3, column=0, sticky="ew", padx=18, pady=(0, 16))

        self.btn_force_submit = ctk.CTkButton(
            actions,
            text="Force Submit Exam",
            fg_color=COLORS["danger"],
            hover_color=COLORS["danger_hover"],
            font=FONTS["body_bold"],
            height=36,
            command=self._force_submit,
        )
        self.btn_force_submit.pack(side="left", padx=(0, 8))

        self.btn_allow_reconnect = ctk.CTkButton(
            actions,
            text="Reset Connection Lock",
            fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"],
            font=FONTS["body_bold"],
            height=36,
            command=self._allow_reconnect,
        )
        self.btn_allow_reconnect.pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            actions,
            text="Close",
            fg_color=COLORS["neutral"],
            hover_color="#475569",
            font=FONTS["body_bold"],
            height=36,
            command=self.destroy,
        ).pack(side="right")

        self._rendered_log_count = -1
        self._rendered_reason_sig: Optional[tuple] = None
        self._after_id: Optional[str] = None
        self._refresh_loop()

    def _force_submit(self) -> None:
        if messagebox.askyesno(
            "Force Submit",
            f"Force submit examination for {self.roll_number} now?",
            parent=self,
        ):
            ok, msg = self.server.force_submit_student(self.roll_number, reason="TEACHER_ENDED")
            if not ok:
                messagebox.showwarning("Action Info", msg, parent=self)
            self._update_details()

    def _allow_reconnect(self) -> None:
        ok, msg = self.server.reset_student_connection_lock(self.roll_number)
        if ok:
            messagebox.showinfo("Session Updated", msg, parent=self)
        else:
            messagebox.showwarning("Cannot Reset", msg, parent=self)
        self._update_details()

    def _update_details(self) -> None:
        detail = self.server.get_student_detail(self.roll_number)
        if not detail:
            self.lbl_name.configure(text=f"{self.roll_number} (Not Found)")
            return

        self.lbl_name.configure(text=f"{detail['name']}  ({detail['roll_number']})")
        self.lbl_meta.configure(
            text=f"IP: {detail['ip_address']}:{detail['port']}   |   Connected At: {detail['connected_at']}   |   Last Seen: {detail['last_seen']}"
        )
        status = detail["status"]
        update_status_pill(self.status_pill, status, status)

        self.lbl_progress.configure(text=f"{detail['answered_count']} / {detail['total_questions']}")

        v_count = detail["violations"]
        v_limit = detail["violation_limit"]
        v_color = (
            COLORS["danger"]
            if v_count >= v_limit
            else COLORS["warning"]
            if v_count > 0
            else COLORS["success"]
        )
        self.lbl_violations.configure(text=f"{v_count} / {v_limit}", text_color=v_color)

        if detail["grade_summary"]:
            gs = detail["grade_summary"]
            self.lbl_score.configure(
                text=f"{gs['score']}/{gs['max_score']} ({gs['percentage']}%) • {gs.get('correct', 0)}✓ {gs.get('wrong', 0)}✗ • {gs.get('duration_formatted', '')}",
                text_color=COLORS["success"] if gs["result_status"] == "PASS" else COLORS["danger"],
            )
        else:
            self.lbl_score.configure(text="In Progress", text_color=COLORS["text_secondary"])

        self._render_student_reasoning(detail)

        can_force = status in {"IN PROGRESS", "PAUSED", "DISCONNECTED"} and detail.get("has_quiz", False)
        self.btn_force_submit.configure(state="normal" if can_force else "disabled")
        self.btn_allow_reconnect.configure(
            state="normal" if status in {"IN PROGRESS", "PAUSED", "DISCONNECTED"} else "disabled"
        )

        events = detail["violation_events"]
        if len(events) != self._rendered_log_count:
            self._rendered_log_count = len(events)
            for child in self.log_scroll.winfo_children():
                child.destroy()

            if not events:
                ctk.CTkLabel(
                    self.log_scroll,
                    text="No anti-cheating violations recorded for this student.",
                    font=FONTS["body"],
                    text_color=COLORS["text_muted"],
                ).grid(row=0, column=0, padx=12, pady=18)
            else:
                for idx, ev in enumerate(reversed(events)):
                    item = ctk.CTkFrame(
                        self.log_scroll,
                        fg_color=COLORS["bg_card"],
                        border_color=COLORS["border"],
                        border_width=1,
                        corner_radius=8,
                    )
                    item.grid(row=idx, column=0, sticky="ew", padx=6, pady=4)
                    item.grid_columnconfigure(1, weight=1)

                    badge_bg = COLORS["danger_bg"] if ev["count"] >= v_limit else COLORS["warning_bg"]
                    badge_fg = COLORS["danger_text"] if ev["count"] >= v_limit else COLORS["warning_text"]
                    ctk.CTkLabel(
                        item,
                        text=f" #{ev['count']}  {ev['event_type']} ",
                        fg_color=badge_bg,
                        text_color=badge_fg,
                        corner_radius=6,
                        font=FONTS["small_bold"],
                    ).grid(row=0, column=0, padx=10, pady=8, sticky="w")

                    ctk.CTkLabel(
                        item,
                        text=ev["detail"],
                        font=FONTS["body"],
                        text_color=COLORS["text_primary"],
                        anchor="w",
                        wraplength=390,
                    ).grid(row=0, column=1, padx=6, pady=8, sticky="ew")

                    ctk.CTkLabel(
                        item,
                        text=ev["timestamp"],
                        font=FONTS["mono"],
                        text_color=COLORS["text_muted"],
                    ).grid(row=0, column=2, padx=10, pady=8, sticky="e")

    def _render_student_reasoning(self, detail: Dict[str, Any]) -> None:
        gs = detail.get("grade_summary")
        if gs and gs.get("question_details"):
            items = [
                (
                    d["question_id"],
                    d.get("selected", "-"),
                    d.get("status", ""),
                    d.get("student_reason", ""),
                    d.get("expected", ""),
                )
                for d in gs["question_details"]
            ]
        else:
            answers = detail.get("latest_answers", {})
            reasons = detail.get("latest_reasons", {})
            items = [
                (qid, sel, "SAVED", reasons.get(qid, ""), "")
                for qid, sel in sorted(answers.items())
            ]

        sig = tuple(items)
        if sig == self._rendered_reason_sig:
            return
        self._rendered_reason_sig = sig

        for child in self.reason_scroll.winfo_children():
            child.destroy()

        if not items:
            ctk.CTkLabel(
                self.reason_scroll,
                text="No answers or justifications submitted yet.",
                font=FONTS["body"],
                text_color=COLORS["text_muted"],
            ).grid(row=0, column=0, padx=12, pady=18)
            return

        for idx, (qid, sel, outcome, reason_txt, expected) in enumerate(items):
            card = ctk.CTkFrame(
                self.reason_scroll,
                fg_color=COLORS["bg_card"],
                border_color=COLORS["border"],
                border_width=1,
                corner_radius=8,
            )
            card.grid(row=idx, column=0, sticky="ew", padx=6, pady=4)
            card.grid_columnconfigure(0, weight=1)

            top = ctk.CTkFrame(card, fg_color="transparent")
            top.grid(row=0, column=0, sticky="ew", padx=12, pady=(8, 4))
            key_hint = f"  (Key: {expected})" if expected else ""
            ctk.CTkLabel(
                top,
                text=f"{qid}   •   Selected: {sel}{key_hint}",
                font=FONTS["small_bold"],
                text_color=COLORS["primary_dark"],
            ).pack(side="left")

            style = "PASS" if outcome == "CORRECT" else "FAIL" if outcome == "WRONG" else "READY"
            create_status_pill(top, outcome, style).pack(side="right")

            ctk.CTkLabel(
                card,
                text=f"Reason: {reason_txt if reason_txt else '(No justification entered)'}",
                font=FONTS["small"],
                text_color=COLORS["text_secondary"],
                anchor="w",
                justify="left",
                wraplength=580,
            ).grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 8))

    def _refresh_loop(self) -> None:
        if not self.winfo_exists():
            return
        self._update_details()
        self._after_id = self.after(1000, self._refresh_loop)

    def destroy(self) -> None:
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except Exception:
                pass
        super().destroy()


class LiveMonitoringView(ctk.CTkFrame):
    """Live multi-client student monitoring panel for the Teacher Dashboard."""

    COLUMN_WEIGHTS = [2, 3, 2, 2, 2, 2, 1]

    def __init__(self, parent: ctk.CTkBaseClass, server: Any) -> None:
        super().__init__(parent, fg_color="transparent")
        self.server = server
        self._row_cache: Dict[str, Dict[str, Any]] = {}
        self._empty_label: Optional[ctk.CTkLabel] = None
        self._last_order: List[str] = []

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        # Filter & quick stats bar
        top_card = create_card(self)
        top_card.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        top_card.grid_columnconfigure(1, weight=1)

        self.search_var = ctk.StringVar()
        self.search_var.trace_add("write", lambda *_: self.refresh())

        search_entry = ctk.CTkEntry(
            top_card,
            textvariable=self.search_var,
            placeholder_text="Search by student name, roll number, or IP address...",
            width=320,
            height=36,
            font=FONTS["body"],
        )
        search_entry.grid(row=0, column=0, padx=14, pady=12, sticky="w")

        self.filter_var = ctk.StringVar(value="All")
        filter_seg = ctk.CTkSegmentedButton(
            top_card,
            values=["All", "In Progress", "Waiting", "Submitted", "Flagged"],
            variable=self.filter_var,
            command=lambda _: self.refresh(),
            font=FONTS["small_bold"],
            selected_color=COLORS["primary"],
            selected_hover_color=COLORS["primary_hover"],
        )
        filter_seg.grid(row=0, column=1, padx=10, pady=12, sticky="w")

        self.lbl_count_summary = ctk.CTkLabel(
            top_card,
            text="0 Students",
            font=FONTS["subhead"],
            text_color=COLORS["primary_dark"],
        )
        self.lbl_count_summary.grid(row=0, column=2, padx=16, pady=12, sticky="e")

        # Table header
        header_card = ctk.CTkFrame(
            self,
            fg_color=COLORS["primary_dark"],
            corner_radius=10,
            height=40,
        )
        header_card.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        for idx, weight in enumerate(self.COLUMN_WEIGHTS):
            header_card.grid_columnconfigure(idx, weight=weight, uniform="mon_col")

        headers = ["Roll No", "Student Name", "IP Address", "Exam Status", "Progress", "Violations", "Action"]
        for idx, text in enumerate(headers):
            ctk.CTkLabel(
                header_card,
                text=text,
                font=FONTS["small_bold"],
                text_color=COLORS["text_white"],
                anchor="w" if idx in {0, 1, 2} else "center",
            ).grid(row=0, column=idx, sticky="ew", padx=10, pady=8)

        # Scrollable rows container
        table_card = create_card(self)
        table_card.grid(row=2, column=0, sticky="nsew")
        table_card.grid_columnconfigure(0, weight=1)
        table_card.grid_rowconfigure(0, weight=1)

        self.scroll_frame = ctk.CTkScrollableFrame(
            table_card, fg_color=COLORS["bg_card"], corner_radius=10
        )
        self.scroll_frame.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)
        self.scroll_frame.grid_columnconfigure(0, weight=1)

    def _open_student_modal(self, roll_number: str) -> None:
        StudentDetailModal(self.winfo_toplevel(), self.server, roll_number)

    def _matches_filter(self, student: Dict[str, Any]) -> bool:
        q = self.search_var.get().strip().lower()
        if q:
            haystack = f"{student['roll_number']} {student['name']} {student['ip_address']}".lower()
            if q not in haystack:
                return False

        flt = self.filter_var.get()
        st = student["status"]
        if flt == "All":
            return True
        if flt == "In Progress":
            return st in {"IN PROGRESS", "PAUSED"}
        if flt == "Waiting":
            return st == "WAITING"
        if flt == "Submitted":
            return st in {"SUBMITTED", "VIOLATION_LIMIT"}
        if flt == "Flagged":
            return student["violations"] > 0 or st in {"VIOLATION_LIMIT", "DISCONNECTED"}
        return True

    def _create_row_widgets(self, roll: str) -> Dict[str, Any]:
        row_frame = ctk.CTkFrame(
            self.scroll_frame,
            fg_color=COLORS["bg_subtle"],
            border_color=COLORS["border"],
            border_width=1,
            corner_radius=8,
            height=46,
        )
        for idx, weight in enumerate(self.COLUMN_WEIGHTS):
            row_frame.grid_columnconfigure(idx, weight=weight, uniform="mon_col")

        lbl_roll = ctk.CTkLabel(
            row_frame, text=roll, font=FONTS["mono_bold"], text_color=COLORS["primary_dark"], anchor="w"
        )
        lbl_roll.grid(row=0, column=0, sticky="ew", padx=10, pady=8)

        lbl_name = ctk.CTkLabel(
            row_frame, text="", font=FONTS["body_bold"], text_color=COLORS["text_primary"], anchor="w"
        )
        lbl_name.grid(row=0, column=1, sticky="ew", padx=10, pady=8)

        lbl_ip = ctk.CTkLabel(
            row_frame, text="", font=FONTS["mono"], text_color=COLORS["text_secondary"], anchor="w"
        )
        lbl_ip.grid(row=0, column=2, sticky="ew", padx=10, pady=8)

        pill_status = create_status_pill(row_frame, "WAITING", "WAITING")
        pill_status.grid(row=0, column=3, padx=6, pady=8)

        lbl_progress = ctk.CTkLabel(
            row_frame, text="0 / 0", font=FONTS["body_bold"], text_color=COLORS["text_primary"]
        )
        lbl_progress.grid(row=0, column=4, padx=6, pady=8)

        pill_violations = create_status_pill(row_frame, "0 / 3", "READY")
        pill_violations.grid(row=0, column=5, padx=6, pady=8)

        btn_inspect = ctk.CTkButton(
            row_frame,
            text="Monitor",
            width=82,
            height=28,
            font=FONTS["small_bold"],
            fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"],
            command=lambda r=roll: self._open_student_modal(r),
        )
        btn_inspect.grid(row=0, column=6, padx=8, pady=8)

        return {
            "frame": row_frame,
            "name": lbl_name,
            "ip": lbl_ip,
            "status": pill_status,
            "progress": lbl_progress,
            "violations": pill_violations,
        }

    def refresh(self) -> None:
        """Synchronize live monitoring rows in-place without flickering."""
        snapshots = self.server.get_students_snapshot()
        filtered = [s for s in snapshots if self._matches_filter(s)]

        self.lbl_count_summary.configure(
            text=f"Showing {len(filtered)} of {len(snapshots)} Connected/Registered"
        )

        visible_rolls = [s["roll_number"] for s in filtered]

        # Hide empty label if we have rows
        if filtered and self._empty_label is not None:
            self._empty_label.destroy()
            self._empty_label = None

        if not filtered:
            for roll, widgets in self._row_cache.items():
                widgets["frame"].grid_forget()
            self._last_order = []
            if self._empty_label is None:
                self._empty_label = ctk.CTkLabel(
                    self.scroll_frame,
                    text="No students match the current filter. Waiting for LAN student connections...",
                    font=FONTS["body"],
                    text_color=COLORS["text_muted"],
                )
                self._empty_label.grid(row=0, column=0, pady=40)
            return

        # Hide rows no longer visible
        visible_set = set(visible_rolls)
        for roll, widgets in self._row_cache.items():
            if roll not in visible_set:
                widgets["frame"].grid_forget()

        regrid_needed = visible_rolls != self._last_order

        for row_idx, student in enumerate(filtered):
            roll = student["roll_number"]
            if roll not in self._row_cache:
                self._row_cache[roll] = self._create_row_widgets(roll)
                regrid_needed = True

            w = self._row_cache[roll]
            w["name"].configure(text=student["name"])
            w["ip"].configure(text=student["ip_address"])
            update_status_pill(w["status"], student["status"], student["status"])
            w["progress"].configure(text=f"{student['answered_count']} / {student['total_questions']}")

            v_count = student["violations"]
            v_limit = student["violation_limit"]
            if v_count >= v_limit:
                v_style = "TERMINATED"
            elif v_count > 0:
                v_style = "FLAGGED"
            else:
                v_style = "SUBMITTED"
            update_status_pill(w["violations"], f"{v_count} / {v_limit}", v_style)

            if regrid_needed:
                w["frame"].grid(row=row_idx, column=0, sticky="ew", padx=4, pady=3)

        self._last_order = visible_rolls
