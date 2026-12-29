"""
document_generator.py - Offline Technical MCQ Generator from PPT, PDF, Word, and Excel.

Extracts structured technical content from PowerPoint (.pptx), PDF (.pdf),
Word (.docx), and non-MCQ Excel (.xlsx/.xls) files completely offline (zero
internet required) and synthesizes validated 4-option MCQs with answer keys.
"""

from __future__ import annotations

import os
import random
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import pandas as pd
from docx import Document as DocxDocument
from pptx import Presentation
from pypdf import PdfReader

from question_manager import OPTION_KEYS, Question, ValidationIssue, ValidationReport


SUPPORTED_DOC_EXTENSIONS = {".xlsx", ".xls", ".pdf", ".docx", ".pptx"}

# General CS/Engineering distractor pool used only when a short source document
# lacks 3 distinct technical terms in the same file.
FALLBACK_TECH_TERMS = [
    "Mutex Synchronization",
    "TCP Byte-Stream Framing",
    "Round-Robin Scheduling",
    "Distributed Consensus",
    "Virtual Memory Paging",
    "Amdahl's Speedup Law",
    "Cache Coherence Protocol",
    "Deadlock Prevention",
    "Socket Multiplexing",
    "Load Balancing Queue",
    "Consistent Hashing",
    "Atomic Compare-And-Swap",
]

FALLBACK_TECH_DEFINITIONS = [
    "A static compile-time optimization that removes unused stack frames",
    "A hardware interrupt mechanism that resets physical network interfaces",
    "A connectionless best-effort datagram broadcast without ordering guarantees",
    "A single-threaded sequential polling loop with busy-wait synchronization",
    "A disk-level sector encryption scheme applied only during offline backups",
    "A fixed memory allocation strategy that prohibits dynamic thread creation",
]

STOPWORDS = {
    "the", "and", "for", "that", "this", "with", "from", "into", "using", "used",
    "when", "where", "which", "while", "what", "when", "they", "them", "their",
    "there", "these", "those", "have", "has", "had", "been", "being", "were",
    "are", "was", "will", "would", "could", "should", "can", "may", "might",
    "also", "such", "than", "then", "only", "each", "more", "most", "some",
    "other", "about", "between", "through", "during", "before", "after",
    "above", "below", "under", "over", "same", "both", "very", "many", "much",
    "make", "made", "does", "done", "based", "called", "known", "provides",
    "allows", "ensures", "system", "systems", "process", "data", "following",
}

MCQ_INLINE_Q_RE = re.compile(r"^(?:Q(?:uestion)?\s*\d+|\d+)[\).:\-]\s+(.+)$", re.IGNORECASE)
MCQ_OPT_RE = re.compile(r"^\(?([A-D])[\).:\-]\s+(.+)$", re.IGNORECASE)
MCQ_ANS_RE = re.compile(r"^(?:Answer|Correct(?:\s+Answer)?|Key)\s*[:\-]\s*\(?([A-D])\)?\b", re.IGNORECASE)
TERM_COLON_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9\s/()+_\-]{2,48})\s*[:\-–—]\s+(.{18,260})$")
TERM_IS_RE = re.compile(
    r"^([A-Z][A-Za-z0-9\s/()\-]{2,42}?)\s+(?:is|are|refers to|denotes|represents|measures|defines)\s+(.{20,240})$"
)


@dataclass
class SourceSegment:
    topic: str
    text: str


def _clean_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _looks_like_heading(line: str) -> bool:
    s = line.strip()
    if not s or len(s) > 75 or len(s) < 3:
        return False
    if s.endswith((".", "?", ";", ",")):
        return False
    words = s.split()
    if len(words) > 9:
        return False
    if re.match(r"^(?:slide|page|chapter|unit|lecture)\s*\d+$", s, re.IGNORECASE):
        return False
    return True


