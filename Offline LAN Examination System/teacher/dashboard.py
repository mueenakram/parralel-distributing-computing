"""
teacher/dashboard.py - Teacher Admin Dashboard main CustomTkinter application.

Provides sidebar navigation across Overview, Question Bank Upload & Validation,
Live Student Monitoring, Results & Analytics, and Server/Security Settings.
"""

from __future__ import annotations

import os
from tkinter import filedialog, messagebox
from typing import Any, Dict, Optional
import customtkinter as ctk

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

from teacher.monitoring import LiveMonitoringView
from teacher.results import ResultsAnalyticsView
from ui_theme import (
    COLORS,
    FONTS,
    KpiCard,
    create_card,
    create_status_pill,
    init_ctk_theme,
    update_status_pill,
)


class TeacherDashboardApp(ctk.CTk):
    """Main Teacher Control Center window for SecureExam."""

    def __init__(self, server: Any, base_dir: str) -> None:
        init_ctk_theme()
        super().__init__()
        self.server = server
        self.base_dir = base_dir
        self.data_dir = os.path.join(base_dir, "data")
        self.results_dir = os.path.join(base_dir, "results")

        self.title("SecureExam – Teacher Admin Dashboard (CSC-334 LAN Exam System)")
        self.geometry("1360x840")
        self.minsize(1160, 720)
        self.configure(fg_color=COLORS["bg_app"])

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self._active_tab = "overview"
        self._nav_buttons: Dict[str, ctk.CTkButton] = {}
        self._views: Dict[str, ctk.CTkFrame] = {}
        self._after_id: Optional[str] = None
        self._last_log_sig: Optional[tuple] = None
        self._last_cohort_sig: Optional[tuple] = None

        self._build_sidebar()
        self._build_topbar()
        self._build_main_container()

        # Auto-load sample question bank if available for rapid startup
        sample_xlsx = os.path.join(self.data_dir, "questions.xlsx")
        if os.path.isfile(sample_xlsx):
            self._load_question_file(sample_xlsx, silent=True)

        self.select_tab("overview")
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._poll_server_state()

    # ------------------------------------------------------------------ #
    # Layout Construction                                                #
    # ------------------------------------------------------------------ #
    def _build_sidebar(self) -> None:
        sidebar = ctk.CTkFrame(
            self, fg_color=COLORS["sidebar_bg"], width=246, corner_radius=0
        )
        sidebar.grid(row=0, column=0, rowspan=2, sticky="nsew")
        sidebar.grid_propagate(False)
        sidebar.grid_rowconfigure(7, weight=1)

        # Brand block
        brand = ctk.CTkFrame(sidebar, fg_color="transparent")
        brand.grid(row=0, column=0, sticky="ew", padx=20, pady=(24, 18))

        ctk.CTkLabel(
            brand,
            text="⛨  SecureExam",
            font=("Segoe UI", 21, "bold"),
            text_color=COLORS["text_white"],
            anchor="w",
        ).pack(anchor="w")
        ctk.CTkLabel(
            brand,
            text="Teacher Admin Console  •  CSC-334",
            font=FONTS["small"],
            text_color="#93C5FD",
            anchor="w",
        ).pack(anchor="w", pady=(2, 0))

        divider = ctk.CTkFrame(sidebar, fg_color="#1E3A8A", height=1)
        divider.grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 14))

        nav_items = [
            ("overview", "▣  Overview"),
            ("questions", "☰  Question Bank"),
            ("monitoring", "◉  Live Monitoring"),
            ("results", "▤  Results & Analytics"),
            ("security", "⛭  Server & Security"),
        ]
        for idx, (key, label) in enumerate(nav_items, start=2):
            btn = ctk.CTkButton(
                sidebar,
                text=label,
                anchor="w",
                height=44,
                corner_radius=10,
                font=FONTS["body_bold"],
                fg_color="transparent",
                hover_color=COLORS["sidebar_hover"],
                text_color=COLORS["text_sidebar"],
                command=lambda k=key: self.select_tab(k),
            )
            btn.grid(row=idx, column=0, sticky="ew", padx=14, pady=4)
            self._nav_buttons[key] = btn

        # Network Endpoint Box at bottom of sidebar
        net_card = ctk.CTkFrame(
            sidebar,
            fg_color="#15356E",
            border_color="#2563EB",
            border_width=1,
            corner_radius=12,
        )
        net_card.grid(row=8, column=0, sticky="ew", padx=16, pady=18)

        ctk.CTkLabel(
            net_card,
            text="LAN SERVER ENDPOINT",
            font=("Segoe UI", 10, "bold"),
            text_color="#93C5FD",
        ).pack(anchor="w", padx=14, pady=(12, 2))

        self.lbl_sidebar_endpoint = ctk.CTkLabel(
            net_card,
            text=f"{self.server.lan_ip}:{self.server.port}",
            font=("Consolas", 14, "bold"),
            text_color=COLORS["text_white"],
        )
        self.lbl_sidebar_endpoint.pack(anchor="w", padx=14, pady=(0, 4))

        ctk.CTkLabel(
            net_card,
            text="Offline TCP • 30+ Clients Ready",
            font=("Segoe UI", 10),
            text_color="#CBD5E1",
        ).pack(anchor="w", padx=14, pady=(0, 8))

        ctk.CTkButton(
            net_card,
            text="Copy Server IP",
            height=28,
            font=FONTS["small_bold"],
            fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"],
            command=self._copy_server_ip,
        ).pack(fill="x", padx=14, pady=(0, 12))

    def _build_topbar(self) -> None:
        topbar = ctk.CTkFrame(
            self,
            fg_color=COLORS["bg_card"],
            border_color=COLORS["border"],
            border_width=1,
            corner_radius=0,
            height=74,
        )
        topbar.grid(row=0, column=1, sticky="ew")
        topbar.grid_propagate(False)
        topbar.grid_columnconfigure(0, weight=1)

        title_box = ctk.CTkFrame(topbar, fg_color="transparent")
        title_box.grid(row=0, column=0, sticky="w", padx=24, pady=12)

        self.lbl_page_title = ctk.CTkLabel(
            title_box, text="Dashboard Overview", font=FONTS["title"], text_color=COLORS["text_primary"]
        )
        self.lbl_page_title.pack(anchor="w")
        self.lbl_page_subtitle = ctk.CTkLabel(
            title_box,
            text="Real-time examination status, question readiness, and LAN proctoring",
            font=FONTS["small"],
            text_color=COLORS["text_muted"],
        )
        self.lbl_page_subtitle.pack(anchor="w")

        controls = ctk.CTkFrame(topbar, fg_color="transparent")
        controls.grid(row=0, column=1, sticky="e", padx=24, pady=12)

        self.pill_exam_state = create_status_pill(controls, "IDLE", "IDLE")
        self.pill_exam_state.pack(side="left", padx=(0, 12))

        timer_box = ctk.CTkFrame(
            controls,
            fg_color=COLORS["bg_blue_tint"],
            border_color=COLORS["border_blue"],
            border_width=1,
            corner_radius=10,
        )
        timer_box.pack(side="left", padx=(0, 14))
        self.lbl_top_timer = ctk.CTkLabel(
            timer_box,
            text="15:00",
            font=("Consolas", 18, "bold"),
            text_color=COLORS["primary_dark"],
            padx=12,
            pady=4,
        )
        self.lbl_top_timer.pack()

        self.btn_start_resume = ctk.CTkButton(
            controls,
            text="▶ Start Exam",
            width=126,
            height=38,
            fg_color=COLORS["success"],
            hover_color="#15803D",
            font=FONTS["body_bold"],
            command=self._on_start_or_resume,
        )
        self.btn_start_resume.pack(side="left", padx=(0, 8))

        self.btn_pause = ctk.CTkButton(
            controls,
            text="⏸ Pause",
            width=96,
            height=38,
            fg_color=COLORS["warning"],
            hover_color="#B45309",
            font=FONTS["body_bold"],
            command=self._on_pause,
        )
        self.btn_pause.pack(side="left", padx=(0, 8))

        self.btn_end = ctk.CTkButton(
            controls,
            text="⏹ End Exam",
            width=110,
            height=38,
            fg_color=COLORS["danger"],
            hover_color=COLORS["danger_hover"],
            font=FONTS["body_bold"],
            command=self._on_end,
        )
        self.btn_end.pack(side="left", padx=(0, 8))

        self.btn_reset = ctk.CTkButton(
            controls,
            text="↻ New Session",
            width=118,
            height=38,
            fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"],
            font=FONTS["body_bold"],
            command=self._on_reset_session,
        )
        self.btn_reset.pack(side="left")

    def _build_main_container(self) -> None:
        self.main_area = ctk.CTkFrame(self, fg_color="transparent")
        self.main_area.grid(row=1, column=1, sticky="nsew", padx=22, pady=18)
        self.main_area.grid_columnconfigure(0, weight=1)
        self.main_area.grid_rowconfigure(0, weight=1)

        self._views["overview"] = self._build_overview_view()
        self._views["questions"] = self._build_questions_view()
        self._views["monitoring"] = LiveMonitoringView(self.main_area, self.server)
        self._views["results"] = ResultsAnalyticsView(self.main_area, self.server, self.results_dir)
        self._views["security"] = self._build_security_view()

        for view in self._views.values():
            view.grid(row=0, column=0, sticky="nsew")

    # ------------------------------------------------------------------ #
    # Overview View                                                      #
    # ------------------------------------------------------------------ #
    def _build_overview_view(self) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(self.main_area, fg_color="transparent")
        frame.grid_columnconfigure(0, weight=3)
        frame.grid_columnconfigure(1, weight=2)
        frame.grid_rowconfigure(1, weight=1)

        # KPI Strip
        kpis = ctk.CTkFrame(frame, fg_color="transparent")
        kpis.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 14))
        for col in range(4):
            kpis.grid_columnconfigure(col, weight=1, uniform="ov_kpi")

        self.kpi_questions = KpiCard(kpis, "QUESTION BANK", "0", "Upload .xlsx to begin", COLORS["primary"])
        self.kpi_questions.grid(row=0, column=0, sticky="ew", padx=(0, 8))

        self.kpi_connected = KpiCard(kpis, "CONNECTED STUDENTS", "0", "0 In Progress • 0 Waiting", COLORS["accent"])
        self.kpi_connected.grid(row=0, column=1, sticky="ew", padx=4)

        self.kpi_submitted = KpiCard(kpis, "COMPLETED / SUBMITTED", "0", "Mean Score: 0.0%", COLORS["success"])
        self.kpi_submitted.grid(row=0, column=2, sticky="ew", padx=4)

        self.kpi_alerts = KpiCard(kpis, "INTEGRITY VIOLATIONS", "0", "0 Auto-Terminated (3/3)", COLORS["danger"])
        self.kpi_alerts.grid(row=0, column=3, sticky="ew", padx=(8, 0))

        # Left column: Exam Configuration & Activity Feed
        left_col = ctk.CTkFrame(frame, fg_color="transparent")
        left_col.grid(row=1, column=0, sticky="nsew", padx=(0, 10))
        left_col.grid_columnconfigure(0, weight=1)
        left_col.grid_rowconfigure(1, weight=1)

        cfg_card = create_card(left_col)
        cfg_card.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        cfg_card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            cfg_card,
            text="Examination Setup & Timing Controls",
            font=FONTS["section"],
            text_color=COLORS["text_primary"],
        ).grid(row=0, column=0, columnspan=3, sticky="w", padx=18, pady=(14, 10))

        ctk.CTkLabel(cfg_card, text="Exam Title:", font=FONTS["body_bold"], text_color=COLORS["text_secondary"]).grid(
            row=1, column=0, sticky="w", padx=(18, 10), pady=6
        )
        self.entry_exam_title = ctk.CTkEntry(cfg_card, font=FONTS["body"], height=34)
        self.entry_exam_title.insert(0, self.server.exam_title)
        self.entry_exam_title.grid(row=1, column=1, sticky="ew", padx=(0, 10), pady=6)

        ctk.CTkButton(
            cfg_card,
            text="Save Title",
            width=105,
            height=34,
            fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"],
            font=FONTS["small_bold"],
            command=self._apply_exam_title,
        ).grid(row=1, column=2, padx=(0, 18), pady=6)

        ctk.CTkLabel(
            cfg_card, text="Duration (mins):", font=FONTS["body_bold"], text_color=COLORS["text_secondary"]
        ).grid(row=2, column=0, sticky="w", padx=(18, 10), pady=6)

        dur_row = ctk.CTkFrame(cfg_card, fg_color="transparent")
        dur_row.grid(row=2, column=1, sticky="ew", padx=(0, 10), pady=6)
        self.entry_duration = ctk.CTkEntry(dur_row, width=90, font=FONTS["mono_bold"], height=34)
        self.entry_duration.insert(0, str(self.server.duration_minutes))
        self.entry_duration.pack(side="left", padx=(0, 8))

        for preset in (5, 15, 30, 60):
            ctk.CTkButton(
                dur_row,
                text=f"{preset}m",
                width=46,
                height=30,
                fg_color=COLORS["bg_blue_tint"],
                hover_color=COLORS["bg_blue_soft"],
                text_color=COLORS["primary_dark"],
                font=FONTS["small_bold"],
                command=lambda p=preset: self._set_duration_preset(p),
            ).pack(side="left", padx=3)

        ctk.CTkButton(
            cfg_card,
            text="Apply Timer",
            width=105,
            height=34,
            fg_color=COLORS["primary_dark"],
            hover_color=COLORS["sidebar_hover"],
            font=FONTS["small_bold"],
            command=self._apply_duration,
        ).grid(row=2, column=2, padx=(0, 18), pady=6)

        quick_row = ctk.CTkFrame(cfg_card, fg_color="transparent")
        quick_row.grid(row=3, column=0, columnspan=3, sticky="ew", padx=18, pady=(8, 16))
        ctk.CTkButton(
            quick_row,
            text="Upload PPT / PDF / Word / Excel",
            height=36,
            fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"],
            font=FONTS["body_bold"],
            command=self._browse_and_load_questions,
        ).pack(side="left", padx=(0, 10))
        ctk.CTkButton(
            quick_row,
            text="Open Live Monitoring",
            height=36,
            fg_color=COLORS["bg_blue_tint"],
            hover_color=COLORS["bg_blue_soft"],
            text_color=COLORS["primary_dark"],
            border_color=COLORS["border_blue"],
            border_width=1,
            font=FONTS["body_bold"],
            command=lambda: self.select_tab("monitoring"),
        ).pack(side="left")

        # Live Activity Feed Card
        feed_card = create_card(left_col)
        feed_card.grid(row=1, column=0, sticky="nsew")
        feed_card.grid_columnconfigure(0, weight=1)
        feed_card.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(
            feed_card,
            text="Live Network & Examination Event Log",
            font=FONTS["section"],
            text_color=COLORS["text_primary"],
        ).grid(row=0, column=0, sticky="w", padx=18, pady=(14, 6))

        self.activity_textbox = ctk.CTkTextbox(
            feed_card,
            font=FONTS["mono"],
            fg_color=COLORS["bg_subtle"],
            text_color=COLORS["text_primary"],
            border_color=COLORS["border"],
            border_width=1,
            corner_radius=8,
            state="disabled",
        )
        self.activity_textbox.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 16))

        # Right column: Live Cohort Chart + LAN Instructions
        right_col = ctk.CTkFrame(frame, fg_color="transparent")
        right_col.grid(row=1, column=1, sticky="nsew")
        right_col.grid_columnconfigure(0, weight=1)
        right_col.grid_rowconfigure(0, weight=1)

        chart_card = create_card(right_col)
        chart_card.grid(row=0, column=0, sticky="nsew", pady=(0, 12))
        chart_card.grid_columnconfigure(0, weight=1)
        chart_card.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(
            chart_card,
            text="Live Cohort Status Overview",
            font=FONTS["section"],
            text_color=COLORS["text_primary"],
        ).grid(row=0, column=0, sticky="w", padx=18, pady=(14, 4))

        self.fig_overview = Figure(figsize=(4.2, 3.0), dpi=100, facecolor="#FFFFFF")
        self.ax_overview = self.fig_overview.add_subplot(111)
        self.canvas_overview = FigureCanvasTkAgg(self.fig_overview, master=chart_card)
        self.canvas_overview.get_tk_widget().grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))

        guide_card = create_card(
            right_col, fg_color=COLORS["bg_blue_tint"], border_color=COLORS["border_blue"]
        )
        guide_card.grid(row=1, column=0, sticky="ew")

        ctk.CTkLabel(
            guide_card,
            text="Student LAN Connection Instructions",
            font=FONTS["subhead"],
            text_color=COLORS["primary_dark"],
        ).pack(anchor="w", padx=16, pady=(12, 4))

        guide_text = (
            f"1. Ensure Teacher and Student PCs are on the same local Wi-Fi or Ethernet LAN.\n"
            f"2. Students launch `python client.py` and enter:\n"
            f"      Server IP: {self.server.lan_ip}     Port: {self.server.port}\n"
            f"3. Validate the Excel question bank, then click 'Start Exam' to push randomized MCQs."
        )
        ctk.CTkLabel(
            guide_card,
            text=guide_text,
            font=FONTS["small"],
            text_color=COLORS["text_primary"],
            justify="left",
            wraplength=420,
        ).pack(anchor="w", padx=16, pady=(0, 14))

        return frame

    # ------------------------------------------------------------------ #
    # Question Bank View                                                 #
    # ------------------------------------------------------------------ #
    def _build_questions_view(self) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(self.main_area, fg_color="transparent")
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(2, weight=1)

        action_card = create_card(frame)
        action_card.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        action_card.grid_columnconfigure(0, weight=1)

        self.lbl_qfile = ctk.CTkLabel(
            action_card,
            text="No question bank or source document loaded.",
            font=FONTS["body_bold"],
            text_color=COLORS["text_primary"],
            anchor="w",
            justify="left",
            wraplength=420,
        )
        self.lbl_qfile.grid(row=0, column=0, sticky="ew", padx=18, pady=14)

        btns = ctk.CTkFrame(action_card, fg_color="transparent")
        btns.grid(row=0, column=1, padx=16, pady=12, sticky="e")

        ctk.CTkLabel(
            btns,
            text="Auto-MCQs:",
            font=FONTS["small_bold"],
            text_color=COLORS["text_secondary"],
        ).pack(side="left", padx=(0, 4))

        self.max_gen_var = ctk.StringVar(value="15")
        self.opt_max_gen = ctk.CTkOptionMenu(
            btns,
            values=["10", "15", "20", "30", "All"],
            variable=self.max_gen_var,
            width=74,
            height=34,
            fg_color=COLORS["bg_blue_tint"],
            button_color=COLORS["primary"],
            button_hover_color=COLORS["primary_hover"],
            text_color=COLORS["primary_dark"],
            font=FONTS["small_bold"],
        )
        self.opt_max_gen.pack(side="left", padx=(0, 8))

        self.btn_load_sample = ctk.CTkButton(
            btns,
            text="Sample Bank",
            height=36,
            width=105,
            fg_color=COLORS["bg_blue_tint"],
            hover_color=COLORS["bg_blue_soft"],
            text_color=COLORS["primary_dark"],
            border_color=COLORS["border_blue"],
            border_width=1,
            font=FONTS["body_bold"],
            command=self._load_default_sample,
        )
        self.btn_load_sample.pack(side="left", padx=(0, 6))

        self.btn_upload_xlsx = ctk.CTkButton(
            btns,
            text="Upload PPT / PDF / Word / Excel",
            height=36,
            fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"],
            font=FONTS["body_bold"],
            command=self._browse_and_load_questions,
        )
        self.btn_upload_xlsx.pack(side="left", padx=(0, 6))

        self.btn_export_qbank = ctk.CTkButton(
            btns,
            text="Save as Excel",
            height=36,
            width=110,
            fg_color=COLORS["bg_blue_tint"],
            hover_color=COLORS["bg_blue_soft"],
            text_color=COLORS["primary_dark"],
            border_color=COLORS["border_blue"],
            border_width=1,
            font=FONTS["body_bold"],
            command=self._export_question_bank_excel,
        )
        self.btn_export_qbank.pack(side="left", padx=(0, 6))

        self.btn_revalidate = ctk.CTkButton(
            btns,
            text="Re-Generate / Validate",
            height=36,
            fg_color=COLORS["primary_dark"],
            hover_color=COLORS["sidebar_hover"],
            font=FONTS["body_bold"],
            command=self._revalidate_current_questions,
        )
        self.btn_revalidate.pack(side="left")

        # Validation Status Banner
        self.val_card = create_card(frame)
        self.val_card.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        self.val_card.grid_columnconfigure(0, weight=1)

        self.lbl_val_status = ctk.CTkLabel(
            self.val_card,
            text="Upload an Excel MCQ sheet OR a PPT / PDF / Word document to automatically prepare technical MCQs.",
            font=FONTS["body_bold"],
            text_color=COLORS["text_secondary"],
            anchor="w",
            justify="left",
        )
        self.lbl_val_status.grid(row=0, column=0, sticky="ew", padx=18, pady=12)

        # Question Table Preview
        preview_card = create_card(frame)
        preview_card.grid(row=2, column=0, sticky="nsew")
        preview_card.grid_columnconfigure(0, weight=1)
        preview_card.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(
            preview_card,
            text="Validated Question Bank Preview (Answer Keys Never Transmitted to Students)",
            font=FONTS["section"],
            text_color=COLORS["text_primary"],
        ).grid(row=0, column=0, sticky="w", padx=18, pady=(14, 8))

        self.questions_scroll = ctk.CTkScrollableFrame(preview_card, fg_color=COLORS["bg_subtle"])
        self.questions_scroll.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 14))
        self.questions_scroll.grid_columnconfigure(0, weight=1)

        return frame

    # ------------------------------------------------------------------ #
    # Server & Security Settings View                                    #
    # ------------------------------------------------------------------ #
    def _build_security_view(self) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(self.main_area, fg_color="transparent")
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_columnconfigure(1, weight=1)
        frame.grid_rowconfigure(0, weight=1)

        left_card = create_card(frame)
        left_card.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        left_card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            left_card,
            text="Security & Assessment Policies",
            font=FONTS["section"],
            text_color=COLORS["text_primary"],
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=20, pady=(18, 12))

        ctk.CTkLabel(
            left_card, text="Teacher Kiosk Exit Passcode:", font=FONTS["body_bold"], text_color=COLORS["text_secondary"]
        ).grid(row=1, column=0, sticky="w", padx=(20, 12), pady=10)
        self.entry_passcode = ctk.CTkEntry(left_card, font=FONTS["mono_bold"], height=36)
        self.entry_passcode.insert(0, self.server.teacher_exit_passcode)
        self.entry_passcode.grid(row=1, column=1, sticky="ew", padx=(0, 20), pady=10)

        ctk.CTkLabel(
            left_card, text="Pass Threshold (%):", font=FONTS["body_bold"], text_color=COLORS["text_secondary"]
        ).grid(row=2, column=0, sticky="w", padx=(20, 12), pady=10)
        self.entry_pass_pct = ctk.CTkEntry(left_card, font=FONTS["mono_bold"], height=36)
        self.entry_pass_pct.insert(0, str(int(self.server.pass_percentage)))
        self.entry_pass_pct.grid(row=2, column=1, sticky="ew", padx=(0, 20), pady=10)

        self.show_score_var = ctk.BooleanVar(value=self.server.show_score_to_student)
        ctk.CTkSwitch(
            left_card,
            text="Show graded score on Student Submission Receipt (never sends answer keys)",
            variable=self.show_score_var,
            font=FONTS["body"],
            progress_color=COLORS["primary"],
            command=self._save_security_settings,
        ).grid(row=3, column=0, columnspan=2, sticky="w", padx=20, pady=12)

        ctk.CTkButton(
            left_card,
            text="Save Policy Settings",
            height=38,
            fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"],
            font=FONTS["body_bold"],
            command=self._save_security_settings,
        ).grid(row=4, column=0, columnspan=2, sticky="w", padx=20, pady=(6, 20))

        info_box = ctk.CTkFrame(
            left_card,
            fg_color=COLORS["bg_blue_tint"],
            border_color=COLORS["border_blue"],
            border_width=1,
            corner_radius=10,
        )
        info_box.grid(row=5, column=0, columnspan=2, sticky="ew", padx=20, pady=(0, 20))
        ctk.CTkLabel(
            info_box,
            text="Teacher-Authorized Exit Shortcut on Student Terminals",
            font=FONTS["subhead"],
            text_color=COLORS["primary_dark"],
        ).pack(anchor="w", padx=14, pady=(12, 4))
        ctk.CTkLabel(
            info_box,
            text=(
                "Press Ctrl+Shift+Q (or click 'Teacher Exit') on any locked student terminal "
                "and enter the Teacher Passcode above to safely close kiosk mode without altering OS settings."
            ),
            font=FONTS["small"],
            text_color=COLORS["text_primary"],
            justify="left",
            wraplength=440,
        ).pack(anchor="w", padx=14, pady=(0, 12))

        # Right card: Anti-cheating & Protocol Architecture summary
        right_card = create_card(frame)
        right_card.grid(row=0, column=1, sticky="nsew")
        right_card.grid_columnconfigure(0, weight=1)
        right_card.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(
            right_card,
            text="Active Anti-Cheating & Protocol Architecture",
            font=FONTS["section"],
            text_color=COLORS["text_primary"],
        ).grid(row=0, column=0, sticky="w", padx=20, pady=(18, 8))

        sec_scroll = ctk.CTkScrollableFrame(right_card, fg_color="transparent")
        sec_scroll.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 14))
        sec_scroll.grid_columnconfigure(0, weight=1)

        bullets = [
            ("1. Full-Screen Kiosk Mode", "Student exam locks fullscreen topmost and blocks window close controls."),
            ("2. Focus-Out Detection", "Detects focus loss away from the exam application window."),
            ("3. Window-Switch Reporting", "Monitors foreground window changes (Alt+Tab/Win) and reports VIOLATIONs."),
            ("4. Keyboard & Clipboard Guard", "Intercepts Copy/Paste/Cut/F-keys and clears clipboard without OS changes."),
            ("5. Randomized Questions & Options", "Each student receives uniquely shuffled questions and option labels."),
            ("6. Server-Authoritative Timer", "Countdown is enforced by server monotonic clock; local clock tampering fails."),
            ("7. Single-Session Enforcement", "Duplicate roll number logins are rejected while an active session exists."),
            ("8. 3-Strike Auto-Submit Policy", "On the 3rd recorded violation, the client automatically submits & locks."),
            ("9. Framed TCP Wire Protocol", "10-byte zfill length header + UTF-8 JSON with threading locks."),
        ]
        for idx, (title, desc) in enumerate(bullets):
            row = ctk.CTkFrame(sec_scroll, fg_color=COLORS["bg_subtle"], corner_radius=8)
            row.grid(row=idx, column=0, sticky="ew", padx=6, pady=3)
            ctk.CTkLabel(
                row, text=title, font=FONTS["small_bold"], text_color=COLORS["primary_dark"], anchor="w"
            ).pack(anchor="w", padx=12, pady=(6, 0))
            ctk.CTkLabel(
                row, text=desc, font=FONTS["small"], text_color=COLORS["text_secondary"], anchor="w", wraplength=440
            ).pack(anchor="w", padx=12, pady=(0, 6))

        return frame

    # ------------------------------------------------------------------ #
    # Navigation & Actions                                               #
    # ------------------------------------------------------------------ #
    def select_tab(self, key: str) -> None:
        self._active_tab = key
        for btn_key, btn in self._nav_buttons.items():
            if btn_key == key:
                btn.configure(fg_color=COLORS["sidebar_active"], text_color=COLORS["text_white"])
            else:
                btn.configure(fg_color="transparent", text_color=COLORS["text_sidebar"])

        titles = {
            "overview": ("Dashboard Overview", "Real-time examination status, question readiness, and LAN proctoring"),
            "questions": ("Question Bank Management", "Upload and validate Excel (.xlsx) MCQs and answer keys"),
            "monitoring": ("Live Student Monitoring", "Track connected clients, IP addresses, progress, and violations"),
            "results": ("Results & Analytics", "Automated grading summary, visual charts, and Excel/CSV export"),
            "security": ("Server & Security Policies", "Teacher override passcode, pass thresholds, and anti-cheating spec"),
        }
        title, sub = titles[key]
        self.lbl_page_title.configure(text=title)
        self.lbl_page_subtitle.configure(text=sub)
        self._views[key].tkraise()

        if key == "monitoring":
            self._views["monitoring"].refresh()
        elif key == "results":
            self._views["results"].refresh()

    def _copy_server_ip(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(self.server.lan_ip)
        messagebox.showinfo("Copied", f"Server LAN IP copied to clipboard:\n{self.server.lan_ip}")

    def _set_duration_preset(self, minutes: int) -> None:
        self.entry_duration.delete(0, "end")
        self.entry_duration.insert(0, str(minutes))
        self._apply_duration()

    def _apply_exam_title(self) -> None:
        title = self.entry_exam_title.get().strip()
        if not title:
            messagebox.showwarning("Invalid Title", "Exam title cannot be empty.")
            return
        self.server.set_exam_title(title)
        messagebox.showinfo("Saved", f"Exam title updated to:\n{title}")

    def _apply_duration(self) -> None:
        raw = self.entry_duration.get().strip()
        try:
            minutes = int(raw)
            if minutes < 1 or minutes > 300:
                raise ValueError
        except ValueError:
            messagebox.showwarning("Invalid Duration", "Enter a whole number of minutes between 1 and 300.")
            return
        ok, msg = self.server.set_duration_minutes(minutes)
        if not ok:
            messagebox.showwarning("Cannot Update Duration", msg)

    def _save_security_settings(self) -> None:
        passcode = self.entry_passcode.get().strip()
        if len(passcode) < 4:
            messagebox.showwarning("Invalid Passcode", "Teacher override passcode must be at least 4 characters.")
            return
        try:
            pass_pct = float(self.entry_pass_pct.get().strip())
            if not (0 <= pass_pct <= 100):
                raise ValueError
        except ValueError:
            messagebox.showwarning("Invalid Pass Threshold", "Enter a pass percentage between 0 and 100.")
            return

        self.server.update_security_settings(
            passcode=passcode,
            pass_percentage=pass_pct,
            show_score_to_student=bool(self.show_score_var.get()),
        )
        messagebox.showinfo("Settings Saved", "Security and grading policies updated.")

    def _browse_and_load_questions(self) -> None:
        if self.server.get_overview_snapshot()["exam_state"] in {"RUNNING", "PAUSED"}:
            messagebox.showwarning(
                "Exam Active",
                "Cannot upload a new document or question bank while an examination is RUNNING or PAUSED.\n"
                "End the examination or click 'New Session' first.",
            )
            return
        path = filedialog.askopenfilename(
            title="Select Study Document or Question Bank (PPT / PDF / Word / Excel)",
            initialdir=self.data_dir if os.path.isdir(self.data_dir) else self.base_dir,
            filetypes=[
                ("All Supported Files", "*.pptx *.pdf *.docx *.xlsx *.xls"),
                ("PowerPoint Presentations", "*.pptx"),
                ("PDF Documents", "*.pdf"),
                ("Word Documents", "*.docx"),
                ("Excel Spreadsheets", "*.xlsx *.xls"),
            ],
        )
        if path:
            self._load_question_file(path, silent=False)

    def _export_question_bank_excel(self) -> None:
        if self.server.question_manager.question_count == 0:
            messagebox.showinfo("Empty Bank", "Load or generate questions first before saving to Excel.")
            return
        path = filedialog.asksaveasfilename(
            title="Save Question Bank as Excel",
            initialdir=self.data_dir if os.path.isdir(self.data_dir) else self.base_dir,
            initialfile="generated_questions.xlsx",
            defaultextension=".xlsx",
            filetypes=[("Excel Workbook", "*.xlsx")],
        )
        if not path:
            return
        saved = self.server.export_active_question_bank(path)
        messagebox.showinfo("Saved", f"Question bank exported to:\n{saved}")

    def _remove_single_question(self, question_id: str) -> None:
        if self.server.get_overview_snapshot()["exam_state"] in {"RUNNING", "PAUSED"}:
            messagebox.showwarning("Exam Active", "Cannot remove questions while exam is running or paused.")
            return
        ok, report = self.server.remove_question(question_id)
        if ok and report is not None:
            self._render_question_report(True, report, silent=True)

    def _get_max_questions_setting(self) -> int:
        raw = self.max_gen_var.get().strip()
        if raw.lower() == "all":
            return 0
        try:
            return max(1, int(raw))
        except ValueError:
            return 15

    def _load_default_sample(self) -> None:
        sample = os.path.join(self.data_dir, "questions.xlsx")
        if not os.path.isfile(sample):
            messagebox.showerror("Missing Sample", f"Sample file not found at:\n{sample}")
            return
        self._load_question_file(sample, silent=False)

    def _revalidate_current_questions(self) -> None:
        src = self.server.question_manager.source_path
        if not src:
            messagebox.showinfo("No File", "Upload a PPT, PDF, Word, or Excel file first.")
            return
        self._load_question_file(src, silent=False)

    def _load_question_file(self, filepath: str, silent: bool = False) -> None:
        if self.server.get_overview_snapshot()["exam_state"] in {"RUNNING", "PAUSED"}:
            if not silent:
                messagebox.showwarning(
                    "Exam Active",
                    "Cannot change or reload the question bank while an examination is RUNNING or PAUSED.\n"
                    "End the examination or click 'New Session' first.",
                )
            return

        ok, report = self.server.load_question_bank(filepath, max_questions=self._get_max_questions_setting())
        self.lbl_qfile.configure(text=f"Source: {filepath}")
        self._render_question_report(ok, report, silent=silent)

    def _render_question_report(self, ok: bool, report: Any, silent: bool = False) -> None:
        for child in self.questions_scroll.winfo_children():
            child.destroy()

        if ok:
            is_auto = getattr(report, "source_mode", "structured_excel") == "auto_generated"
            prefix = "✓ AUTO-GENERATED READY" if is_auto else "✓ VALIDATED"
            self.val_card.configure(fg_color=COLORS["success_bg"], border_color=COLORS["success"])
            self.lbl_val_status.configure(
                text=(
                    f"{prefix}: {report.valid_count} technical MCQs ready  |  "
                    f"Total Marks: {report.total_marks}  |  Click 'Start Exam' to push to students."
                ),
                text_color=COLORS["success_text"],
            )
            for idx, q in enumerate(report.questions):
                q_card = ctk.CTkFrame(
                    self.questions_scroll,
                    fg_color=COLORS["bg_card"],
                    border_color=COLORS["border"],
                    border_width=1,
                    corner_radius=8,
                )
                q_card.grid(row=idx, column=0, sticky="ew", padx=4, pady=4)
                q_card.grid_columnconfigure(0, weight=1)

                top = ctk.CTkFrame(q_card, fg_color="transparent")
                top.grid(row=0, column=0, sticky="ew", padx=12, pady=(8, 4))
                ctk.CTkLabel(
                    top,
                    text=f"{q.question_id}  •  {q.topic}  •  {q.marks:g} mark(s)",
                    font=FONTS["small_bold"],
                    text_color=COLORS["primary"],
                ).pack(side="left")
                ctk.CTkButton(
                    top,
                    text="✕",
                    width=26,
                    height=22,
                    fg_color=COLORS["danger_bg"],
                    hover_color="#FECACA",
                    text_color=COLORS["danger_text"],
                    font=FONTS["small_bold"],
                    command=lambda qid=q.question_id: self._remove_single_question(qid),
                ).pack(side="right", padx=(6, 0))
                create_status_pill(top, f"Key: {q.correct_option}", "PASS").pack(side="right")

                ctk.CTkLabel(
                    q_card,
                    text=q.question_text,
                    font=FONTS["body_bold"],
                    text_color=COLORS["text_primary"],
                    anchor="w",
                    justify="left",
                    wraplength=880,
                ).grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 4))

                opts_text = "   |   ".join(f"{k}) {v}" for k, v in q.options.items())
                ctk.CTkLabel(
                    q_card,
                    text=opts_text,
                    font=FONTS["small"],
                    text_color=COLORS["text_secondary"],
                    anchor="w",
                    justify="left",
                    wraplength=880,
                ).grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 8))

            if not silent:
                title = "Technical Quiz Generated" if is_auto else "Question Bank Validated"
                messagebox.showinfo(
                    title,
                    f"Prepared {report.valid_count} technical MCQs ({report.total_marks} total marks).\n"
                    "You can review or remove items here before starting the exam.",
                )
        else:
            self.val_card.configure(fg_color=COLORS["danger_bg"], border_color=COLORS["danger"])
            self.lbl_val_status.configure(
                text=f"✕ VALIDATION / GENERATION FAILED: Found {len(report.issues)} issue(s). Check details below.",
                text_color=COLORS["danger_text"],
            )
            for idx, issue in enumerate(report.issues):
                err_row = ctk.CTkFrame(
                    self.questions_scroll,
                    fg_color=COLORS["danger_bg"],
                    border_color=COLORS["danger"],
                    border_width=1,
                    corner_radius=8,
                )
                err_row.grid(row=idx, column=0, sticky="ew", padx=4, pady=3)
                loc = f"Row {issue.row_number}" if issue.row_number > 0 else "File"
                ctk.CTkLabel(
                    err_row,
                    text=f"[{loc} • {issue.field}]  {issue.message}",
                    font=FONTS["body"],
                    text_color=COLORS["danger_text"],
                    anchor="w",
                ).pack(anchor="w", padx=12, pady=8)

            if not silent:
                messagebox.showerror(
                    "Question Bank Error",
                    f"Found {len(report.issues)} issue(s) processing this file. Check Question Bank tab for details.",
                )

    def _on_start_or_resume(self) -> None:
        state = self.server.get_overview_snapshot()["exam_state"]
        if state == "PAUSED":
            ok, msg = self.server.resume_exam()
        else:
            ok, msg = self.server.start_exam()
        if not ok:
            messagebox.showwarning("Cannot Start Exam", msg)

    def _on_pause(self) -> None:
        ok, msg = self.server.pause_exam()
        if not ok:
            messagebox.showwarning("Cannot Pause", msg)

    def _on_end(self) -> None:
        if messagebox.askyesno(
            "End Examination",
            "End the examination now for all students and finalize grading?",
        ):
            ok, msg = self.server.end_exam()
            if not ok:
                messagebox.showwarning("Cannot End Exam", msg)

    def _on_reset_session(self) -> None:
        if messagebox.askyesno(
            "Start New Session",
            "Clear current student connections and results to start a fresh examination session?\n"
            "(Export results first if you want to keep them!)",
        ):
            self.server.reset_session()
            self._views["results"].refresh(force=True)
            self._views["monitoring"].refresh()

    # ------------------------------------------------------------------ #
    # Periodic UI Refresh                                                #
    # ------------------------------------------------------------------ #
    def _draw_overview_chart(self, ov: Dict[str, Any]) -> None:
        sig = (
            ov["waiting_count"],
            ov["in_progress_count"],
            ov["paused_count"],
            ov["submitted_count"],
            ov["terminated_count"],
            ov["disconnected_count"],
        )
        if sig == self._last_cohort_sig:
            return
        self._last_cohort_sig = sig

        self.ax_overview.clear()
        self.ax_overview.set_facecolor("#FFFFFF")
        labels = ["Waiting", "In Progress", "Paused", "Submitted", "3-Strike", "Offline"]
        vals = list(sig)
        colors = ["#D97706", "#2563EB", "#64748B", "#16A34A", "#DC2626", "#94A3B8"]

        y = list(range(len(labels)))
        bars = self.ax_overview.barh(y, vals, color=colors, height=0.58)
        self.ax_overview.set_yticks(y)
        self.ax_overview.set_yticklabels(labels, fontsize=9, color="#334155")
        self.ax_overview.invert_yaxis()
        self.ax_overview.grid(axis="x", linestyle="--", alpha=0.4, color="#CBD5E1")
        self.ax_overview.set_axisbelow(True)
        self.ax_overview.spines["top"].set_visible(False)
        self.ax_overview.spines["right"].set_visible(False)
        self.ax_overview.set_xlim(0, max(3, max(vals) + 1))

        for bar in bars:
            w = bar.get_width()
            if w > 0:
                self.ax_overview.text(
                    w + 0.08,
                    bar.get_y() + bar.get_height() / 2,
                    str(int(w)),
                    va="center",
                    fontsize=9,
                    fontweight="bold",
                    color="#0F172A",
                )
        self.fig_overview.tight_layout()
        self.canvas_overview.draw_idle()

    def _poll_server_state(self) -> None:
        if not self.winfo_exists():
            return

        ov = self.server.get_overview_snapshot()
        state = ov["exam_state"]
        update_status_pill(self.pill_exam_state, state, state)

        rem = ov["remaining_seconds"]
        mins, secs = divmod(max(0, rem), 60)
        self.lbl_top_timer.configure(
            text=f"{mins:02d}:{secs:02d}",
            text_color=COLORS["danger"] if (state == "RUNNING" and rem <= 60) else COLORS["primary_dark"],
        )

        # Control button state machine
        if state in {"IDLE", "READY"}:
            self.btn_start_resume.configure(text="▶ Start Exam", state="normal" if ov["question_count"] > 0 else "disabled")
            self.btn_pause.configure(state="disabled")
            self.btn_end.configure(state="disabled")
            self.btn_reset.configure(state="normal" if ov["total_students"] > 0 else "disabled")
        elif state == "RUNNING":
            self.btn_start_resume.configure(text="▶ Running", state="disabled")
            self.btn_pause.configure(state="normal")
            self.btn_end.configure(state="normal")
            self.btn_reset.configure(state="disabled")
        elif state == "PAUSED":
            self.btn_start_resume.configure(text="▶ Resume", state="normal")
            self.btn_pause.configure(state="disabled")
            self.btn_end.configure(state="normal")
            self.btn_reset.configure(state="disabled")
        else:  # ENDED
            self.btn_start_resume.configure(text="▶ Start Exam", state="disabled")
            self.btn_pause.configure(state="disabled")
            self.btn_end.configure(state="disabled")
            self.btn_reset.configure(state="normal")

        qbank_state = "disabled" if state in {"RUNNING", "PAUSED"} else "normal"
        self.btn_load_sample.configure(state=qbank_state)
        self.btn_upload_xlsx.configure(state=qbank_state)
        self.btn_revalidate.configure(state=qbank_state)
        self.opt_max_gen.configure(state=qbank_state)

        # Update Overview KPIs
        self.kpi_questions.set_value(
            str(ov["question_count"]),
            f"Total Marks: {ov['total_marks']:g}  •  {'Validated' if ov['question_count'] > 0 else 'Not Loaded'}",
        )
        self.kpi_connected.set_value(
            str(ov["connected_count"]),
            f"{ov['in_progress_count']} Active • {ov['waiting_count']} Waiting",
        )
        self.kpi_submitted.set_value(
            str(ov["graded_count"]),
            f"Mean Score: {ov['average_percentage']}%",
        )
        self.kpi_alerts.set_value(
            str(ov["total_violations"]),
            f"{ov['terminated_count']} Auto-Terminated (3/3)",
        )

        # Update activity log
        logs = ov["recent_logs"]
        log_sig = tuple(logs)
        if log_sig != self._last_log_sig:
            self._last_log_sig = log_sig
            self.activity_textbox.configure(state="normal")
            self.activity_textbox.delete("1.0", "end")
            self.activity_textbox.insert("1.0", "\n".join(logs) if logs else "Server listening for student connections...")
            self.activity_textbox.see("end")
            self.activity_textbox.configure(state="disabled")

        self._draw_overview_chart(ov)

        if self._active_tab == "monitoring":
            self._views["monitoring"].refresh()
        elif self._active_tab == "results":
            self._views["results"].refresh()

        self._after_id = self.after(700, self._poll_server_state)

    def _on_close(self) -> None:
        state = self.server.get_overview_snapshot()["exam_state"]
        if state in {"RUNNING", "PAUSED"}:
            if not messagebox.askyesno(
                "Exam Active",
                "An examination is currently active. Stop server and exit Teacher Dashboard?",
            ):
                return
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except Exception:
                pass
        self.server.stop()
        self.destroy()
