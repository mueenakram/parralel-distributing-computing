"""
teacher/results.py - Automatic Results Analytics, Charts, and Excel/CSV Export View.

Displays graded student scores, cohort statistics, Matplotlib visualizations
in a clean blue-and-white style, and exports official reports to Excel and CSV.
"""

from __future__ import annotations

import os
from datetime import datetime
from tkinter import filedialog, messagebox
from typing import Any, Dict, List, Optional
import customtkinter as ctk

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

from grading import compute_cohort_statistics, export_results_csv, export_results_excel, format_duration
from ui_theme import (
    COLORS,
    FONTS,
    KpiCard,
    create_card,
    create_status_pill,
)


class ResultsAnalyticsView(ctk.CTkFrame):
    """Teacher Results & Export workspace with live Matplotlib analytics."""

    COL_WEIGHTS = [2, 3, 2, 3, 2, 2, 1, 2, 3]

    def __init__(self, parent: ctk.CTkBaseClass, server: Any, results_dir: str) -> None:
        super().__init__(parent, fg_color="transparent")
        self.server = server
        self.results_dir = results_dir
        self._last_signature: Optional[tuple] = None

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        # 1. Export & Action Header Bar
        bar_card = create_card(self)
        bar_card.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        bar_card.grid_columnconfigure(0, weight=1)

        self.search_var = ctk.StringVar()
        self.search_var.trace_add("write", lambda *_: self.refresh(force=True))

        ctk.CTkEntry(
            bar_card,
            textvariable=self.search_var,
            placeholder_text="Filter graded results by name or roll number...",
            width=300,
            height=36,
            font=FONTS["body"],
        ).grid(row=0, column=0, padx=14, pady=12, sticky="w")

        btn_group = ctk.CTkFrame(bar_card, fg_color="transparent")
        btn_group.grid(row=0, column=1, padx=14, pady=12, sticky="e")

        ctk.CTkButton(
            btn_group,
            text="↻ Refresh",
            width=96,
            height=36,
            fg_color=COLORS["neutral"],
            hover_color="#475569",
            font=FONTS["body_bold"],
            command=lambda: self.refresh(force=True),
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            btn_group,
            text="⬇ Export CSV",
            width=128,
            height=36,
            fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"],
            font=FONTS["body_bold"],
            command=self._handle_export_csv,
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            btn_group,
            text="⬇ Export Excel (.xlsx)",
            width=165,
            height=36,
            fg_color=COLORS["primary_dark"],
            hover_color=COLORS["sidebar_hover"],
            font=FONTS["body_bold"],
            command=self._handle_export_excel,
        ).pack(side="left")

        # 2. Cohort KPI Strip
        kpi_row = ctk.CTkFrame(self, fg_color="transparent")
        kpi_row.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        for i in range(4):
            kpi_row.grid_columnconfigure(i, weight=1, uniform="res_kpi")

        self.kpi_submitted = KpiCard(kpi_row, "GRADED SUBMISSIONS", "0", "0 Passed / 0 Failed", COLORS["primary"])
        self.kpi_submitted.grid(row=0, column=0, sticky="ew", padx=(0, 8))

        self.kpi_pass_rate = KpiCard(kpi_row, "PASS RATE", "0%", "Threshold: 50%", COLORS["success"])
        self.kpi_pass_rate.grid(row=0, column=1, sticky="ew", padx=4)

        self.kpi_avg = KpiCard(kpi_row, "AVERAGE SCORE", "0.0%", "High: 0% | Low: 0%", COLORS["accent"])
        self.kpi_avg.grid(row=0, column=2, sticky="ew", padx=4)

        self.kpi_integrity = KpiCard(kpi_row, "TOTAL VIOLATIONS", "0", "0 Auto-Terminated", COLORS["danger"])
        self.kpi_integrity.grid(row=0, column=3, sticky="ew", padx=(8, 0))

        # 3. Matplotlib Charts Row
        charts_row = ctk.CTkFrame(self, fg_color="transparent")
        charts_row.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        charts_row.grid_columnconfigure(0, weight=1, uniform="chart_col")
        charts_row.grid_columnconfigure(1, weight=1, uniform="chart_col")

        self.chart_left_card = create_card(charts_row)
        self.chart_left_card.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        self.chart_right_card = create_card(charts_row)
        self.chart_right_card.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

        self.fig_dist = Figure(figsize=(5.0, 2.5), dpi=100, facecolor="#FFFFFF")
        self.ax_dist = self.fig_dist.add_subplot(111)
        self.canvas_dist = FigureCanvasTkAgg(self.fig_dist, master=self.chart_left_card)
        self.canvas_dist.get_tk_widget().pack(fill="both", expand=True, padx=10, pady=10)

        self.fig_outcome = Figure(figsize=(5.0, 2.5), dpi=100, facecolor="#FFFFFF")
        self.ax_outcome = self.fig_outcome.add_subplot(111)
        self.canvas_outcome = FigureCanvasTkAgg(self.fig_outcome, master=self.chart_right_card)
        self.canvas_outcome.get_tk_widget().pack(fill="both", expand=True, padx=10, pady=10)

        # 4. Results Table
        table_container = create_card(self)
        table_container.grid(row=3, column=0, sticky="nsew")
        table_container.grid_columnconfigure(0, weight=1)
        table_container.grid_rowconfigure(1, weight=1)

        header = ctk.CTkFrame(table_container, fg_color=COLORS["primary_dark"], corner_radius=8)
        header.grid(row=0, column=0, sticky="ew", padx=8, pady=(8, 4))
        for idx, weight in enumerate(self.COL_WEIGHTS):
            header.grid_columnconfigure(idx, weight=weight, uniform="res_col")

        cols = ["Roll No", "Student Name", "Correct / Wrong", "Score (%)", "Result", "Time Used", "Viol.", "Reason", "Submitted At"]
        for idx, title in enumerate(cols):
            ctk.CTkLabel(
                header,
                text=title,
                font=FONTS["small_bold"],
                text_color=COLORS["text_white"],
                anchor="w" if idx in {0, 1, 8} else "center",
            ).grid(row=0, column=idx, sticky="ew", padx=8, pady=7)

        self.rows_scroll = ctk.CTkScrollableFrame(table_container, fg_color=COLORS["bg_card"])
        self.rows_scroll.grid(row=1, column=0, sticky="nsew", padx=6, pady=(0, 8))
        self.rows_scroll.grid_columnconfigure(0, weight=1)

        self.refresh(force=True)

    def _default_export_name(self, ext: str) -> str:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        return os.path.join(self.results_dir, f"SecureExam_Results_{stamp}.{ext}")

    def _handle_export_excel(self) -> None:
        records = self.server.get_grade_records()
        if not records:
            messagebox.showinfo("No Results Yet", "No graded student submissions are available to export yet.")
            return
        os.makedirs(self.results_dir, exist_ok=True)
        path = filedialog.asksaveasfilename(
            title="Export Results to Excel",
            initialdir=self.results_dir,
            initialfile=os.path.basename(self._default_export_name("xlsx")),
            defaultextension=".xlsx",
            filetypes=[("Excel Workbook", "*.xlsx")],
        )
        if not path:
            return
        saved = export_results_excel(
            records,
            path,
            exam_title=self.server.exam_title,
            violation_logs=self.server.get_all_violation_logs(),
        )
        messagebox.showinfo("Excel Exported", f"Official Excel report saved to:\n{saved}")

    def _handle_export_csv(self) -> None:
        records = self.server.get_grade_records()
        if not records:
            messagebox.showinfo("No Results Yet", "No graded student submissions are available to export yet.")
            return
        os.makedirs(self.results_dir, exist_ok=True)
        path = filedialog.asksaveasfilename(
            title="Export Results to CSV",
            initialdir=self.results_dir,
            initialfile=os.path.basename(self._default_export_name("csv")),
            defaultextension=".csv",
            filetypes=[("CSV File", "*.csv")],
        )
        if not path:
            return
        saved = export_results_csv(records, path)
        messagebox.showinfo("CSV Exported", f"CSV results saved to:\n{saved}")

    def _draw_charts(self, records: List[Any], stats: Dict[str, Any]) -> None:
        # Left: Score Distribution Histogram Buckets
        self.ax_dist.clear()
        self.ax_dist.set_facecolor("#FFFFFF")
        bins = ["0-20%", "21-40%", "41-60%", "61-80%", "81-100%"]
        counts = [0, 0, 0, 0, 0]
        for r in records:
            p = r.percentage
            if p <= 20:
                counts[0] += 1
            elif p <= 40:
                counts[1] += 1
            elif p <= 60:
                counts[2] += 1
            elif p <= 80:
                counts[3] += 1
            else:
                counts[4] += 1

        bars = self.ax_dist.bar(bins, counts, color="#2563EB", width=0.55, edgecolor="#1E3A8A", linewidth=0.8)
        self.ax_dist.set_title("Score Distribution", fontsize=11, fontweight="bold", color="#0F172A", pad=8)
        self.ax_dist.set_ylabel("Students", fontsize=9, color="#475569")
        self.ax_dist.grid(axis="y", linestyle="--", alpha=0.4, color="#CBD5E1")
        self.ax_dist.set_axisbelow(True)
        self.ax_dist.spines["top"].set_visible(False)
        self.ax_dist.spines["right"].set_visible(False)
        self.ax_dist.tick_params(colors="#334155", labelsize=8)
        max_y = max(counts) if counts else 1
        self.ax_dist.set_ylim(0, max(2, max_y + 1))
        for b in bars:
            h = b.get_height()
            if h > 0:
                self.ax_dist.text(
                    b.get_x() + b.get_width() / 2,
                    h + 0.08,
                    str(int(h)),
                    ha="center",
                    va="bottom",
                    fontsize=8,
                    fontweight="bold",
                    color="#1E3A8A",
                )
        self.fig_dist.tight_layout()
        self.canvas_dist.draw_idle()

        # Right: Submission Reason & Pass/Fail Breakdown
        self.ax_outcome.clear()
        self.ax_outcome.set_facecolor("#FFFFFF")
        if not records:
            self.ax_outcome.text(
                0.5,
                0.5,
                "Awaiting Submissions",
                ha="center",
                va="center",
                fontsize=11,
                color="#64748B",
                transform=self.ax_outcome.transAxes,
            )
            self.ax_outcome.set_title("Submission & Outcome Breakdown", fontsize=11, fontweight="bold", color="#0F172A")
            self.ax_outcome.axis("off")
        else:
            categories = ["Passed", "Failed", "Manual Sub", "Time Exp", "3-Strike"]
            values = [
                stats["pass_count"],
                stats["fail_count"],
                sum(1 for r in records if r.submission_reason == "MANUAL"),
                sum(1 for r in records if r.submission_reason == "TIME_EXPIRED"),
                sum(1 for r in records if r.submission_reason == "VIOLATION_LIMIT"),
            ]
            bar_colors = ["#16A34A", "#DC2626", "#2563EB", "#D97706", "#991B1B"]
            y_pos = list(range(len(categories)))
            h_bars = self.ax_outcome.barh(y_pos, values, color=bar_colors, height=0.55)
            self.ax_outcome.set_yticks(y_pos)
            self.ax_outcome.set_yticklabels(categories, fontsize=8, color="#334155")
            self.ax_outcome.invert_yaxis()
            self.ax_outcome.set_title("Submission & Outcome Breakdown", fontsize=11, fontweight="bold", color="#0F172A", pad=8)
            self.ax_outcome.grid(axis="x", linestyle="--", alpha=0.4, color="#CBD5E1")
            self.ax_outcome.set_axisbelow(True)
            self.ax_outcome.spines["top"].set_visible(False)
            self.ax_outcome.spines["right"].set_visible(False)
            self.ax_outcome.set_xlim(0, max(2, max(values) + 1))
            for b in h_bars:
                w = b.get_width()
                if w > 0:
                    self.ax_outcome.text(
                        w + 0.08,
                        b.get_y() + b.get_height() / 2,
                        str(int(w)),
                        va="center",
                        fontsize=8,
                        fontweight="bold",
                        color="#0F172A",
                    )
        self.fig_outcome.tight_layout()
        self.canvas_outcome.draw_idle()

    def refresh(self, force: bool = False) -> None:
        records = self.server.get_grade_records()
        query = self.search_var.get().strip().lower()
        sig = (
            tuple((r.roll_number, r.score, r.violations, r.submission_reason, r.submitted_at) for r in records),
            query,
        )
        if not force and sig == self._last_signature:
            return
        self._last_signature = sig

        stats = compute_cohort_statistics(records)
        self.kpi_submitted.set_value(
            str(stats["total_students"]),
            f"{stats['pass_count']} Passed / {stats['fail_count']} Failed",
        )
        self.kpi_pass_rate.set_value(f"{stats['pass_rate']}%", f"Pass threshold: {self.server.pass_percentage:.0f}%")
        self.kpi_avg.set_value(
            f"{stats['average_percentage']}%",
            f"High: {stats['highest_percentage']}% | Low: {stats['lowest_percentage']}%",
        )
        self.kpi_integrity.set_value(
            str(stats["total_violations"]),
            f"{stats['violation_terminated']} Auto-Terminated",
        )

        self._draw_charts(records, stats)

        filtered = [
            r
            for r in records
            if not query or query in r.name.lower() or query in r.roll_number.lower()
        ]

        for child in self.rows_scroll.winfo_children():
            child.destroy()

        if not filtered:
            ctk.CTkLabel(
                self.rows_scroll,
                text="No graded results available yet. Results populate automatically upon student submission.",
                font=FONTS["body"],
                text_color=COLORS["text_muted"],
            ).grid(row=0, column=0, pady=36)
            return

        for idx, rec in enumerate(filtered):
            row = ctk.CTkFrame(
                self.rows_scroll,
                fg_color=COLORS["bg_subtle"] if idx % 2 == 0 else COLORS["bg_card"],
                border_color=COLORS["border"],
                border_width=1,
                corner_radius=8,
            )
            row.grid(row=idx, column=0, sticky="ew", padx=4, pady=3)
            for c_idx, weight in enumerate(self.COL_WEIGHTS):
                row.grid_columnconfigure(c_idx, weight=weight, uniform="res_col")

            ctk.CTkLabel(
                row, text=rec.roll_number, font=FONTS["mono_bold"], text_color=COLORS["primary_dark"], anchor="w"
            ).grid(row=0, column=0, sticky="ew", padx=8, pady=8)

            ctk.CTkLabel(
                row, text=rec.name, font=FONTS["body_bold"], text_color=COLORS["text_primary"], anchor="w"
            ).grid(row=0, column=1, sticky="ew", padx=8, pady=8)

            ctk.CTkLabel(
                row,
                text=f"{rec.correct}✓ / {rec.wrong}✗",
                font=FONTS["body_bold"],
                text_color=COLORS["text_primary"],
            ).grid(row=0, column=2, padx=6, pady=8)

            ctk.CTkLabel(
                row,
                text=f"{rec.score}/{rec.max_score} ({rec.percentage}%)",
                font=FONTS["body_bold"],
                text_color=COLORS["primary"],
            ).grid(row=0, column=3, padx=6, pady=8)

            create_status_pill(row, rec.result_status, rec.result_status).grid(row=0, column=4, padx=6, pady=8)

            ctk.CTkLabel(
                row,
                text=format_duration(rec.duration_used_seconds),
                font=FONTS["mono_bold"],
                text_color=COLORS["primary_dark"],
            ).grid(row=0, column=5, padx=6, pady=8)

            v_style = "TERMINATED" if rec.violations >= 3 else "FLAGGED" if rec.violations > 0 else "SUBMITTED"
            create_status_pill(row, str(rec.violations), v_style).grid(row=0, column=6, padx=6, pady=8)

            ctk.CTkLabel(
                row, text=rec.submission_reason, font=FONTS["small_bold"], text_color=COLORS["text_secondary"]
            ).grid(row=0, column=7, padx=6, pady=8)

            ctk.CTkLabel(
                row, text=rec.submitted_at, font=FONTS["mono"], text_color=COLORS["text_muted"], anchor="w"
            ).grid(row=0, column=8, sticky="ew", padx=8, pady=8)