def _extract_segments_from_pptx(filepath: str) -> List[SourceSegment]:
    prs = Presentation(filepath)
    segments: List[SourceSegment] = []
    for idx, slide in enumerate(prs.slides, start=1):
        title_shape = slide.shapes.title
        slide_title = _clean_whitespace(title_shape.text) if title_shape and title_shape.has_text_frame else ""
        topic = slide_title or f"Slide {idx}"

        for shape in slide.shapes:
            if shape == title_shape:
                continue
            if shape.has_text_frame:
                for para in shape.text_frame.paragraphs:
                    line = _clean_whitespace(para.text)
                    if line and line != slide_title:
                        segments.append(SourceSegment(topic=topic, text=line))
            if shape.has_table:
                for row in shape.table.rows:
                    cells = [_clean_whitespace(c.text) for c in row.cells]
                    non_empty = [c for c in cells if c]
                    if len(non_empty) >= 2:
                        segments.append(SourceSegment(topic=topic, text=f"{non_empty[0]}: {' — '.join(non_empty[1:])}"))
                    elif len(non_empty) == 1:
                        segments.append(SourceSegment(topic=topic, text=non_empty[0]))
    return segments


def _extract_segments_from_docx(filepath: str) -> List[SourceSegment]:
    doc = DocxDocument(filepath)
    segments: List[SourceSegment] = []
    current_topic = os.path.splitext(os.path.basename(filepath))[0]

    for para in doc.paragraphs:
        line = _clean_whitespace(para.text)
        if not line:
            continue
        style_name = (para.style.name or "").lower() if para.style else ""
        if "heading" in style_name or ("title" in style_name and len(line) <= 80):
            current_topic = line
            continue
        if _looks_like_heading(line) and not ":" in line:
            current_topic = line
            continue
        segments.append(SourceSegment(topic=current_topic, text=line))

    for table in doc.tables:
        for row_idx, row in enumerate(table.rows):
            cells = [_clean_whitespace(c.text) for c in row.cells]
            non_empty = [c for c in cells if c]
            if not non_empty:
                continue
            if row_idx == 0 and all(len(c) < 30 for c in non_empty):
                # Skip simple column header row
                continue
            if len(non_empty) >= 2:
                segments.append(SourceSegment(topic=current_topic, text=f"{non_empty[0]}: {' — '.join(non_empty[1:])}"))
            else:
                segments.append(SourceSegment(topic=current_topic, text=non_empty[0]))
    return segments


def _extract_segments_from_pdf(filepath: str) -> List[SourceSegment]:
    reader = PdfReader(filepath)
    segments: List[SourceSegment] = []
    current_topic = os.path.splitext(os.path.basename(filepath))[0]

    for page_idx, page in enumerate(reader.pages, start=1):
        raw_text = page.extract_text() or ""
        lines = [_clean_whitespace(ln) for ln in raw_text.splitlines()]
        buffer = ""
        for ln in lines:
            if not ln:
                if buffer:
                    segments.append(SourceSegment(topic=current_topic, text=buffer))
                    buffer = ""
                continue
            if re.match(r"^(?:page\s*)?\d+(?:\s*/\s*\d+)?$", ln, re.IGNORECASE):
                continue
            if _looks_like_heading(ln) and not buffer and ":" not in ln:
                current_topic = ln
                continue
            # Keep structured MCQ lines or bullet/colon definitions separated
            if (
                MCQ_INLINE_Q_RE.match(ln)
                or MCQ_OPT_RE.match(ln)
                or MCQ_ANS_RE.match(ln)
                or TERM_COLON_RE.match(ln)
                or ln.startswith(("•", "-", "*"))
            ):
                if buffer:
                    segments.append(SourceSegment(topic=current_topic, text=buffer))
                    buffer = ""
                cleaned = ln.lstrip("•-* ").strip()
                if cleaned:
                    segments.append(SourceSegment(topic=current_topic, text=cleaned))
            else:
                buffer = f"{buffer} {ln}".strip() if buffer else ln
                if buffer.endswith((".", "?", "!")):
                    segments.append(SourceSegment(topic=current_topic, text=buffer))
                    buffer = ""
        if buffer:
            segments.append(SourceSegment(topic=current_topic, text=buffer))
    return segments


