"""
grading.py - Automated grading engine and CSV/Excel result exporter for SecureExam.

Evaluates student submissions strictly on the server using the student's
personalized shuffled answer key, computes scores and pass/fail summaries, and
exports styled Excel workbooks (.xlsx) and CSV reports (.csv).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
import pandas as pd

from protocol import format_duration


DEFAULT_PASS_PERCENTAGE = 50.0


@dataclass
class GradeRecord:
    """Complete graded outcome for a single student examination session."""

    roll_number: str
    name: str
    ip_address: str
    total_questions: int
    attempted: int
    correct: int
    wrong: int
    unattempted: int
    score: float
    max_score: float
    percentage: float
    result_status: str  # "PASS" or "FAIL"
    violations: int
    submission_reason: str  # MANUAL, TIME_EXPIRED, VIOLATION_LIMIT, TEACHER_ENDED
    submitted_at: str
    duration_used_seconds: int = 0
    question_details: List[Dict[str, Any]] = field(default_factory=list)

    def to_summary_dict(self) -> Dict[str, Any]:
        return {
            "Roll Number": self.roll_number,
            "Student Name": self.name,
            "IP Address": self.ip_address,
            "Total Questions": self.total_questions,
            "Attempted": self.attempted,
            "Correct": self.correct,
            "Wrong": self.wrong,
            "Unattempted": self.unattempted,
            "Score": self.score,
            "Max Score": self.max_score,
            "Percentage (%)": self.percentage,
            "Result": self.result_status,
            "Violations": self.violations,
            "Submission Reason": self.submission_reason,
            "Time Used": format_duration(self.duration_used_seconds),
            "Time Used (s)": self.duration_used_seconds,
            "Submitted At": self.submitted_at,
        }


def grade_submission(
    roll_number: str,
    name: str,
    ip_address: str,
    server_answer_key: Dict[str, str],
    question_marks: Dict[str, float],
    submitted_answers: Dict[str, str],
    violations: int,
    submission_reason: str,
    duration_used_seconds: int = 0,
    submitted_at: Optional[str] = None,
    pass_percentage: float = DEFAULT_PASS_PERCENTAGE,
    submitted_reasons: Optional[Dict[str, str]] = None,
    question_lookup: Optional[Dict[str, Dict[str, Any]]] = None,
) -> GradeRecord:
    """Grade one student's submitted answers and record their per-question reasoning."""
    total_questions = len(server_answer_key)
    attempted = 0
    correct = 0
    wrong = 0
    score = 0.0
    max_score = round(sum(question_marks.get(qid, 1.0) for qid in server_answer_key), 2)
    details: List[Dict[str, Any]] = []
    reasons_map = submitted_reasons or {}
    q_lookup = question_lookup or {}

    for qid, expected in server_answer_key.items():
        marks = float(question_marks.get(qid, 1.0))
        raw_choice = submitted_answers.get(qid)
        choice = str(raw_choice).strip().upper() if raw_choice else ""
        reason_text = str(reasons_map.get(qid, "") or "").strip()
        q_meta = q_lookup.get(qid, {})

        if choice in {"A", "B", "C", "D"}:
            attempted += 1
            is_correct = choice == expected
            if is_correct:
                correct += 1
                score += marks
                outcome = "CORRECT"
            else:
                wrong += 1
                outcome = "WRONG"
        else:
            choice = ""
            is_correct = False
            outcome = "UNATTEMPTED"

        details.append(
            {
                "question_id": qid,
                "topic": str(q_meta.get("topic", "General")),
                "question": str(q_meta.get("question", "")),
                "selected": choice or "-",
                "selected_text": str((q_meta.get("options") or {}).get(choice, "")) if choice else "",
                "expected": expected,
                "is_correct": is_correct,
                "status": outcome,
                "student_reason": reason_text,
                "earned_marks": marks if is_correct else 0.0,
                "max_marks": marks,
            }
        )

    unattempted = total_questions - attempted
    score = round(score, 2)
    percentage = round((score / max_score) * 100.0, 2) if max_score > 0 else 0.0
    result_status = "PASS" if percentage >= pass_percentage else "FAIL"
    timestamp_str = submitted_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    return GradeRecord(
        roll_number=roll_number,
        name=name,
        ip_address=ip_address,
        total_questions=total_questions,
        attempted=attempted,
        correct=correct,
        wrong=wrong,
        unattempted=unattempted,
        score=score,
        max_score=max_score,
        percentage=percentage,
        result_status=result_status,
        violations=violations,
        submission_reason=submission_reason,
        submitted_at=timestamp_str,
        duration_used_seconds=max(0, int(duration_used_seconds)),
        question_details=details,
    )


