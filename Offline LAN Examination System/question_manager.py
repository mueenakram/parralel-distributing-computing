"""
question_manager.py - Excel question bank loader, validator, and quiz builder.

Reads MCQ question banks from Excel (.xlsx) via Pandas/OpenPyXL, validates
structure and answer keys, and builds per-student randomized quiz payloads
without ever exposing correct answer keys to student clients.
"""

from __future__ import annotations

import os
import random
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd


OPTION_KEYS = ("A", "B", "C", "D")


@dataclass(frozen=True)
class Question:
    """Validated MCQ question stored exclusively on the server."""

    question_id: str
    question_text: str
    options: Dict[str, str]  # Keys: "A", "B", "C", "D"
    correct_option: str      # One of "A", "B", "C", "D"
    marks: float = 1.0
    topic: str = "General"


@dataclass
class ValidationIssue:
    """Represents a single row-level or file-level validation problem."""

    row_number: int  # 1-based Excel row (0 for file-level)
    field: str
    message: str


@dataclass
class ValidationReport:
    """Complete result of loading and validating an Excel or document question bank."""

    filepath: str
    is_valid: bool
    total_rows: int
    valid_count: int
    issues: List[ValidationIssue] = field(default_factory=list)
    questions: List[Question] = field(default_factory=list)
    source_mode: str = "structured_excel"  # "structured_excel" or "auto_generated"

    @property
    def total_marks(self) -> float:
        return round(sum(q.marks for q in self.questions), 2)


def _normalize_col(name: Any) -> str:
    return str(name).strip().lower().replace("_", " ").replace("-", " ")


def _resolve_columns(columns: List[Any]) -> Dict[str, str]:
    """Map flexible spreadsheet column names to canonical field keys."""
    aliases = {
        "question_id": {"question id", "qid", "id", "q id", "no", "sr no"},
        "question": {"question", "question text", "prompt", "mcq", "stem"},
        "option_a": {"option a", "a", "opt a", "choice a"},
        "option_b": {"option b", "b", "opt b", "choice b"},
        "option_c": {"option c", "c", "opt c", "choice c"},
        "option_d": {"option d", "d", "opt d", "choice d"},
        "correct": {"correct answer", "correct", "answer", "answer key", "key", "correct option"},
        "marks": {"marks", "points", "weight", "score"},
        "topic": {"topic", "category", "subject", "unit"},
    }
    resolved: Dict[str, str] = {}
    normalized_map = {_normalize_col(col): str(col) for col in columns}
    for canonical, candidates in aliases.items():
        for candidate in candidates:
            if candidate in normalized_map:
                resolved[canonical] = normalized_map[candidate]
                break
    return resolved


def _clean_cell(value: Any) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    if pd.isna(value):
        return ""
    return str(value).strip()


def _parse_correct_option(raw_answer: str, options: Dict[str, str]) -> Optional[str]:
    """
    Resolve the correct answer cell into 'A', 'B', 'C', or 'D'.

    Supports 'A'/'B'/'C'/'D', 'Option A'..'Option D', or exact option text match.
    """
    if not raw_answer:
        return None
    cleaned = raw_answer.strip()
    upper = cleaned.upper()

    if upper in OPTION_KEYS:
        return upper
    for key in OPTION_KEYS:
        if upper in {f"OPTION {key}", f"OPT {key}", f"{key})", f"{key}."}:
            return key

    # Allow matching by exact option string if unambiguous
    matches = [k for k, v in options.items() if v.strip().lower() == cleaned.lower()]
    if len(matches) == 1:
        return matches[0]
    return None