def _extract_segments_from_unstructured_excel(filepath: str) -> List[SourceSegment]:
    df = pd.read_excel(filepath, engine="openpyxl")
    segments: List[SourceSegment] = []
    base_topic = os.path.splitext(os.path.basename(filepath))[0]
    cols = [str(c).strip() for c in df.columns]

    for _, row in df.iterrows():
        values = []
        for c in cols:
            val = row[c]
            if val is not None and not pd.isna(val):
                s = _clean_whitespace(str(val))
                if s:
                    values.append((c, s))
        if not values:
            continue
        if len(values) == 1:
            segments.append(SourceSegment(topic=base_topic, text=values[0][1]))
        elif len(values) == 2:
            segments.append(SourceSegment(topic=base_topic, text=f"{values[0][1]}: {values[1][1]}"))
        else:
            topic_candidate = values[0][1] if len(values[0][1]) <= 40 else base_topic
            rest = values[1:] if topic_candidate == values[0][1] else values
            if len(rest) >= 2:
                segments.append(SourceSegment(topic=topic_candidate, text=f"{rest[0][1]}: {' — '.join(v for _, v in rest[1:])}"))
            else:
                segments.append(SourceSegment(topic=topic_candidate, text=rest[0][1]))
    return segments


def _try_parse_embedded_mcqs(segments: Sequence[SourceSegment]) -> List[Question]:
    """Parse pre-written MCQs if the document already lists Q + A/B/C/D + Answer."""
    questions: List[Question] = []
    cur_topic = "General"
    cur_q = ""
    cur_opts: Dict[str, str] = {}
    cur_ans = ""

    def flush() -> None:
        nonlocal cur_q, cur_opts, cur_ans
        if cur_q and len(cur_opts) == 4 and cur_ans in OPTION_KEYS:
            if len({v.lower() for v in cur_opts.values()}) == 4:
                questions.append(
                    Question(
                        question_id=f"Q{len(questions) + 1:03d}",
                        question_text=cur_q,
                        options=dict(cur_opts),
                        correct_option=cur_ans,
                        marks=1.0,
                        topic=cur_topic[:40],
                    )
                )
        cur_q = ""
        cur_opts = {}
        cur_ans = ""

    for seg in segments:
        txt = seg.text
        q_m = MCQ_INLINE_Q_RE.match(txt)
        if q_m and not cur_opts:
            cur_topic = seg.topic
            cur_q = q_m.group(1).strip()
            continue

        o_m = MCQ_OPT_RE.match(txt)
        if o_m and cur_q:
            cur_opts[o_m.group(1).upper()] = o_m.group(2).strip()
            continue

        a_m = MCQ_ANS_RE.match(txt)
        if a_m and cur_q:
            cur_ans = a_m.group(1).upper()
            flush()
            continue

        if q_m and cur_opts:
            flush()
            cur_topic = seg.topic
            cur_q = q_m.group(1).strip()

    flush()
    return questions


def _pick_key_technical_term(sentence: str) -> Optional[str]:
    """Select the strongest technical noun/acronym phrase inside a sentence for cloze MCQs."""
    # Prefer parenthesized or uppercase technical acronyms (2-10 chars) like TCP, SIMD, GIL, RPC
    acronyms = re.findall(r"\b[A-Z][A-Z0-9\-]{1,9}\b", sentence)
    valid_acronyms = [a for a in acronyms if a not in {"A", "I", "AN", "OR", "IN", "ON", "TO", "OF", "IS", "IT"}]
    if valid_acronyms:
        return valid_acronyms[0]

    # Next prefer Title-Case multi-word technical phrases (excluding sentence start word if ordinary)
    title_phrases = re.findall(r"\b(?:[A-Z][a-zA-Z0-9'\-]+(?:\s+[A-Z][a-zA-Z0-9'\-]+){0,2})\b", sentence[1:])
    for phrase in title_phrases:
        low = phrase.lower()
        if low not in STOPWORDS and len(phrase) >= 4:
            return phrase

    # Fallback: longest non-stopword technical word (length >= 6)
    words = re.findall(r"\b[A-Za-z][A-Za-z\-]{5,24}\b", sentence)
    candidates = [w for w in words if w.lower() not in STOPWORDS]
    if candidates:
        candidates.sort(key=len, reverse=True)
        return candidates[0]
    return None


