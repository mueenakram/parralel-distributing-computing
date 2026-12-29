"""
student/exam_window.py - Student MCQ Examination Interface & Submission Result Screen.

Provides a modern blue-and-white full-screen MCQ test workspace with dynamic
questions, 4 clickable option cards, Previous/Next navigation, color-coded
question number navigator, server-authoritative countdown timer, warning banner
for violations, final submission confirmation, and post-submission receipt view.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Set, Tuple
import customtkinter as ctk

from protocol import format_duration
from ui_theme import COLORS, FONTS, create_card, create_status_pill, update_status_pill


MIN_REASON_LENGTH = 5


class SubmissionConfirmDialog(ctk.CTkToplevel):
    """In-app confirmation modal before finalizing exam submission."""

    def __init__(
        self,
        parent: ctk.CTkBaseClass,
        total_questions: int,
        answered_count: int,
        on_confirm: Callable[[], None],
        on_close_modal: Callable[[], None],
    ) -> None:
        super().__init__(parent)
        self.on_confirm = on_confirm
        self.on_close_modal = on_close_modal

        self.title("Confirm Final Submission")
        self.geometry("460x260")
        self.resizable(False, False)
        self.configure(fg_color=COLORS["bg_card"])
        self.attributes("-topmost", True)
        self.transient(parent)
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", self._cancel)

        unanswered = total_questions - answered_count
        ctk.CTkLabel(
            self,
            text="Submit Final Examination?",
            font=FONTS["title"],
            text_color=COLORS["primary_dark"],
        ).pack(anchor="w", padx=24, pady=(22, 6))

        summary = (
            f"Answered Questions: {answered_count} / {total_questions}\n"
            f"Unanswered Questions: {unanswered}\n\n"
            "Once submitted, you cannot modify your answers."
        )
        ctk.CTkLabel(
            self,
            text=summary,
            font=FONTS["body"],
            text_color=COLORS["text_primary"],
            justify="left",
        ).pack(anchor="w", padx=24, pady=(0, 12))

        if unanswered > 0:
            ctk.CTkLabel(
                self,
                text=f"⚠ Warning: You still have {unanswered} unanswered question(s).",
                font=FONTS["small_bold"],
                text_color=COLORS["warning_text"],
            ).pack(anchor="w", padx=24, pady=(0, 12))

        btns = ctk.CTkFrame(self, fg_color="transparent")
        btns.pack(fill="x", padx=24, pady=(4, 20))

        ctk.CTkButton(
            btns,
            text="✓ Confirm & Submit",
            fg_color=COLORS["success"],
            hover_color="#15803D",
            font=FONTS["body_bold"],
            height=38,
            command=self._confirm,
        ).pack(side="left", expand=True, fill="x", padx=(0, 8))

        ctk.CTkButton(
            btns,
            text="Return to Exam",
            fg_color=COLORS["neutral"],
            hover_color="#475569",
            font=FONTS["body_bold"],
            height=38,
            command=self._cancel,
        ).pack(side="left", expand=True, fill="x")

    def _confirm(self) -> None:
        self.on_close_modal()
        self.destroy()
        self.on_confirm()

    def _cancel(self) -> None:
        self.on_close_modal()
        self.destroy()


class StudentExamView(ctk.CTkFrame):
    """Full-screen Student MCQ examination workspace + final submission receipt."""

    def __init__(
        self,
        parent: ctk.CTkBaseClass,
        on_answer_change: Callable[[Dict[str, str], Dict[str, str]], None],
        on_submit_exam: Callable[[Dict[str, str], Dict[str, str], str], None],
        on_teacher_exit: Callable[[], None],
        on_modal_state: Callable[[bool], None],
        on_exit_portal: Callable[[], None],
    ) -> None:
        super().__init__(parent, fg_color=COLORS["bg_app"])
        self.on_answer_change = on_answer_change
        self.on_submit_exam = on_submit_exam
        self.on_teacher_exit = on_teacher_exit
        self.on_modal_state = on_modal_state
        self.on_exit_portal = on_exit_portal

        self.questions: List[Dict[str, Any]] = []
        self.answers: Dict[str, str] = {}
        self.reasons: Dict[str, str] = {}
        self.marked_review: Set[str] = set()
        self.current_index = 0
        self.violation_count = 0
        self.violation_limit = 3
        self.remaining_seconds = 0
        self.is_paused = False
        self.is_submitted = False

        self._nav_buttons: List[ctk.CTkButton] = []
        self._option_cards: Dict[str, Dict[str, Any]] = {}
        self._toast_after_id: Optional[str] = None
        self._timer_after_id: Optional[str] = None
        self._sync_after_id: Optional[str] = None
        self._loading_question_ui = False

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._build_exam_container()
        self._build_result_container()

    # ------------------------------------------------------------------ #
    # Layout Builders                                                    #
    # ------------------------------------------------------------------ #
    def _build_exam_container(self) -> None:
        self.exam_container = ctk.CTkFrame(self, fg_color=COLORS["bg_app"])
        self.exam_container.grid(row=0, column=0, sticky="nsew")
        self.exam_container.grid_columnconfigure(0, weight=1)
        self.exam_container.grid_rowconfigure(2, weight=1)

        # Top Header Bar
        header = ctk.CTkFrame(self.exam_container, fg_color=COLORS["sidebar_bg"], corner_radius=0, height=70)
        header.grid(row=0, column=0, sticky="ew")
        header.grid_propagate(False)
        header.grid_columnconfigure(1, weight=1)

        left_brand = ctk.CTkFrame(header, fg_color="transparent")
        left_brand.grid(row=0, column=0, sticky="w", padx=24, pady=10)
        self.lbl_exam_title = ctk.CTkLabel(
            left_brand, text="SecureExam Assessment", font=FONTS["section"], text_color=COLORS["text_white"]
        )
        self.lbl_exam_title.pack(anchor="w")
        self.lbl_student_badge = ctk.CTkLabel(
            left_brand, text="Student", font=FONTS["small"], text_color="#93C5FD"
        )
        self.lbl_student_badge.pack(anchor="w")

        right_bar = ctk.CTkFrame(header, fg_color="transparent")
        right_bar.grid(row=0, column=2, sticky="e", padx=24, pady=10)

        self.pill_violations = create_status_pill(right_bar, "Violations: 0 / 3", "SUBMITTED")
        self.pill_violations.pack(side="left", padx=(0, 12))

        timer_frame = ctk.CTkFrame(right_bar, fg_color="#173A7A", border_color="#3B82F6", border_width=1, corner_radius=10)
        timer_frame.pack(side="left", padx=(0, 12))
        self.lbl_timer = ctk.CTkLabel(
            timer_frame, text="00:00", font=FONTS["timer"], text_color=COLORS["text_white"], padx=14, pady=4
        )
        self.lbl_timer.pack()

        ctk.CTkButton(
            right_bar,
            text="🔒 Teacher Exit",
            width=116,
            height=36,
            fg_color="#1E3A8A",
            hover_color="#1D4ED8",
            font=FONTS["small_bold"],
            command=self.on_teacher_exit,
        ).pack(side="left", padx=(0, 8))

        self.btn_top_submit = ctk.CTkButton(
            right_bar,
            text="Submit Exam",
            width=120,
            height=36,
            fg_color=COLORS["success"],
            hover_color="#15803D",
            font=FONTS["body_bold"],
            command=self._prompt_submit,
        )
        self.btn_top_submit.pack(side="left")

        # In-window Violation / Status Alert Banner (row 1, hidden unless active)
        self.banner_frame = ctk.CTkFrame(self.exam_container, fg_color=COLORS["warning_bg"], corner_radius=0, height=38)
        self.lbl_banner = ctk.CTkLabel(
            self.banner_frame, text="", font=FONTS["body_bold"], text_color=COLORS["warning_text"]
        )
        self.lbl_banner.pack(pady=6, padx=24)

        # Workspace Split (row 2)
        workspace = ctk.CTkFrame(self.exam_container, fg_color="transparent")
        workspace.grid(row=2, column=0, sticky="nsew", padx=28, pady=22)
        workspace.grid_columnconfigure(0, weight=7)
        workspace.grid_columnconfigure(1, weight=3)
        workspace.grid_rowconfigure(0, weight=1)

        # Left Question Area
        q_card = create_card(workspace, corner_radius=14)
        q_card.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        q_card.grid_columnconfigure(0, weight=1)
        q_card.grid_rowconfigure(2, weight=1)

        q_top = ctk.CTkFrame(q_card, fg_color="transparent")
        q_top.grid(row=0, column=0, sticky="ew", padx=26, pady=(20, 10))
        q_top.grid_columnconfigure(0, weight=1)

        self.lbl_q_meta = ctk.CTkLabel(
            q_top, text="Question 1 of 1", font=FONTS["subhead"], text_color=COLORS["primary"]
        )
        self.lbl_q_meta.grid(row=0, column=0, sticky="w")

        self.btn_mark_review = ctk.CTkButton(
            q_top,
            text="☆ Mark for Review",
            width=145,
            height=32,
            fg_color=COLORS["bg_blue_tint"],
            hover_color=COLORS["bg_blue_soft"],
            text_color=COLORS["primary_dark"],
            font=FONTS["small_bold"],
            command=self._toggle_mark_review,
        )
        self.btn_mark_review.grid(row=0, column=1, sticky="e")

        self.lbl_question_text = ctk.CTkLabel(
            q_card,
            text="",
            font=("Segoe UI", 17, "bold"),
            text_color=COLORS["text_primary"],
            anchor="nw",
            justify="left",
            wraplength=760,
        )
        self.lbl_question_text.grid(row=1, column=0, sticky="ew", padx=26, pady=(4, 18))

        # 4 Clickable Option Cards
        opts_container = ctk.CTkFrame(q_card, fg_color="transparent")
        opts_container.grid(row=2, column=0, sticky="nsew", padx=26, pady=(0, 8))
        opts_container.grid_columnconfigure(0, weight=1)

        for idx, opt_key in enumerate(("A", "B", "C", "D")):
            card = ctk.CTkFrame(
                opts_container,
                fg_color=COLORS["bg_subtle"],
                border_color=COLORS["border"],
                border_width=2,
                corner_radius=10,
                cursor="hand2",
            )
            card.grid(row=idx, column=0, sticky="ew", pady=4)
            card.grid_columnconfigure(1, weight=1)

            badge = ctk.CTkLabel(
                card,
                text=opt_key,
                width=32,
                height=32,
                corner_radius=16,
                fg_color=COLORS["bg_blue_soft"],
                text_color=COLORS["primary_dark"],
                font=FONTS["subhead"],
            )
            badge.grid(row=0, column=0, padx=(12, 10), pady=8)

            text_lbl = ctk.CTkLabel(
                card,
                text="",
                font=("Segoe UI", 14),
                text_color=COLORS["text_primary"],
                anchor="w",
                justify="left",
                wraplength=680,
            )
            text_lbl.grid(row=0, column=1, sticky="ew", padx=(0, 14), pady=8)

            for widget in (card, badge, text_lbl):
                widget.bind("<Button-1>", lambda _e, k=opt_key: self._select_option(k))

            self._option_cards[opt_key] = {"card": card, "badge": badge, "text": text_lbl}

        # Mandatory Reason / Justification Section
        reason_box = ctk.CTkFrame(
            q_card,
            fg_color=COLORS["bg_blue_tint"],
            border_color=COLORS["border_blue"],
            border_width=1,
            corner_radius=10,
        )
        reason_box.grid(row=3, column=0, sticky="ew", padx=26, pady=(2, 10))
        reason_box.grid_columnconfigure(0, weight=1)

        reason_hdr = ctk.CTkFrame(reason_box, fg_color="transparent")
        reason_hdr.grid(row=0, column=0, sticky="ew", padx=12, pady=(8, 4))
        reason_hdr.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            reason_hdr,
            text="Reason / Justification (Required: explain why you selected this option)",
            font=FONTS["small_bold"],
            text_color=COLORS["primary_dark"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w")

        self.pill_reason_state = create_status_pill(reason_hdr, "Select an option", "READY")
        self.pill_reason_state.grid(row=0, column=1, sticky="e")

        self.txt_reason = ctk.CTkTextbox(
            reason_box,
            height=68,
            font=FONTS["body"],
            fg_color=COLORS["bg_card"],
            text_color=COLORS["text_primary"],
            border_color=COLORS["border_strong"],
            border_width=1,
            corner_radius=8,
            wrap="word",
        )
        self.txt_reason.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 10))
        self.txt_reason.bind("<KeyRelease>", self._on_reason_key_release)

        # Bottom Question Navigation Controls
        nav_bar = ctk.CTkFrame(q_card, fg_color="transparent")
        nav_bar.grid(row=4, column=0, sticky="ew", padx=26, pady=(4, 18))
        nav_bar.grid_columnconfigure(1, weight=1)

        def _on_qcard_resize(event: Any) -> None:
            if event.width > 200:
                self.lbl_question_text.configure(wraplength=max(360, event.width - 72))
                for w_dict in self._option_cards.values():
                    w_dict["text"].configure(wraplength=max(300, event.width - 140))

        q_card.bind("<Configure>", _on_qcard_resize)

        self.btn_prev = ctk.CTkButton(
            nav_bar,
            text="← Previous",
            width=130,
            height=40,
            fg_color=COLORS["bg_blue_tint"],
            hover_color=COLORS["bg_blue_soft"],
            text_color=COLORS["primary_dark"],
            border_color=COLORS["border_blue"],
            border_width=1,
            font=FONTS["body_bold"],
            command=self._prev_question,
        )
        self.btn_prev.grid(row=0, column=0, sticky="w")

        ctk.CTkButton(
            nav_bar,
            text="Clear Selection",
            width=135,
            height=40,
            fg_color="transparent",
            hover_color=COLORS["neutral_bg"],
            text_color=COLORS["text_secondary"],
            border_color=COLORS["border_strong"],
            border_width=1,
            font=FONTS["body_bold"],
            command=self._clear_selection,
        ).grid(row=0, column=1)

        self.btn_next = ctk.CTkButton(
            nav_bar,
            text="Next →",
            width=130,
            height=40,
            fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"],
            font=FONTS["body_bold"],
            command=self._next_question,
        )
        self.btn_next.grid(row=0, column=2, sticky="e")

        # Right Question Navigator Panel
        side_card = create_card(workspace, corner_radius=14)
        side_card.grid(row=0, column=1, sticky="nsew")
        side_card.grid_columnconfigure(0, weight=1)
        side_card.grid_rowconfigure(2, weight=1)

        ctk.CTkLabel(
            side_card, text="Question Navigator", font=FONTS["section"], text_color=COLORS["text_primary"]
        ).grid(row=0, column=0, sticky="w", padx=18, pady=(18, 4))

        self.lbl_nav_summary = ctk.CTkLabel(
            side_card, text="Answered: 0 / 0", font=FONTS["small_bold"], text_color=COLORS["primary"]
        )
        self.lbl_nav_summary.grid(row=1, column=0, sticky="w", padx=18, pady=(0, 10))

        self.palette_scroll = ctk.CTkScrollableFrame(side_card, fg_color=COLORS["bg_subtle"], corner_radius=10)
        self.palette_scroll.grid(row=2, column=0, sticky="nsew", padx=16, pady=(0, 12))

        legend = ctk.CTkFrame(side_card, fg_color="transparent")
        legend.grid(row=3, column=0, sticky="ew", padx=18, pady=(0, 12))
        for idx, (lbl, col) in enumerate(
            [
                ("Current", COLORS["primary_dark"]),
                ("Answered", COLORS["primary"]),
                ("Review", COLORS["warning"]),
                ("Pending", "#CBD5E1"),
            ]
        ):
            chip = ctk.CTkFrame(legend, fg_color="transparent")
            chip.grid(row=idx // 2, column=idx % 2, sticky="w", padx=(0, 14), pady=2)
            ctk.CTkFrame(chip, width=12, height=12, fg_color=col, corner_radius=3).pack(side="left", padx=(0, 6))
            ctk.CTkLabel(chip, text=lbl, font=FONTS["small"], text_color=COLORS["text_secondary"]).pack(side="left")

        ctk.CTkButton(
            side_card,
            text="Finish & Submit Exam",
            height=42,
            fg_color=COLORS["success"],
            hover_color="#15803D",
            font=FONTS["body_bold"],
            command=self._prompt_submit,
        ).grid(row=4, column=0, sticky="ew", padx=16, pady=(0, 18))

        # Pause overlay (covers workspace when teacher pauses exam)
        self.pause_overlay = ctk.CTkFrame(self.exam_container, fg_color=COLORS["bg_blue_tint"], corner_radius=0)
        pause_box = create_card(self.pause_overlay, corner_radius=16, border_color=COLORS["border_blue"])
        pause_box.place(relx=0.5, rely=0.5, anchor="center")
        ctk.CTkLabel(
            pause_box,
            text="⏸  Examination Paused by Instructor",
            font=FONTS["title"],
            text_color=COLORS["primary_dark"],
        ).pack(padx=40, pady=(28, 8))
        ctk.CTkLabel(
            pause_box,
            text="Your timer and answers are safely preserved. Please wait for the instructor to resume.",
            font=FONTS["body"],
            text_color=COLORS["text_secondary"],
            wraplength=420,
            justify="center",
        ).pack(padx=40, pady=(0, 28))

    def _build_result_container(self) -> None:
        self.result_container = ctk.CTkFrame(self, fg_color=COLORS["bg_app"])
        self.result_container.grid(row=0, column=0, sticky="nsew")
        self.result_container.grid_columnconfigure(0, weight=1)
        self.result_container.grid_rowconfigure(0, weight=1)

        card = create_card(self.result_container, corner_radius=16)
        card.grid(row=0, column=0, padx=36, pady=24, sticky="nsew")
        card.grid_columnconfigure(0, weight=1)
        card.grid_rowconfigure(4, weight=1)

        top_hdr = ctk.CTkFrame(card, fg_color="transparent")
        top_hdr.grid(row=0, column=0, sticky="ew", padx=30, pady=(22, 6))
        top_hdr.grid_columnconfigure(0, weight=1)

        self.res_pill = create_status_pill(top_hdr, "SUBMITTED", "SUBMITTED")
        self.res_pill.grid(row=0, column=0, sticky="w", pady=(0, 6))

        self.lbl_res_title = ctk.CTkLabel(
            top_hdr, text="Quiz Submission Complete", font=FONTS["hero"], text_color=COLORS["text_primary"]
        )
        self.lbl_res_title.grid(row=1, column=0, sticky="w")

        self.lbl_res_subtitle = ctk.CTkLabel(
            top_hdr, text="", font=FONTS["body"], text_color=COLORS["text_secondary"], wraplength=780, justify="left"
        )
        self.lbl_res_subtitle.grid(row=2, column=0, sticky="w", pady=(2, 8))

        # 4 Result Highlight Tiles (Correct, Wrong, Time Used, Final Score)
        stats_row = ctk.CTkFrame(card, fg_color="transparent")
        stats_row.grid(row=1, column=0, sticky="ew", padx=30, pady=(4, 12))
        for col in range(4):
            stats_row.grid_columnconfigure(col, weight=1, uniform="res_tile")

        def make_tile(col_idx: int, title: str, bg: str, border: str, fg: str) -> ctk.CTkLabel:
            tile = ctk.CTkFrame(stats_row, fg_color=bg, border_color=border, border_width=1, corner_radius=10)
            tile.grid(row=0, column=col_idx, sticky="ew", padx=(0 if col_idx == 0 else 6, 0 if col_idx == 3 else 6))
            ctk.CTkLabel(tile, text=title, font=FONTS["small_bold"], text_color=COLORS["text_muted"]).pack(
                anchor="w", padx=14, pady=(10, 2)
            )
            val_lbl = ctk.CTkLabel(tile, text="-", font=("Segoe UI", 22, "bold"), text_color=fg)
            val_lbl.pack(anchor="w", padx=14, pady=(0, 10))
            return val_lbl

        self.lbl_tile_correct = make_tile(0, "CORRECT ANSWERS", COLORS["success_bg"], COLORS["success"], COLORS["success_text"])
        self.lbl_tile_wrong = make_tile(1, "WRONG ANSWERS", COLORS["danger_bg"], COLORS["danger"], COLORS["danger_text"])
        self.lbl_tile_time = make_tile(2, "TIME TAKEN", COLORS["bg_blue_tint"], COLORS["border_blue"], COLORS["primary_dark"])
        self.lbl_tile_score = make_tile(3, "SCORE & RESULT", COLORS["bg_subtle"], COLORS["border_strong"], COLORS["text_primary"])

        self.res_summary_box = ctk.CTkFrame(
            card, fg_color=COLORS["bg_blue_tint"], border_color=COLORS["border_blue"], border_width=1, corner_radius=10
        )
        self.res_summary_box.grid(row=2, column=0, sticky="ew", padx=30, pady=(0, 12))

        self.lbl_res_details = ctk.CTkLabel(
            self.res_summary_box,
            text="",
            font=FONTS["mono_bold"],
            text_color=COLORS["primary_dark"],
            justify="left",
        )
        self.lbl_res_details.pack(anchor="w", padx=18, pady=12)

        ctk.CTkLabel(
            card,
            text="Question-by-Question Outcome & Your Written Reasoning",
            font=FONTS["section"],
            text_color=COLORS["text_primary"],
        ).grid(row=3, column=0, sticky="w", padx=30, pady=(0, 6))

        self.res_breakdown_scroll = ctk.CTkScrollableFrame(card, fg_color=COLORS["bg_subtle"], corner_radius=10)
        self.res_breakdown_scroll.grid(row=4, column=0, sticky="nsew", padx=30, pady=(0, 14))
        self.res_breakdown_scroll.grid_columnconfigure(0, weight=1)

        ctk.CTkButton(
            card,
            text="Close Examination Portal",
            height=42,
            fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"],
            font=FONTS["body_bold"],
            command=self.on_exit_portal,
        ).grid(row=5, column=0, sticky="e", padx=30, pady=(0, 20))

    # ------------------------------------------------------------------ #
    # Session Initialization & Controls                                  #
    # ------------------------------------------------------------------ #
    def start_quiz(
        self,
        student_name: str,
        roll_number: str,
        exam_title: str,
        questions: List[Dict[str, Any]],
        remaining_seconds: int,
        violation_limit: int = 3,
        existing_answers: Optional[Dict[str, str]] = None,
        existing_reasons: Optional[Dict[str, str]] = None,
        existing_violations: int = 0,
    ) -> None:
        self.questions = questions
        self.answers = dict(existing_answers) if existing_answers else {}
        self.reasons = dict(existing_reasons) if existing_reasons else {}
        self.marked_review.clear()
        self.current_index = 0
        self.violation_count = existing_violations
        self.violation_limit = violation_limit
        self.remaining_seconds = max(0, int(remaining_seconds))
        self.is_paused = False
        self.is_submitted = False

        self.lbl_exam_title.configure(text=exam_title)
        self.lbl_student_badge.configure(text=f"{student_name}  •  Roll No: {roll_number}")
        self.update_violation_badge(self.violation_count, self.violation_limit)
        self._build_question_palette()
        self._render_question()
        self.exam_container.tkraise()
        self.pause_overlay.place_forget()
        self._tick_timer()

    def _build_question_palette(self) -> None:
        for child in self.palette_scroll.winfo_children():
            child.destroy()
        self._nav_buttons.clear()

        cols = 4
        for c in range(cols):
            self.palette_scroll.grid_columnconfigure(c, weight=1, uniform="nav_btn")

        for idx in range(len(self.questions)):
            btn = ctk.CTkButton(
                self.palette_scroll,
                text=str(idx + 1),
                width=46,
                height=38,
                corner_radius=8,
                font=FONTS["small_bold"],
                command=lambda i=idx: self._jump_to(i),
            )
            btn.grid(row=idx // cols, column=idx % cols, padx=4, pady=4, sticky="ew")
            self._nav_buttons.append(btn)

    def _render_question(self) -> None:
        if not self.questions:
            return
        q = self.questions[self.current_index]
        qid = q["question_id"]
        total = len(self.questions)

        self.lbl_q_meta.configure(
            text=f"Question {self.current_index + 1} of {total}   •   {q.get('topic', 'General')}   •   {q.get('marks', 1):g} Mark(s)"
        )
        self.lbl_question_text.configure(text=q["question"])

        is_marked = qid in self.marked_review
        self.btn_mark_review.configure(
            text="★ Marked for Review" if is_marked else "☆ Mark for Review",
            fg_color=COLORS["warning_bg"] if is_marked else COLORS["bg_blue_tint"],
            text_color=COLORS["warning_text"] if is_marked else COLORS["primary_dark"],
        )

        selected = self.answers.get(qid, "")
        options = q.get("options", {})
        for opt_key in ("A", "B", "C", "D"):
            widgets = self._option_cards[opt_key]
            widgets["text"].configure(text=options.get(opt_key, ""))
            if selected == opt_key:
                widgets["card"].configure(fg_color=COLORS["bg_blue_tint"], border_color=COLORS["primary"])
                widgets["badge"].configure(fg_color=COLORS["primary"], text_color=COLORS["text_white"])
            else:
                widgets["card"].configure(fg_color=COLORS["bg_subtle"], border_color=COLORS["border"])
                widgets["badge"].configure(fg_color=COLORS["bg_blue_soft"], text_color=COLORS["primary_dark"])

        # Populate reason textbox cleanly without firing spurious updates
        self._loading_question_ui = True
        try:
            self.txt_reason.delete("1.0", "end")
            saved_reason = self.reasons.get(qid, "")
            if saved_reason:
                self.txt_reason.insert("1.0", saved_reason)
        finally:
            self._loading_question_ui = False

        self._update_reason_status_pill(qid)

        self.btn_prev.configure(state="normal" if self.current_index > 0 else "disabled")
        self.btn_next.configure(
            text="Next →" if self.current_index < total - 1 else "Review & Submit →"
        )
        self._refresh_palette_colors()

    def _update_reason_status_pill(self, qid: str) -> None:
        is_answered = qid in self.answers
        reason_len = len(self.reasons.get(qid, "").strip())
        if not is_answered:
            update_status_pill(self.pill_reason_state, "Select an option above", "READY")
        elif reason_len >= MIN_REASON_LENGTH:
            update_status_pill(self.pill_reason_state, "✓ Reason Provided", "SUBMITTED")
        else:
            update_status_pill(self.pill_reason_state, "Reason Required *", "FLAGGED")

    def _save_current_reason(self) -> None:
        if not self.questions or self._loading_question_ui:
            return
        qid = self.questions[self.current_index]["question_id"]
        text = self.txt_reason.get("1.0", "end").strip()
        if text:
            self.reasons[qid] = text
        elif qid in self.reasons:
            del self.reasons[qid]

    def _on_reason_key_release(self, _event: object = None) -> None:
        if self.is_paused or self.is_submitted or not self.questions or self._loading_question_ui:
            return
        self._save_current_reason()
        qid = self.questions[self.current_index]["question_id"]
        self._update_reason_status_pill(qid)
        self._refresh_palette_colors()

        if self._sync_after_id is not None:
            try:
                self.after_cancel(self._sync_after_id)
            except Exception:
                pass
        self._sync_after_id = self.after(1000, lambda: self.on_answer_change(dict(self.answers), dict(self.reasons)))

    def get_questions_missing_reason(self) -> List[int]:
        """Return 1-based question numbers that have an option selected without sufficient reasoning."""
        missing: List[int] = []
        for idx, q in enumerate(self.questions, start=1):
            qid = q["question_id"]
            if qid in self.answers:
                if len(self.reasons.get(qid, "").strip()) < MIN_REASON_LENGTH:
                    missing.append(idx)
        return missing

    def _refresh_palette_colors(self) -> None:
        answered_count = 0
        missing_reason_count = 0
        for idx, q in enumerate(self.questions):
            qid = q["question_id"]
            is_ans = qid in self.answers
            has_reason = len(self.reasons.get(qid, "").strip()) >= MIN_REASON_LENGTH
            if is_ans:
                answered_count += 1
                if not has_reason:
                    missing_reason_count += 1
            btn = self._nav_buttons[idx]
            is_curr = idx == self.current_index
            is_rev = qid in self.marked_review

            if is_curr:
                btn.configure(
                    fg_color=COLORS["primary_dark"],
                    hover_color=COLORS["sidebar_hover"],
                    text_color=COLORS["text_white"],
                    border_width=2,
                    border_color=COLORS["accent"],
                )
            elif is_rev:
                btn.configure(
                    fg_color=COLORS["warning"],
                    hover_color="#B45309",
                    text_color=COLORS["text_white"],
                    border_width=0,
                )
            elif is_ans and not has_reason:
                btn.configure(
                    fg_color="#E0F2FE",
                    hover_color="#BAE6FD",
                    text_color=COLORS["warning_text"],
                    border_width=2,
                    border_color=COLORS["warning"],
                )
            elif is_ans:
                btn.configure(
                    fg_color=COLORS["primary"],
                    hover_color=COLORS["primary_hover"],
                    text_color=COLORS["text_white"],
                    border_width=0,
                )
            else:
                btn.configure(
                    fg_color="#E2E8F0",
                    hover_color="#CBD5E1",
                    text_color=COLORS["text_primary"],
                    border_width=0,
                )

        summary = f"Answered: {answered_count} / {len(self.questions)}"
        if missing_reason_count > 0:
            summary += f"  •  Missing Reason: {missing_reason_count}"
        else:
            summary += f"  •  Marked: {len(self.marked_review)}"
        self.lbl_nav_summary.configure(text=summary)

    def _select_option(self, opt_key: str) -> None:
        if self.is_paused or self.is_submitted or not self.questions:
            return
        self._save_current_reason()
        qid = self.questions[self.current_index]["question_id"]
        self.answers[qid] = opt_key
        self._render_question()
        self.on_answer_change(dict(self.answers), dict(self.reasons))
        self.txt_reason.focus_set()

    def _clear_selection(self) -> None:
        if self.is_paused or self.is_submitted or not self.questions:
            return
        self._save_current_reason()
        qid = self.questions[self.current_index]["question_id"]
        changed = False
        if qid in self.answers:
            del self.answers[qid]
            changed = True
        if qid in self.reasons:
            del self.reasons[qid]
            changed = True
        if changed:
            self._render_question()
            self.on_answer_change(dict(self.answers), dict(self.reasons))

    def _toggle_mark_review(self) -> None:
        if self.is_paused or self.is_submitted or not self.questions:
            return
        self._save_current_reason()
        qid = self.questions[self.current_index]["question_id"]
        if qid in self.marked_review:
            self.marked_review.remove(qid)
        else:
            self.marked_review.add(qid)
        self._render_question()

    def _jump_to(self, idx: int) -> None:
        if self.is_paused or self.is_submitted:
            return
        self._save_current_reason()
        self.current_index = idx
        self._render_question()

    def _prev_question(self) -> None:
        if self.current_index > 0:
            self._save_current_reason()
            self.current_index -= 1
            self._render_question()

    def _next_question(self) -> None:
        self._save_current_reason()
        if self.current_index < len(self.questions) - 1:
            self.current_index += 1
            self._render_question()
        else:
            self._prompt_submit()

    def _prompt_submit(self) -> None:
        if self.is_submitted or self.is_paused:
            return
        self._save_current_reason()
        missing = self.get_questions_missing_reason()
        if missing:
            first_q = missing[0]
            self.current_index = first_q - 1
            self._render_question()
            self.txt_reason.focus_set()
            listed = ", ".join(f"Q{n}" for n in missing[:6])
            extra = "..." if len(missing) > 6 else ""
            self.show_warning_banner(
                f"⚠ Justification required before submitting! Please write your reason for: {listed}{extra}",
                critical=True,
            )
            return

        self.on_modal_state(True)
        SubmissionConfirmDialog(
            self.winfo_toplevel(),
            total_questions=len(self.questions),
            answered_count=len(self.answers),
            on_confirm=lambda: self.trigger_submit("MANUAL"),
            on_close_modal=lambda: self.on_modal_state(False),
        )

    def trigger_submit(self, reason: str) -> None:
        if self.is_submitted:
            return
        self._save_current_reason()
        self.is_submitted = True
        for after_attr in ("_timer_after_id", "_sync_after_id"):
            aid = getattr(self, after_attr)
            if aid is not None:
                try:
                    self.after_cancel(aid)
                except Exception:
                    pass
                setattr(self, after_attr, None)
        self.on_submit_exam(dict(self.answers), dict(self.reasons), reason)

    # ------------------------------------------------------------------ #
    # Server Sync & Visual Feedback                                      #
    # ------------------------------------------------------------------ #
    def sync_remaining_seconds(self, seconds: int) -> None:
        self.remaining_seconds = max(0, int(seconds))
        self._update_timer_display()

    def set_paused(self, paused: bool) -> None:
        self.is_paused = paused
        if paused and not self.is_submitted:
            self.pause_overlay.place(relx=0, rely=0.1, relwidth=1, relheight=0.9)
            self.pause_overlay.lift()
        else:
            self.pause_overlay.place_forget()

    def update_violation_badge(self, count: int, limit: int) -> None:
        self.violation_count = count
        self.violation_limit = limit
        style = "TERMINATED" if count >= limit else "FLAGGED" if count > 0 else "SUBMITTED"
        update_status_pill(self.pill_violations, f"Violations: {count} / {limit}", style)

    def show_warning_banner(self, text: str, critical: bool = False) -> None:
        bg = COLORS["danger_bg"] if critical else COLORS["warning_bg"]
        fg = COLORS["danger_text"] if critical else COLORS["warning_text"]
        self.banner_frame.configure(fg_color=bg)
        self.lbl_banner.configure(text=text, text_color=fg)
        self.banner_frame.grid(row=1, column=0, sticky="ew")

        if self._toast_after_id is not None:
            try:
                self.after_cancel(self._toast_after_id)
            except Exception:
                pass
        self._toast_after_id = self.after(5500, self.banner_frame.grid_forget)

    def _update_timer_display(self) -> None:
        mins, secs = divmod(max(0, self.remaining_seconds), 60)
        self.lbl_timer.configure(
            text=f"{mins:02d}:{secs:02d}",
            text_color="#FCA5A5" if self.remaining_seconds <= 60 else COLORS["text_white"],
        )

    def _tick_timer(self) -> None:
        if not self.winfo_exists() or self.is_submitted:
            return
        if not self.is_paused and self.remaining_seconds > 0:
            self.remaining_seconds -= 1
            self._update_timer_display()
        self._timer_after_id = self.after(1000, self._tick_timer)

    def show_submission_receipt(self, receipt: Dict[str, Any]) -> None:
        self.is_submitted = True
        self.pause_overlay.place_forget()
        reason = receipt.get("submission_reason", "MANUAL")

        if reason == "VIOLATION_LIMIT":
            update_status_pill(self.res_pill, "AUTO-SUBMITTED (VIOLATION LIMIT)", "TERMINATED")
            self.lbl_res_title.configure(text="Examination Terminated & Submitted")
            self.lbl_res_subtitle.configure(
                text="Maximum integrity violation limit (3/3) was reached. Your responses up to that moment were automatically submitted."
            )
        elif reason == "TIME_EXPIRED":
            update_status_pill(self.res_pill, "AUTO-SUBMITTED (TIME EXPIRED)", "PAUSED")
            self.lbl_res_title.configure(text="Time Expired — Exam Auto-Submitted")
            self.lbl_res_subtitle.configure(
                text="The server-authoritative countdown timer ended. Your latest saved answers have been recorded."
            )
        else:
            update_status_pill(self.res_pill, "SUBMISSION CONFIRMED", "SUBMITTED")
            self.lbl_res_title.configure(text="Quiz Submission Complete")
            self.lbl_res_subtitle.configure(
                text="Your examination answers have been securely transmitted and recorded by the Teacher Server."
            )

        dur_str = receipt.get("duration_formatted") or format_duration(int(receipt.get("duration_used_seconds", 0)))
        if receipt.get("show_score", False):
            self.lbl_tile_correct.configure(text=str(receipt.get("correct", 0)))
            self.lbl_tile_wrong.configure(text=str(receipt.get("wrong", 0)))
            self.lbl_tile_time.configure(text=dur_str)
            self.lbl_tile_score.configure(
                text=f"{receipt.get('score', 0)} / {receipt.get('max_score', 0)} ({receipt.get('result_status', '-')})",
                text_color=COLORS["success_text"] if receipt.get("result_status") == "PASS" else COLORS["danger_text"],
            )
        else:
            self.lbl_tile_correct.configure(text="Hidden")
            self.lbl_tile_wrong.configure(text="Hidden")
            self.lbl_tile_time.configure(text=dur_str)
            self.lbl_tile_score.configure(text="Recorded")

        lines = [
            f"Candidate : {receipt.get('name', '-')} ({receipt.get('roll_number', '-')})   |   Submission Reason : {reason}",
            f"Attempted : {receipt.get('attempted', 0)} / {receipt.get('total_questions', 0)}   |   Unattempted : {receipt.get('unattempted', 0)}   |   Violations : {receipt.get('violations', 0)} / 3   |   Submitted At : {receipt.get('submitted_at', '-')}",
        ]
        if receipt.get("show_score", False):
            lines.append(
                f"Summary   : {receipt.get('correct', 0)} Correct, {receipt.get('wrong', 0)} Wrong, {receipt.get('unattempted', 0)} Unattempted  |  Percentage: {receipt.get('percentage', 0)}%  |  Time Taken: {dur_str}"
            )
        self.lbl_res_details.configure(text="\n".join(lines))

        for child in self.res_breakdown_scroll.winfo_children():
            child.destroy()

        breakdown = receipt.get("question_breakdown") or []
        if not breakdown:
            ctk.CTkLabel(
                self.res_breakdown_scroll,
                text="Detailed per-question breakdown is disabled or unavailable for this session.",
                font=FONTS["small"],
                text_color=COLORS["text_muted"],
            ).grid(row=0, column=0, padx=12, pady=18)
        else:
            for idx, item in enumerate(breakdown, start=1):
                row = ctk.CTkFrame(
                    self.res_breakdown_scroll,
                    fg_color=COLORS["bg_card"],
                    border_color=COLORS["border"],
                    border_width=1,
                    corner_radius=8,
                )
                row.grid(row=idx - 1, column=0, sticky="ew", padx=6, pady=4)
                row.grid_columnconfigure(0, weight=1)

                top = ctk.CTkFrame(row, fg_color="transparent")
                top.grid(row=0, column=0, sticky="ew", padx=12, pady=(8, 4))
                ctk.CTkLabel(
                    top,
                    text=f"#{idx} ({item.get('question_id', '')})  •  {item.get('topic', 'General')}  •  Selected: {item.get('selected', '-')}",
                    font=FONTS["small_bold"],
                    text_color=COLORS["primary_dark"],
                ).pack(side="left")

                status = item.get("status", "UNATTEMPTED")
                pill_style = "PASS" if status == "CORRECT" else "FAIL" if status == "WRONG" else "IDLE"
                pill_txt = "✓ CORRECT" if status == "CORRECT" else "✕ WRONG" if status == "WRONG" else "UNATTEMPTED"
                create_status_pill(top, pill_txt, pill_style).pack(side="right")

                q_snip = item.get("question", "")
                if q_snip:
                    ctk.CTkLabel(
                        row,
                        text=q_snip,
                        font=FONTS["small"],
                        text_color=COLORS["text_primary"],
                        anchor="w",
                        justify="left",
                        wraplength=760,
                    ).grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 3))

                reason_txt = item.get("student_reason", "")
                ctk.CTkLabel(
                    row,
                    text=f"Your Reason: {reason_txt if reason_txt else '(None entered)'}",
                    font=FONTS["small"],
                    text_color=COLORS["text_secondary"],
                    anchor="w",
                    justify="left",
                    wraplength=760,
                ).grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 8))

        self.result_container.tkraise()