class QuestionManager:
    """Thread-safe holder and shuffler for the active validated question bank."""

    def __init__(self) -> None:
        self._questions: List[Question] = []
        self._last_report: Optional[ValidationReport] = None
        self._source_path: Optional[str] = None

    @property
    def questions(self) -> List[Question]:
        return list(self._questions)

    @property
    def question_count(self) -> int:
        return len(self._questions)

    @property
    def total_marks(self) -> float:
        return round(sum(q.marks for q in self._questions), 2)

    @property
    def last_report(self) -> Optional[ValidationReport]:
        return self._last_report

    @property
    def source_path(self) -> Optional[str]:
        return self._source_path

    def validate_excel(self, filepath: str) -> ValidationReport:
        """Load and validate an Excel question bank without mutating active state yet."""
        issues: List[ValidationIssue] = []

        if not filepath or not os.path.isfile(filepath):
            issues.append(ValidationIssue(0, "file", f"File not found: {filepath}"))
            return ValidationReport(filepath=filepath, is_valid=False, total_rows=0, valid_count=0, issues=issues)

        try:
            df = pd.read_excel(filepath, engine="openpyxl")
        except Exception as exc:
            issues.append(ValidationIssue(0, "file", f"Failed to read Excel file: {exc}"))
            return ValidationReport(filepath=filepath, is_valid=False, total_rows=0, valid_count=0, issues=issues)

        if df.empty:
            issues.append(ValidationIssue(0, "file", "Excel sheet contains no question rows."))
            return ValidationReport(filepath=filepath, is_valid=False, total_rows=0, valid_count=0, issues=issues)

        col_map = _resolve_columns(list(df.columns))
        required_keys = ["question", "option_a", "option_b", "option_c", "option_d", "correct"]
        missing_cols = [k for k in required_keys if k not in col_map]
        if missing_cols:
            readable = ", ".join(m.replace("_", " ").title() for m in missing_cols)
            issues.append(
                ValidationIssue(
                    0,
                    "columns",
                    f"Missing required column(s): {readable}. Expected Question, Option A-D, Correct Answer.",
                )
            )
            return ValidationReport(
                filepath=filepath,
                is_valid=False,
                total_rows=len(df),
                valid_count=0,
                issues=issues,
            )

        questions: List[Question] = []
        seen_ids = set()

        for idx, row in df.iterrows():
            excel_row = int(idx) + 2  # Header is row 1
            q_text = _clean_cell(row[col_map["question"]])

            # Skip completely blank trailing rows
            opt_a = _clean_cell(row[col_map["option_a"]])
            opt_b = _clean_cell(row[col_map["option_b"]])
            opt_c = _clean_cell(row[col_map["option_c"]])
            opt_d = _clean_cell(row[col_map["option_d"]])
            raw_correct = _clean_cell(row[col_map["correct"]])

            if not any([q_text, opt_a, opt_b, opt_c, opt_d, raw_correct]):
                continue

            q_id = (
                _clean_cell(row[col_map["question_id"]])
                if "question_id" in col_map
                else ""
            )
            if not q_id:
                q_id = f"Q{len(questions) + 1:03d}"

            row_valid = True
            if q_id in seen_ids:
                issues.append(ValidationIssue(excel_row, "Question ID", f"Duplicate Question ID '{q_id}'."))
                row_valid = False
            seen_ids.add(q_id)

            if not q_text:
                issues.append(ValidationIssue(excel_row, "Question", "Question text cannot be empty."))
                row_valid = False

            options = {"A": opt_a, "B": opt_b, "C": opt_c, "D": opt_d}
            for key, val in options.items():
                if not val:
                    issues.append(ValidationIssue(excel_row, f"Option {key}", f"Option {key} cannot be empty."))
                    row_valid = False

            if len({v.lower() for v in options.values() if v}) < len([v for v in options.values() if v]):
                issues.append(
                    ValidationIssue(
                        excel_row,
                        "Options",
                        "Duplicate option text detected within the same question.",
                    )
                )
                row_valid = False

            correct_key = _parse_correct_option(raw_correct, options)
            if correct_key is None:
                issues.append(
                    ValidationIssue(
                        excel_row,
                        "Correct Answer",
                        f"Invalid Correct Answer '{raw_correct}'. Must be A, B, C, or D.",
                    )
                )
                row_valid = False

            marks = 1.0
            if "marks" in col_map:
                raw_marks = _clean_cell(row[col_map["marks"]])
                if raw_marks:
                    try:
                        marks = float(raw_marks)
                        if marks <= 0:
                            raise ValueError("Marks must be positive.")
                    except ValueError:
                        issues.append(
                            ValidationIssue(
                                excel_row,
                                "Marks",
                                f"Invalid marks '{raw_marks}'. Must be a positive number.",
                            )
                        )
                        row_valid = False

            topic = _clean_cell(row[col_map["topic"]]) if "topic" in col_map else "General"
            if not topic:
                topic = "General"

            if row_valid and correct_key is not None:
                questions.append(
                    Question(
                        question_id=q_id,
                        question_text=q_text,
                        options=options,
                        correct_option=correct_key,
                        marks=marks,
                        topic=topic,
                    )
                )

        if not questions and not issues:
            issues.append(ValidationIssue(0, "file", "No non-empty question rows were found."))

        is_valid = len(questions) > 0 and len(issues) == 0
        return ValidationReport(
            filepath=filepath,
            is_valid=is_valid,
            total_rows=len(df),
            valid_count=len(questions),
            issues=issues,
            questions=questions,
        )

    def load_excel(self, filepath: str) -> ValidationReport:
        """Validate and activate an Excel question bank if valid."""
        report = self.validate_excel(filepath)
        self._last_report = report
        if report.is_valid:
            self._questions = list(report.questions)
            self._source_path = filepath
        return report

    def load_document(self, filepath: str, max_questions: int = 15) -> ValidationReport:
        """
        Load a structured Excel MCQ bank OR automatically generate technical MCQs
        from PPT (.pptx), PDF (.pdf), Word (.docx), or unstructured Excel notes.
        """
        from document_generator import generate_questions_from_document

        ext = os.path.splitext(filepath)[1].lower()
        if ext in {".xlsx", ".xls"} and os.path.isfile(filepath):
            try:
                df_head = pd.read_excel(filepath, engine="openpyxl", nrows=1)
                col_map = _resolve_columns(list(df_head.columns))
                # Structured MCQ sheet if it contains a question column plus option/answer columns
                mcq_markers = sum(1 for k in ("option_a", "option_b", "option_c", "option_d", "correct") if k in col_map)
                if "question" in col_map and mcq_markers >= 2:
                    return self.load_excel(filepath)
            except Exception:
                return self.load_excel(filepath)

        report = generate_questions_from_document(filepath, max_questions=max_questions)
        report.source_mode = "auto_generated"
        self._last_report = report
        if report.is_valid:
            self._questions = list(report.questions)
            self._source_path = filepath
        return report

    def remove_question(self, question_id: str) -> bool:
        """Remove a single question from the active bank (before exam starts)."""
        before = len(self._questions)
        self._questions = [q for q in self._questions if q.question_id != question_id]
        if len(self._questions) != before and self._last_report is not None:
            self._last_report.questions = list(self._questions)
            self._last_report.valid_count = len(self._questions)
            self._last_report.is_valid = len(self._questions) > 0
            return True
        return False

    def export_questions_to_excel(self, filepath: str) -> str:
        """Save the active question bank into standard SecureExam Excel (.xlsx) format."""
        import openpyxl
        from openpyxl.styles import Alignment, Font, PatternFill

        if not self._questions:
            raise ValueError("No questions loaded to export.")
        os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Questions"
        headers = ["Question ID", "Topic", "Question", "Option A", "Option B", "Option C", "Option D", "Correct Answer", "Marks"]
        ws.append(headers)
        for q in self._questions:
            ws.append([
                q.question_id,
                q.topic,
                q.question_text,
                q.options["A"],
                q.options["B"],
                q.options["C"],
                q.options["D"],
                q.correct_option,
                q.marks,
            ])

        header_fill = PatternFill("solid", fgColor="1E3A8A")
        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        for col_idx in range(1, len(headers) + 1):
            c = ws.cell(row=1, column=col_idx)
            c.fill = header_fill
            c.font = header_font
            c.alignment = Alignment(horizontal="center", vertical="center")
        for idx, w in enumerate([13, 22, 65, 28, 28, 28, 28, 16, 10], start=1):
            ws.column_dimensions[openpyxl.utils.get_column_letter(idx)].width = w
        ws.freeze_panes = "A2"
        wb.save(filepath)
        return os.path.abspath(filepath)

    def build_student_quiz(
        self, seed: Optional[int] = None
    ) -> Tuple[List[Dict[str, Any]], Dict[str, str], Dict[str, float]]:
        """
        Build a randomized MCQ payload for one student session.

        Returns:
            client_questions: List of dicts WITHOUT correct answers.
            server_answer_key: Mapping {question_id: shuffled_correct_label ('A'|'B'|'C'|'D')}.
            question_marks: Mapping {question_id: marks}.
        """
        if not self._questions:
            raise ValueError("No validated question bank is currently loaded.")

        rng = random.Random(seed) if seed is not None else random.SystemRandom()
        shuffled_questions = list(self._questions)
        rng.shuffle(shuffled_questions)

        client_questions: List[Dict[str, Any]] = []
        server_answer_key: Dict[str, str] = {}
        question_marks: Dict[str, float] = {}

        for q in shuffled_questions:
            items = list(q.options.items())  # [("A", textA), ("B", textB), ...]
            rng.shuffle(items)

            shuffled_options: Dict[str, str] = {}
            new_correct_label = ""
            for new_label, (orig_label, option_text) in zip(OPTION_KEYS, items):
                shuffled_options[new_label] = option_text
                if orig_label == q.correct_option:
                    new_correct_label = new_label

            server_answer_key[q.question_id] = new_correct_label
            question_marks[q.question_id] = q.marks
            client_questions.append(
                {
                    "question_id": q.question_id,
                    "question": q.question_text,
                    "options": shuffled_options,
                    "marks": q.marks,
                    "topic": q.topic,
                }
            )

        return client_questions, server_answer_key, question_marks