def _split_sentences(segments: Sequence[SourceSegment]) -> List[SourceSegment]:
    out: List[SourceSegment] = []
    for seg in segments:
        txt = _clean_whitespace(seg.text)
        if not txt or len(txt) < 20:
            continue
        if TERM_COLON_RE.match(txt) or TERM_IS_RE.match(txt):
            out.append(SourceSegment(topic=seg.topic, text=txt))
            continue
        parts = re.split(r"(?<=[.!?])\s+", txt)
        for p in parts:
            p = p.strip()
            if len(p) >= 35:
                out.append(SourceSegment(topic=seg.topic, text=p))
    return out


def _select_distractors(
    correct: str,
    pool: Sequence[str],
    fallback_pool: Sequence[str],
    rng: random.Random,
    count: int = 3,
) -> List[str]:
    correct_low = correct.strip().lower()
    seen = {correct_low}
    chosen: List[str] = []

    candidates = [p.strip() for p in pool if p and p.strip()]
    rng.shuffle(candidates)
    for item in candidates:
        low = item.lower()
        if low in seen or low in correct_low or correct_low in low:
            continue
        if len(item) > 160:
            item = item[:157].rstrip() + "..."
        seen.add(low)
        chosen.append(item)
        if len(chosen) == count:
            return chosen

    fb = list(fallback_pool)
    rng.shuffle(fb)
    for item in fb:
        low = item.lower()
        if low in seen:
            continue
        seen.add(low)
        chosen.append(item)
        if len(chosen) == count:
            return chosen

    return chosen


