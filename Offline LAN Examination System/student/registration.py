"""
student/registration.py - Student Registration Portal and Waiting Lobby UI.

Handles student name, roll number, and server endpoint validation before
opening a secure TCP connection to the Teacher Server, then shows a clean
waiting lobby until the Teacher starts the examination.
"""

from __future__ import annotations

import re
from typing import Callable
import customtkinter as ctk

from protocol import DEFAULT_PORT
from ui_theme import COLORS, FONTS, create_card, create_status_pill


ROLL_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-_]{1,24}$")
NAME_PATTERN = re.compile(r"^[A-Za-z][A-Za-z\s.'-]{1,60}$")


class StudentRegistrationView(ctk.CTkFrame):
    """Commercial blue-and-white login/registration & waiting lobby screen."""

    def __init__(
        self,
        parent: ctk.CTkBaseClass,
        on_register: Callable[[str, str, str, int], None],
        on_disconnect: Callable[[], None],
    ) -> None:
        super().__init__(parent, fg_color=COLORS["bg_app"])
        self.on_register = on_register
        self.on_disconnect = on_disconnect

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # Centered container card
        shell = ctk.CTkFrame(
            self,
            fg_color=COLORS["bg_card"],
            border_color=COLORS["border"],
            border_width=1,
            corner_radius=16,
            width=880,
            height=520,
        )
        shell.grid(row=0, column=0, padx=20, pady=20)
        shell.grid_propagate(False)
        shell.grid_columnconfigure(0, weight=4)
        shell.grid_columnconfigure(1, weight=5)
        shell.grid_rowconfigure(0, weight=1)

        # Left Brand & Integrity Policy Column
        left = ctk.CTkFrame(shell, fg_color=COLORS["sidebar_bg"], corner_radius=14)
        left.grid(row=0, column=0, sticky="nsew", padx=(10, 0), pady=10)
        left.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            left,
            text="⛨  SecureExam",
            font=("Segoe UI", 24, "bold"),
            text_color=COLORS["text_white"],
        ).grid(row=0, column=0, sticky="w", padx=26, pady=(30, 4))

        ctk.CTkLabel(
            left,
            text="Student Examination Portal  •  CSC-334",
            font=FONTS["small_bold"],
            text_color="#93C5FD",
        ).grid(row=1, column=0, sticky="w", padx=26, pady=(0, 20))

        rules_card = ctk.CTkFrame(left, fg_color="#16356E", corner_radius=12)
        rules_card.grid(row=2, column=0, sticky="ew", padx=22, pady=8)

        ctk.CTkLabel(
            rules_card,
            text="EXAMINATION SECURITY RULES",
            font=("Segoe UI", 11, "bold"),
            text_color="#93C5FD",
        ).pack(anchor="w", padx=16, pady=(14, 8))

        rules = [
            "• Full-screen kiosk mode locks during the test.",
            "• Switching windows or leaving focus logs a violation.",
            "• Copy/paste & restricted shortcuts are blocked.",
            "• Maximum 3 violations: 3rd violation auto-submits.",
            "• Timer & grading are enforced by the Teacher Server.",
            "• One active session allowed per Roll Number.",
        ]
        for rule in rules:
            ctk.CTkLabel(
                rules_card,
                text=rule,
                font=FONTS["small"],
                text_color="#E2E8F0",
                anchor="w",
                justify="left",
                wraplength=310,
            ).pack(anchor="w", padx=16, pady=3)

        ctk.CTkLabel(
            left,
            text="Offline LAN Mode — No Internet Required",
            font=("Segoe UI", 11),
            text_color="#93C5FD",
        ).grid(row=3, column=0, sticky="sw", padx=26, pady=(24, 18))

        # Right Form / Lobby Container
        self.right_panel = ctk.CTkFrame(shell, fg_color="transparent")
        self.right_panel.grid(row=0, column=1, sticky="nsew", padx=28, pady=24)
        self.right_panel.grid_columnconfigure(0, weight=1)
        self.right_panel.grid_rowconfigure(0, weight=1)

        self._build_form_view()
        self._build_lobby_view()
        self.show_form()

    def _build_form_view(self) -> None:
        self.form_frame = ctk.CTkFrame(self.right_panel, fg_color="transparent")
        self.form_frame.grid(row=0, column=0, sticky="nsew")
        self.form_frame.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            self.form_frame,
            text="Candidate Registration",
            font=FONTS["hero"],
            text_color=COLORS["text_primary"],
        ).grid(row=0, column=0, sticky="w", pady=(8, 2))

        ctk.CTkLabel(
            self.form_frame,
            text="Enter your academic details and the Teacher Server LAN IP to join.",
            font=FONTS["small"],
            text_color=COLORS["text_secondary"],
        ).grid(row=1, column=0, sticky="w", pady=(0, 18))

        # Full Name
        ctk.CTkLabel(
            self.form_frame, text="Full Name", font=FONTS["small_bold"], text_color=COLORS["text_primary"]
        ).grid(row=2, column=0, sticky="w", pady=(0, 4))
        self.entry_name = ctk.CTkEntry(
            self.form_frame, placeholder_text="e.g. Ayesha Khan", height=40, font=FONTS["body"]
        )
        self.entry_name.grid(row=3, column=0, sticky="ew", pady=(0, 12))

        # Roll Number
        ctk.CTkLabel(
            self.form_frame, text="Roll Number", font=FONTS["small_bold"], text_color=COLORS["text_primary"]
        ).grid(row=4, column=0, sticky="w", pady=(0, 4))
        self.entry_roll = ctk.CTkEntry(
            self.form_frame, placeholder_text="e.g. 22K-4012", height=40, font=FONTS["mono_bold"]
        )
        self.entry_roll.grid(row=5, column=0, sticky="ew", pady=(0, 12))

        # Server IP & Port row
        net_row = ctk.CTkFrame(self.form_frame, fg_color="transparent")
        net_row.grid(row=6, column=0, sticky="ew", pady=(0, 12))
        net_row.grid_columnconfigure(0, weight=3)
        net_row.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            net_row, text="Teacher Server IP", font=FONTS["small_bold"], text_color=COLORS["text_primary"]
        ).grid(row=0, column=0, sticky="w", pady=(0, 4))
        ctk.CTkLabel(
            net_row, text="TCP Port", font=FONTS["small_bold"], text_color=COLORS["text_primary"]
        ).grid(row=0, column=1, sticky="w", padx=(10, 0), pady=(0, 4))

        self.entry_ip = ctk.CTkEntry(
            net_row, placeholder_text="192.168.1.10 or 127.0.0.1", height=40, font=FONTS["mono"]
        )
        self.entry_ip.insert(0, "127.0.0.1")
        self.entry_ip.grid(row=1, column=0, sticky="ew")

        self.entry_port = ctk.CTkEntry(net_row, height=40, font=FONTS["mono"])
        self.entry_port.insert(0, str(DEFAULT_PORT))
        self.entry_port.grid(row=1, column=1, sticky="ew", padx=(10, 0))

        self.lbl_error = ctk.CTkLabel(
            self.form_frame,
            text="",
            font=FONTS["small_bold"],
            text_color=COLORS["danger"],
            wraplength=420,
            justify="left",
        )
        self.lbl_error.grid(row=7, column=0, sticky="w", pady=(2, 10))

        self.btn_connect = ctk.CTkButton(
            self.form_frame,
            text="Connect & Verify Registration  →",
            height=44,
            corner_radius=10,
            fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"],
            font=FONTS["section"],
            command=self._validate_and_submit,
        )
        self.btn_connect.grid(row=8, column=0, sticky="ew", pady=(4, 0))

        self.entry_name.bind("<Return>", lambda _e: self._validate_and_submit())
        self.entry_roll.bind("<Return>", lambda _e: self._validate_and_submit())

    def _build_lobby_view(self) -> None:
        self.lobby_frame = ctk.CTkFrame(self.right_panel, fg_color="transparent")
        self.lobby_frame.grid(row=0, column=0, sticky="nsew")
        self.lobby_frame.grid_columnconfigure(0, weight=1)

        pill_row = ctk.CTkFrame(self.lobby_frame, fg_color="transparent")
        pill_row.grid(row=0, column=0, sticky="ew", pady=(18, 10))
        create_status_pill(pill_row, "REGISTERED  •  WAITING IN LOBBY", "WAITING").pack(side="left")

        ctk.CTkLabel(
            self.lobby_frame,
            text="Waiting for Teacher to Start",
            font=FONTS["hero"],
            text_color=COLORS["text_primary"],
        ).grid(row=1, column=0, sticky="w", pady=(6, 4))

        self.lbl_lobby_subtitle = ctk.CTkLabel(
            self.lobby_frame,
            text=(
                "Registration verified! Your MCQ quiz is NOT loading — it will open automatically "
                "once the Teacher clicks 'Start Exam' on the Teacher Dashboard."
            ),
            font=FONTS["body"],
            text_color=COLORS["text_secondary"],
            wraplength=420,
            justify="left",
        )
        self.lbl_lobby_subtitle.grid(row=2, column=0, sticky="w", pady=(0, 18))

        info_card = create_card(
            self.lobby_frame, fg_color=COLORS["bg_blue_tint"], border_color=COLORS["border_blue"]
        )
        info_card.grid(row=3, column=0, sticky="ew", pady=(0, 20))

        self.lbl_lobby_student = ctk.CTkLabel(
            info_card, text="", font=FONTS["section"], text_color=COLORS["primary_dark"], anchor="w"
        )
        self.lbl_lobby_student.pack(anchor="w", padx=18, pady=(14, 4))

        self.lbl_lobby_exam = ctk.CTkLabel(
            info_card, text="", font=FONTS["body"], text_color=COLORS["text_primary"], anchor="w", justify="left"
        )
        self.lbl_lobby_exam.pack(anchor="w", padx=18, pady=(0, 14))

        self.progress = ctk.CTkProgressBar(self.lobby_frame, mode="indeterminate", progress_color=COLORS["primary"])
        self.progress.grid(row=4, column=0, sticky="ew", pady=(0, 18))

        ctk.CTkButton(
            self.lobby_frame,
            text="Disconnect & Leave Lobby",
            height=40,
            fg_color=COLORS["neutral"],
            hover_color="#475569",
            font=FONTS["body_bold"],
            command=self.on_disconnect,
        ).grid(row=5, column=0, sticky="w")

    def show_form(self) -> None:
        self.progress.stop()
        self.btn_connect.configure(state="normal", text="Connect & Verify Registration  →")
        self.form_frame.tkraise()

    def show_lobby(self, name: str, roll: str, exam_title: str, duration_minutes: int) -> None:
        self.lbl_lobby_student.configure(text=f"{name}   •   Roll No: {roll}")
        self.lbl_lobby_exam.configure(
            text=f"Assessment: {exam_title}\nScheduled Duration: {duration_minutes} minutes\n\n"
            "Do not close or switch away once the quiz launches."
        )
        self.lobby_frame.tkraise()
        self.progress.start()

    def set_error(self, message: str) -> None:
        self.btn_connect.configure(state="normal", text="Connect & Verify Registration  →")
        self.lbl_error.configure(text=message)

    def _validate_and_submit(self) -> None:
        name = " ".join(self.entry_name.get().strip().split())
        roll = self.entry_roll.get().strip().upper()
        ip = self.entry_ip.get().strip()
        port_raw = self.entry_port.get().strip()

        if len(name) < 2 or not NAME_PATTERN.match(name):
            self.set_error("Enter a valid full name (letters/spaces only, at least 2 characters).")
            return
        if not ROLL_PATTERN.match(roll):
            self.set_error("Enter a valid Roll Number (2-25 alphanumeric characters, '-' or '_' allowed).")
            return
        if not ip:
            self.set_error("Teacher Server IP address is required.")
            return
        try:
            port = int(port_raw)
            if not (1 <= port <= 65535):
                raise ValueError
        except ValueError:
            self.set_error("TCP Port must be a valid integer between 1 and 65535.")
            return

        self.lbl_error.configure(text="")
        self.btn_connect.configure(state="disabled", text="Connecting to Teacher Server...")
        self.on_register(name, roll, ip, port)