def compute_cohort_statistics(records: List[GradeRecord]) -> Dict[str, Any]:
    """Compute aggregate statistics for dashboards and export headers."""
    if not records:
        return {
            "total_students": 0,
            "pass_count": 0,
            "fail_count": 0,
            "pass_rate": 0.0,
            "average_percentage": 0.0,
            "highest_percentage": 0.0,
            "lowest_percentage": 0.0,
            "total_violations": 0,
            "violation_terminated": 0,
        }

    percentages = [r.percentage for r in records]
    pass_count = sum(1 for r in records if r.result_status == "PASS")
    fail_count = len(records) - pass_count
    total_violations = sum(r.violations for r in records)
    violation_terminated = sum(1 for r in records if r.submission_reason == "VIOLATION_LIMIT")

    return {
        "total_students": len(records),
        "pass_count": pass_count,
        "fail_count": fail_count,
        "pass_rate": round((pass_count / len(records)) * 100.0, 1),
        "average_percentage": round(sum(percentages) / len(percentages), 2),
        "highest_percentage": round(max(percentages), 2),
        "lowest_percentage": round(min(percentages), 2),
        "total_violations": total_violations,
        "violation_terminated": violation_terminated,
    }


def export_results_csv(records: List[GradeRecord], filepath: str) -> str:
    """Export graded student results to UTF-8 CSV via Pandas."""
    os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)
    rows = [r.to_summary_dict() for r in records]
    if rows:
        df = pd.DataFrame(rows)
    else:
        df = pd.DataFrame(
            columns=[
                "Roll Number",
                "Student Name",
                "IP Address",
                "Total Questions",
                "Attempted",
                "Correct",
                "Wrong",
                "Unattempted",
                "Score",
                "Max Score",
                "Percentage (%)",
                "Result",
                "Violations",
                "Submission Reason",
                "Time Used",
                "Time Used (s)",
                "Submitted At",
            ]
        )
    df.to_csv(filepath, index=False, encoding="utf-8-sig")
    return os.path.abspath(filepath)