def generate_questions_from_document(
    filepath: str,
    max_questions: int = 15,
    seed: int = 42,
) -> ValidationReport:
    """
    Parse PPT/PDF/Word/unstructured-Excel offline and generate validated MCQs.

    Returns a ValidationReport compatible with QuestionManager.
    """
    issues: List[ValidationIssue] = []
    if not filepath or not os.path.isfile(filepath):
        issues.append(ValidationIssue(0, "file", f"File not found: {filepath}"))
        return ValidationReport(filepath=filepath, is_valid=False, total_rows=0, valid_count=0, issues=issues)

    ext = os.path.splitext(filepath)[1].lower()
    if ext not in SUPPORTED_DOC_EXTENSIONS:
        issues.append(
            ValidationIssue(
                0,
                "file",
                f"Unsupported file type '{ext}'. Upload .pptx, .pdf, .docx, or .xlsx.",
            )
        )
        return ValidationReport(filepath=filepath, is_valid=False, total_rows=0, valid_count=0, issues=issues)

    try:
        if ext == ".pptx":
            raw_segments = _extract_segments_from_pptx(filepath)
        elif ext == ".docx":
            raw_segments = _extract_segments_from_docx(filepath)
        elif ext == ".pdf":
            raw_segments = _extract_segments_from_pdf(filepath)
        else:
            raw_segments = _extract_segments_from_unstructured_excel(filepath)
    except Exception as exc:
        issues.append(ValidationIssue(0, "parser", f"Failed to read {ext.upper()} document: {exc}"))
        return ValidationReport(filepath=filepath, is_valid=False, total_rows=0, valid_count=0, issues=issues)

    if not raw_segments:
        issues.append(ValidationIssue(0, "content", "No readable technical text was found in this document."))
        return ValidationReport(filepath=filepath, is_valid=False, total_rows=0, valid_count=0, issues=issues)

    # 1. Prefer embedded pre-authored MCQs if the PDF/DOCX/PPT already contains them
    embedded = _try_parse_embedded_mcqs(raw_segments)
    if len(embedded) >= 3:
        selected = embedded[:max_questions] if max_questions > 0 else embedded
        return ValidationReport(
            filepath=filepath,
            is_valid=True,
            total_rows=len(selected),
            valid_count=len(selected),
            issues=[],
            questions=selected,
        )

    # 2. Synthesize technical MCQs from extracted concepts, definitions, and statements
    rng = random.Random(seed)
    segments = _split_sentences(raw_segments)

    def_pairs: List[Tuple[str, str, str]] = []  # (topic, term, definition)
    cloze_items: List[Tuple[str, str, str]] = []  # (topic, masked_sentence, answer_term)

    for seg in segments:
        txt = seg.text.rstrip(".")
        m_colon = TERM_COLON_RE.match(txt)
        if m_colon:
            term = _clean_whitespace(m_colon.group(1))
            defn = _clean_whitespace(m_colon.group(2))
            if len(term.split()) <= 6 and len(defn) >= 18 and term.lower() not in STOPWORDS:
                def_pairs.append((seg.topic, term, defn))
                continue

        m_is = TERM_IS_RE.match(txt)
        if m_is:
            term = _clean_whitespace(m_is.group(1))
            defn = _clean_whitespace(m_is.group(2))
            if len(term.split()) <= 5 and len(defn) >= 18 and term.lower() not in STOPWORDS:
                def_pairs.append((seg.topic, term, defn))
                continue

        if 40 <= len(seg.text) <= 230:
            key_term = _pick_key_technical_term(seg.text)
            if key_term:
                masked = re.sub(rf"\b{re.escape(key_term)}\b", "______", seg.text, count=1)
                if masked != seg.text and "______" in masked:
                    cloze_items.append((seg.topic, masked, key_term))

    term_pool = [t for _, t, _ in def_pairs] + [t for _, _, t in cloze_items]
    defn_pool = [d for _, _, d in def_pairs]

    generated: List[Question] = []
    seen_prompts = set()

    def add_question(topic: str, prompt: str, correct_text: str, distractors: List[str]) -> None:
        norm_p = prompt.lower().strip()
        if norm_p in seen_prompts or len(distractors) < 3:
            return
        options_list = [correct_text] + distractors[:3]
        if len({o.strip().lower() for o in options_list}) < 4:
            return
        seen_prompts.add(norm_p)
        rng.shuffle(options_list)
        opts_dict = dict(zip(OPTION_KEYS, options_list))
        correct_label = next(k for k, v in opts_dict.items() if v == correct_text)
        generated.append(
            Question(
                question_id=f"Q{len(generated) + 1:03d}",
                question_text=prompt,
                options=opts_dict,
                correct_option=correct_label,
                marks=1.0,
                topic=(topic or "Technical")[:45],
            )
        )

    # Alternate between concept-identification and technical-definition questions from definitions
    for idx, (topic, term, defn) in enumerate(def_pairs):
        if max_questions > 0 and len(generated) >= max_questions:
            break
        defn_clean = defn[0].upper() + defn[1:] if defn else defn
        if idx % 2 == 0 or len(defn_pool) < 4:
            distractors = _select_distractors(term, term_pool, FALLBACK_TECH_TERMS, rng)
            prompt = f"[{topic}] Which technical concept or term is defined as: \"{defn_clean}\"?"
            add_question(topic, prompt, term, distractors)
        else:
            distractors = _select_distractors(defn_clean, defn_pool, FALLBACK_TECH_DEFINITIONS, rng)
            prompt = f"[{topic}] Which statement best describes {term}?"
            add_question(topic, prompt, defn_clean, distractors)

    # Fill remaining capacity with technical cloze questions
    for topic, masked_sentence, answer_term in cloze_items:
        if max_questions > 0 and len(generated) >= max_questions:
            break
        distractors = _select_distractors(answer_term, term_pool, FALLBACK_TECH_TERMS, rng)
        prompt = f"[{topic}] Complete the technical statement accurately:\n\"{masked_sentence}\""
        add_question(topic, prompt, answer_term, distractors)

    if not generated:
        issues.append(
            ValidationIssue(
                0,
                "generation",
                "Could not synthesize sufficient technical MCQs from this file. Ensure the document contains descriptive technical sentences or definitions.",
            )
        )
        return ValidationReport(
            filepath=filepath,
            is_valid=False,
            total_rows=len(raw_segments),
            valid_count=0,
            issues=issues,
        )

    return ValidationReport(
        filepath=filepath,
        is_valid=True,
        total_rows=len(generated),
        valid_count=len(generated),
        issues=[],
        questions=generated,
    )