def export_results_excel(
    records: List[GradeRecord],
    filepath: str,
    exam_title: str = "SecureExam LAN Examination",
    violation_logs: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """
    Export graded student results and violation logs to a styled OpenPyXL workbook.
    """
    os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)
    stats = compute_cohort_statistics(records)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Exam Results"
    ws.views.sheetView[0].showGridLines = True

    # Styling palette (Corporate Blue & White)
    navy_fill = PatternFill("solid", fgColor="1E3A8A")
    blue_fill = PatternFill("solid", fgColor="2563EB")
    soft_blue_fill = PatternFill("solid", fgColor="EFF6FF")
    zebra_fill = PatternFill("solid", fgColor="F8FAFC")
    pass_fill = PatternFill("solid", fgColor="DCFCE7")
    fail_fill = PatternFill("solid", fgColor="FEE2E2")
    warn_fill = PatternFill("solid", fgColor="FEF3C7")

    title_font = Font(name="Calibri", size=16, bold=True, color="FFFFFF")
    subtitle_font = Font(name="Calibri", size=10, italic=True, color="E2E8F0")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    label_font = Font(name="Calibri", size=10, bold=True, color="1E3A8A")
    body_font = Font(name="Calibri", size=10, color="0F172A")
    pass_font = Font(name="Calibri", size=10, bold=True, color="166534")
    fail_font = Font(name="Calibri", size=10, bold=True, color="991B1B")

    thin_side = Side(style="thin", color="CBD5E1")
    cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    # Banner
    ws.merge_cells("A1:Q1")
    ws["A1"] = f"SecureExam – {exam_title} (Official Results Report)"
    ws["A1"].fill = navy_fill
    ws["A1"].font = title_font
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 34

    ws.merge_cells("A2:Q2")
    ws["A2"] = f"Generated on: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}  |  Offline LAN Assessment System"
    ws["A2"].fill = navy_fill
    ws["A2"].font = subtitle_font
    ws["A2"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[2].height = 20

    # Summary Metrics Strip (Row 4-5)
    summary_pairs = [
        ("Total Submitted", stats["total_students"]),
        ("Passed", stats["pass_count"]),
        ("Failed", stats["fail_count"]),
        ("Pass Rate", f"{stats['pass_rate']}%"),
        ("Mean Score", f"{stats['average_percentage']}%"),
        ("Highest Score", f"{stats['highest_percentage']}%"),
        ("Total Violations", stats["total_violations"]),
        ("Violation Auto-Submits", stats["violation_terminated"]),
    ]
    for idx, (lbl, val) in enumerate(summary_pairs):
        col = idx * 2 + 1
        c_lbl = ws.cell(row=4, column=col, value=lbl)
        c_val = ws.cell(row=4, column=col + 1, value=val)
        c_lbl.fill = soft_blue_fill
        c_lbl.font = label_font
        c_lbl.border = cell_border
        c_lbl.alignment = Alignment(horizontal="left", vertical="center")
        c_val.fill = soft_blue_fill
        c_val.font = Font(name="Calibri", size=11, bold=True, color="0F172A")
        c_val.border = cell_border
        c_val.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[4].height = 24

    headers = [
        "Roll Number",
        "Student Name",
        "IP Address",
        "Total Questions",
        "Attempted",
        "Correct",
        "Wrong",
        "Unattempted",
        "Score",
        "Max Score",
        "Percentage (%)",
        "Result",
        "Violations",
        "Submission Reason",
        "Time Used",
        "Time Used (s)",
        "Submitted At",
    ]
    header_row = 6
    ws.row_dimensions[header_row].height = 26
    for col_idx, header_text in enumerate(headers, start=1):
        cell = ws.cell(row=header_row, column=col_idx, value=header_text)
        cell.fill = blue_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = cell_border

    for r_idx, rec in enumerate(records, start=header_row + 1):
        summary = rec.to_summary_dict()
        row_fill = zebra_fill if (r_idx % 2 == 1) else PatternFill(fill_type=None)
        ws.row_dimensions[r_idx].height = 22
        for col_idx, key in enumerate(headers, start=1):
            val = summary[key]
            cell = ws.cell(row=r_idx, column=col_idx, value=val)
            cell.font = body_font
            cell.border = cell_border
            if row_fill.fill_type:
                cell.fill = row_fill

            if key in {"Student Name", "Roll Number", "Submission Reason", "Submitted At"}:
                cell.alignment = Alignment(horizontal="left", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="center", vertical="center")

            if key == "Result":
                if val == "PASS":
                    cell.fill = pass_fill
                    cell.font = pass_font
                else:
                    cell.fill = fail_fill
                    cell.font = fail_font
            elif key == "Violations" and int(val) > 0:
                cell.fill = fail_fill if int(val) >= 3 else warn_fill
                cell.font = fail_font if int(val) >= 3 else Font(name="Calibri", size=10, bold=True, color="92400E")

    ws.freeze_panes = "A7"
    for col_idx in range(1, len(headers) + 1):
        max_len = max(
            len(str(ws.cell(row=r, column=col_idx).value or ""))
            for r in range(header_row, header_row + len(records) + 1)
        )
        ws.column_dimensions[get_column_letter(col_idx)].width = max(13, min(max_len + 4, 34))

    # Sheet 2: Violation Audit Log
    ws_log = wb.create_sheet(title="Violation Log")
    log_headers = ["Timestamp", "Roll Number", "Student Name", "IP Address", "Violation #", "Event Type", "Details"]
    ws_log.row_dimensions[1].height = 26
    for col_idx, h_text in enumerate(log_headers, start=1):
        cell = ws_log.cell(row=1, column=col_idx, value=h_text)
        cell.fill = navy_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = cell_border

    logs = violation_logs or []
    for idx, entry in enumerate(logs, start=2):
        ws_log.row_dimensions[idx].height = 20
        vals = [
            entry.get("timestamp", ""),
            entry.get("roll_number", ""),
            entry.get("name", ""),
            entry.get("ip_address", ""),
            entry.get("count", ""),
            entry.get("event_type", ""),
            entry.get("detail", ""),
        ]
        for col_idx, v in enumerate(vals, start=1):
            c = ws_log.cell(row=idx, column=col_idx, value=v)
            c.font = body_font
            c.border = cell_border
            c.alignment = Alignment(horizontal="center" if col_idx == 5 else "left", vertical="center")

    for col_idx, w in enumerate([22, 16, 22, 18, 13, 22, 48], start=1):
        ws_log.column_dimensions[get_column_letter(col_idx)].width = w
    ws_log.freeze_panes = "A2"

    # Sheet 3: Student Answers & Reasoning
    ws_reason = wb.create_sheet(title="Student Reasoning")
    r_headers = ["Roll Number", "Student Name", "Question ID", "Topic", "Selected", "Correct Key", "Outcome", "Student Reason"]
    ws_reason.row_dimensions[1].height = 26
    for col_idx, h_text in enumerate(r_headers, start=1):
        cell = ws_reason.cell(row=1, column=col_idx, value=h_text)
        cell.fill = navy_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = cell_border

    r_row = 2
    for rec in records:
        for d in rec.question_details:
            ws_reason.row_dimensions[r_row].height = 22
            vals = [
                rec.roll_number,
                rec.name,
                d.get("question_id", ""),
                d.get("topic", ""),
                d.get("selected", "-"),
                d.get("expected", ""),
                d.get("status", ""),
                d.get("student_reason", ""),
            ]
            for col_idx, v in enumerate(vals, start=1):
                c = ws_reason.cell(row=r_row, column=col_idx, value=v)
                c.font = body_font
                c.border = cell_border
                c.alignment = Alignment(
                    horizontal="center" if col_idx in {3, 5, 6, 7} else "left",
                    vertical="center",
                    wrap_text=(col_idx == 8),
                )
                if col_idx == 7:
                    if v == "CORRECT":
                        c.fill = pass_fill
                        c.font = pass_font
                    elif v == "WRONG":
                        c.fill = fail_fill
                        c.font = fail_font
            r_row += 1

    for col_idx, w in enumerate([16, 22, 13, 22, 11, 13, 14, 56], start=1):
        ws_reason.column_dimensions[get_column_letter(col_idx)].width = w
    ws_reason.freeze_panes = "A2"

    wb.save(filepath)
    return os.path.abspath(filepath)
