"""
tests/test_secure_exam.py - End-to-end verification suite for SecureExam.

Verifies:
1. 10-byte zfill framing and partial-read TCP reassembly.
2. Excel question bank validation (valid bank + invalid row detection).
3. Multi-threaded server handling 35 concurrent clients safely.
4. Zero answer-key leakage in QUIZ packets and per-student option shuffling.
5. Single-session duplicate roll-number rejection.
6. 3-strike violation limit enforcement and automated grading.
7. Excel (.xlsx) and CSV (.csv) result export generation.
8. GUI initialization smoke test for TeacherDashboardApp and StudentPortalApp.
"""

from __future__ import annotations

import os
import socket
import sys
import tempfile
import threading
import time
import unittest

import openpyxl

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from grading import export_results_csv, export_results_excel
from protocol import (
    HEADER_SIZE,
    MSG_ACK,
    MSG_ERROR,
    MSG_QUIZ,
    MSG_REGISTER,
    MSG_SUBMIT,
    MSG_VIOLATION,
    encode_message,
    make_ack,
    make_register,
    recv_message,
    send_message,
)
from question_manager import QuestionManager
from server import SecureExamServer


class TestSecureExam(unittest.TestCase):
    def test_01_partial_socket_reads_and_framing(self) -> None:
        raw_packet = encode_message(MSG_REGISTER, make_register("Test Student", "22K-0001"))
        self.assertEqual(len(raw_packet[:HEADER_SIZE]), 10)
        self.assertTrue(raw_packet[:HEADER_SIZE].decode("ascii").isdigit())
        self.assertEqual(int(raw_packet[:HEADER_SIZE].decode("ascii")), len(raw_packet) - 10)

        s_srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s_srv.bind(("127.0.0.1", 0))
        s_srv.listen(1)
        port = s_srv.getsockname()[1]

        def slow_sender() -> None:
            conn, _ = s_srv.accept()
            try:
                # Deliberately send 3 bytes at a time to exercise partial socket reads
                for idx in range(0, len(raw_packet), 3):
                    conn.sendall(raw_packet[idx : idx + 3])
                    time.sleep(0.002)
            finally:
                conn.close()
                s_srv.close()

        t = threading.Thread(target=slow_sender, daemon=True)
        t.start()

        s_cli = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s_cli.connect(("127.0.0.1", port))
        try:
            decoded = recv_message(s_cli)
            self.assertEqual(decoded["type"], MSG_REGISTER)
            self.assertEqual(decoded["payload"]["roll_number"], "22K-0001")
        finally:
            s_cli.close()
            t.join(timeout=3)

    def test_02_question_validation_and_invalid_detection(self) -> None:
        qm = QuestionManager()
        sample_path = os.path.join(ROOT_DIR, "data", "questions.xlsx")
        report = qm.load_excel(sample_path)
        self.assertTrue(report.is_valid)
        self.assertEqual(report.valid_count, 15)

        # Build quiz and ensure zero answer keys are leaked
        quiz_a, key_a, _ = qm.build_student_quiz(seed=101)
        quiz_b, key_b, _ = qm.build_student_quiz(seed=202)
        self.assertEqual(len(quiz_a), 15)
        for q in quiz_a:
            self.assertNotIn("correct_answer", q)
            self.assertNotIn("correct_option", q)
            self.assertEqual(set(q["options"].keys()), {"A", "B", "C", "D"})
        self.assertNotEqual([q["question_id"] for q in quiz_a], [q["question_id"] for q in quiz_b])

        # Verify invalid Excel rejection
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
            bad_path = tmp.name
        try:
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.append(["Question", "Option A", "Option B", "Option C", "Option D", "Correct Answer"])
            ws.append(["Broken MCQ", "Opt1", "", "Opt3", "Opt4", "Z"])
            wb.save(bad_path)
            bad_report = qm.validate_excel(bad_path)
            self.assertFalse(bad_report.is_valid)
            self.assertGreaterEqual(len(bad_report.issues), 2)
        finally:
            if os.path.exists(bad_path):
                os.remove(bad_path)

    def test_03_multi_client_35_concurrent_and_policies(self) -> None:
        # Allocate ephemeral port
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()

        server = SecureExamServer(host="127.0.0.1", port=port, max_clients=100)
        ok, report = server.load_question_bank(os.path.join(ROOT_DIR, "data", "questions.xlsx"))
        self.assertTrue(ok, f"Failed to load sample bank: {report.issues}")
        server.set_duration_minutes(10)
        server.start()

        sockets_to_cleanup = []
        try:
            num_clients = 35
            client_socks = {}
            reg_errors = []
            reg_lock = threading.Lock()

            def register_student(i: int) -> None:
                roll = f"22K-{4000 + i}"
                name = f"Student {i}"
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(5.0)
                sock.connect(("127.0.0.1", port))
                send_message(sock, MSG_REGISTER, make_register(name, roll))
                ack = recv_message(sock)
                with reg_lock:
                    if ack["type"] != MSG_ACK or ack["payload"].get("action") != "REGISTERED":
                        reg_errors.append((roll, ack))
                    client_socks[roll] = sock
                    sockets_to_cleanup.append(sock)

            threads = [threading.Thread(target=register_student, args=(i,)) for i in range(num_clients)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10)

            self.assertEqual(reg_errors, [])
            self.assertEqual(len(client_socks), num_clients)

            # Verify registered students in READY state show WAITING (never SUBMITTED)
            # and cannot be force-submitted before exam starts
            pre_snap = server.get_students_snapshot()
            self.assertTrue(all(s["status"] == "WAITING" for s in pre_snap))
            can_force_pre, _ = server.force_submit_student("22K-4000")
            self.assertFalse(can_force_pre)

            # Single-session enforcement check on duplicate roll
            dup_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            dup_sock.settimeout(5.0)
            dup_sock.connect(("127.0.0.1", port))
            sockets_to_cleanup.append(dup_sock)
            send_message(dup_sock, MSG_REGISTER, make_register("Imposter", "22K-4000"))
            dup_resp = recv_message(dup_sock)
            self.assertEqual(dup_resp["type"], MSG_ERROR)
            self.assertEqual(dup_resp["payload"]["code"], "DUPLICATE_SESSION")
            dup_sock.close()

            # Start examination -> all 35 clients receive shuffled QUIZ without answer keys
            started, msg = server.start_exam()
            self.assertTrue(started, msg)

            # Attempting to reload question bank while RUNNING/PAUSED must return explicit issue
            blocked_ok, blocked_report = server.load_question_bank(
                os.path.join(ROOT_DIR, "data", "questions.xlsx")
            )
            self.assertFalse(blocked_ok)
            self.assertGreaterEqual(len(blocked_report.issues), 1)

            quizzes = {}
            for roll, sock in client_socks.items():
                quiz_msg = recv_message(sock)
                self.assertEqual(quiz_msg["type"], MSG_QUIZ)
                qs = quiz_msg["payload"]["questions"]
                self.assertEqual(len(qs), 15)
                for q in qs:
                    self.assertNotIn("correct_answer", q)
                    self.assertNotIn("correct_option", q)
                quizzes[roll] = qs

            # Test 3-strike violation limit on 22K-4000
            v_sock = client_socks["22K-4000"]
            for strike in (1, 2, 3):
                send_message(
                    v_sock,
                    MSG_VIOLATION,
                    {"event_type": "WINDOW_SWITCH", "detail": f"Test strike {strike}"},
                )
                v_ack = recv_message(v_sock)
                self.assertEqual(v_ack["type"], MSG_ACK)
                self.assertEqual(v_ack["payload"]["action"], "VIOLATION_RECORDED")
                self.assertEqual(v_ack["payload"]["violations"], strike)
                self.assertEqual(v_ack["payload"]["limit_reached"], strike == 3)

            send_message(
                v_sock,
                MSG_SUBMIT,
                {"answers": {quizzes["22K-4000"][0]["question_id"]: "A"}, "reason": "VIOLATION_LIMIT"},
            )
            sub_ack = recv_message(v_sock)
            self.assertEqual(sub_ack["payload"]["action"], "SUBMIT_CONFIRMED")
            self.assertEqual(sub_ack["payload"]["submission_reason"], "VIOLATION_LIMIT")

            # Remaining 34 clients send progress sync + manual submit concurrently
            submit_failures = []

            def complete_student(roll: str) -> None:
                sock = client_socks[roll]
                answers = {q["question_id"]: "B" for q in quizzes[roll][:10]}
                send_message(sock, MSG_ACK, make_ack("PROGRESS_SYNC", answers=answers))
                send_message(sock, MSG_SUBMIT, {"answers": answers, "reason": "MANUAL"})
                while True:
                    resp = recv_message(sock)
                    if resp["type"] == MSG_ACK and resp["payload"].get("action") == "SUBMIT_CONFIRMED":
                        return
                    if resp["type"] == MSG_ERROR:
                        submit_failures.append((roll, resp))
                        return

            sub_threads = [
                threading.Thread(target=complete_student, args=(r,))
                for r in client_socks
                if r != "22K-4000"
            ]
            for t in sub_threads:
                t.start()
            for t in sub_threads:
                t.join(timeout=10)

            self.assertEqual(submit_failures, [])
            records = server.get_grade_records()
            self.assertEqual(len(records), num_clients)

            # Generate sample exported Excel & CSV files in results/
            results_dir = os.path.join(ROOT_DIR, "results")
            xlsx_out = export_results_excel(
                records,
                os.path.join(results_dir, "sample_exam_results.xlsx"),
                exam_title=server.exam_title,
                violation_logs=server.get_all_violation_logs(),
            )
            csv_out = export_results_csv(records, os.path.join(results_dir, "sample_exam_results.csv"))
            self.assertTrue(os.path.isfile(xlsx_out))
            self.assertTrue(os.path.isfile(csv_out))

        finally:
            for s in sockets_to_cleanup:
                try:
                    s.close()
                except OSError:
                    pass
            server.stop()

    def test_04_gui_teacher_and_student_flow(self) -> None:
        import subprocess

        # Run Teacher Dashboard full lifecycle + live monitoring/results refresh in an isolated Tk process
        teacher_script = """
import os, socket, sys, threading, time
sys.path.insert(0, '.')
from protocol import MSG_REGISTER, MSG_QUIZ, MSG_VIOLATION, MSG_SUBMIT, make_register, recv_message, send_message
from server import SecureExamServer
from teacher.dashboard import TeacherDashboardApp

probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
probe.bind(('127.0.0.1', 0))
port = probe.getsockname()[1]
probe.close()

srv = SecureExamServer(host='127.0.0.1', port=port)
srv.start()
app = TeacherDashboardApp(server=srv, base_dir='.')
app.update()

# Connect 2 real TCP student clients while Teacher GUI is live
def run_students():
    s1 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s2 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s1.connect(('127.0.0.1', port))
    s2.connect(('127.0.0.1', port))
    send_message(s1, MSG_REGISTER, make_register('Ayesha Khan', '22K-1001'))
    send_message(s2, MSG_REGISTER, make_register('Bilal Ahmed', '22K-1002'))
    recv_message(s1)
    recv_message(s2)
    srv.start_exam()
    q1 = recv_message(s1)['payload']['questions']
    q2 = recv_message(s2)['payload']['questions']
    send_message(s1, MSG_VIOLATION, {'event_type': 'WINDOW_SWITCH', 'detail': 'Alt+Tab test'})
    recv_message(s1)
    send_message(s1, MSG_SUBMIT, {'answers': {q['question_id']: 'A' for q in q1}, 'reasons': {q['question_id']: 'Matches protocol rule' for q in q1}, 'reason': 'MANUAL'})
    send_message(s2, MSG_SUBMIT, {'answers': {q['question_id']: 'B' for q in q2}, 'reasons': {q['question_id']: 'Selected from lecture notes' for q in q2}, 'reason': 'MANUAL'})
    recv_message(s1)
    recv_message(s2)
    s1.close()
    s2.close()

t = threading.Thread(target=run_students, daemon=True)
t.start()
t.join(timeout=8)

for tab in ('overview', 'questions', 'monitoring', 'results', 'security', 'overview'):
    app.select_tab(tab)
    app.update()

srv.end_exam()
app.update()
app._on_close()
srv.stop()
print('TEACHER_GUI_OK')
"""
        res_t = subprocess.run(
            [sys.executable, "-c", teacher_script],
            cwd=ROOT_DIR,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(res_t.returncode, 0, f"Teacher GUI stderr: {res_t.stderr}")
        self.assertIn("TEACHER_GUI_OK", res_t.stdout)

        # Run Student Portal full view progression (registration -> lobby -> MCQ exam -> receipt) in isolated Tk process
        student_script = """
import sys
sys.path.insert(0, '.')
from client import StudentPortalApp

app = StudentPortalApp()
app.update()
app.reg_view.show_lobby('Ayesha Khan', '22K-1001', 'CSC-334 Quiz', 15)
app.update()

sample_qs = [
    {
        'question_id': 'Q001',
        'question': 'What is Amdahl\\'s Law used for?',
        'options': {'A': 'Memory sizing', 'B': 'Speedup bound', 'C': 'Disk RAID', 'D': 'Packet routing'},
        'marks': 1.0,
        'topic': 'Parallel Computing',
    },
    {
        'question_id': 'Q002',
        'question': 'Which protocol provides reliable byte streams?',
        'options': {'A': 'UDP', 'B': 'ICMP', 'C': 'TCP', 'D': 'ARP'},
        'marks': 1.0,
        'topic': 'Networking',
    },
]
app._in_exam = True
app.exam_view.start_quiz('Ayesha Khan', '22K-1001', 'CSC-334 Quiz', sample_qs, 900, 3)
app.exam_view.tkraise()
app.update()
app.exam_view._select_option('B')
assert app.exam_view.get_questions_missing_reason() == [1]
app.exam_view.txt_reason.insert('1.0', 'Amdahl Law gives parallel speedup upper bound')
app.exam_view._on_reason_key_release()
assert app.exam_view.get_questions_missing_reason() == []
app.exam_view._toggle_mark_review()
app.exam_view._next_question()
app.exam_view._select_option('C')
app.exam_view.txt_reason.insert('1.0', 'TCP guarantees ordered reliable delivery')
app.exam_view._on_reason_key_release()
assert app.exam_view.get_questions_missing_reason() == []
app.exam_view.set_paused(True)
app.update()
app.exam_view.set_paused(False)
app.exam_view.update_violation_badge(1, 3)
app.exam_view.show_warning_banner('Test warning', critical=False)
app.exam_view.show_submission_receipt({
    'name': 'Ayesha Khan',
    'roll_number': '22K-1001',
    'total_questions': 2,
    'attempted': 2,
    'unattempted': 0,
    'correct': 2,
    'wrong': 0,
    'duration_used_seconds': 85,
    'duration_formatted': '01m 25s',
    'violations': 1,
    'submission_reason': 'MANUAL',
    'submitted_at': '2026-12-26 12:15:00',
    'show_score': True,
    'score': 2.0,
    'max_score': 2.0,
    'percentage': 100.0,
    'result_status': 'PASS',
    'question_breakdown': [
        {'question_id': 'Q001', 'topic': 'Parallel Computing', 'question': 'Speedup?', 'selected': 'B', 'status': 'CORRECT', 'student_reason': 'Amdahl Law gives parallel speedup upper bound'},
        {'question_id': 'Q002', 'topic': 'Networking', 'question': 'Stream?', 'selected': 'C', 'status': 'CORRECT', 'student_reason': 'TCP guarantees ordered reliable delivery'},
    ],
})
app.update()
app._submitted = True
app._clean_exit()
print('STUDENT_GUI_OK')
"""
        res_s = subprocess.run(
            [sys.executable, "-c", student_script],
            cwd=ROOT_DIR,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(res_s.returncode, 0, f"Student GUI stderr: {res_s.stderr}")
        self.assertIn("STUDENT_GUI_OK", res_s.stdout)

    def test_05_lockdown_grace_and_single_switch_dedup(self) -> None:
        from unittest.mock import patch
        import customtkinter as ctk
        from student.lockdown import ExamLockdownManager

        root = ctk.CTk()
        root.withdraw()
        events = []
        try:
            mgr = ExamLockdownManager(
                root=root,
                on_violation=lambda et, dt: events.append((et, dt)),
                on_teacher_exit_request=lambda: None,
            )
            mgr.active = True
            mgr._armed = False
            mgr._activate_ts = 100.0

            # Simulate external focus right during startup grace period -> 0 violations
            with patch.object(mgr, "_is_own_foreground", return_value=(False, "Teacher Dashboard")):
                with patch("student.lockdown.time.monotonic", return_value=100.5):
                    mgr._poll_foreground_window()
            self.assertEqual(events, [])

            # Once armed, external focus transitions False -> True: emits exactly 1 violation
            mgr._armed = True
            with patch.object(mgr, "_is_own_foreground", return_value=(False, "Chrome")):
                with patch("student.lockdown.time.monotonic", return_value=110.0):
                    mgr._poll_foreground_window()
                with patch("student.lockdown.time.monotonic", return_value=113.5):
                    mgr._poll_foreground_window()
                with patch("student.lockdown.time.monotonic", return_value=117.0):
                    mgr._poll_foreground_window()
            self.assertEqual(len(events), 1)

            # Sustained external focus >= 10s emits 2nd escalation strike
            with patch.object(mgr, "_is_own_foreground", return_value=(False, "Chrome")):
                with patch("student.lockdown.time.monotonic", return_value=121.0):
                    mgr._poll_foreground_window()
            self.assertEqual(len(events), 2)

            # Returning to exam resets outside-state so a new switch fires Strike 3
            with patch.object(mgr, "_is_own_foreground", return_value=(True, "")):
                with patch("student.lockdown.time.monotonic", return_value=123.0):
                    mgr._poll_foreground_window()
            with patch.object(mgr, "_is_own_foreground", return_value=(False, "Notepad")):
                with patch("student.lockdown.time.monotonic", return_value=126.0):
                    mgr._poll_foreground_window()
            self.assertEqual(len(events), 3)
            mgr.deactivate()
        finally:
            root.destroy()

    def test_06_doc_generation_and_reasoning_receipt(self) -> None:
        from docx import Document as DocxDoc
        from pptx import Presentation
        from reportlab.pdfgen import canvas

        sample_notes = [
            ("Parallel Architectures", "Amdahl's Law: Quantifies the maximum expected speedup of an overall system when only part is improved."),
            ("Synchronization", "Mutex Lock: A mutual exclusion primitive that ensures only one thread enters a critical section."),
            ("Networking", "TCP Framing: A 10-byte zero-padded payload length prefix prevents split or coalesced JSON socket reads."),
            ("Distributed Systems", "CAP Theorem: A distributed data store can simultaneously provide at most two of Consistency, Availability, and Partition Tolerance."),
            ("Concurrency", "Deadlock Avoidance: Resource ordering breaks the circular wait Coffman condition across concurrent threads."),
            ("Python Runtime", "Global Interpreter Lock: Restricts CPython bytecode execution to one thread at a time inside a single process."),
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            # 1. PowerPoint (.pptx)
            pptx_path = os.path.join(tmpdir, "lecture.pptx")
            prs = Presentation()
            for topic, body in sample_notes:
                slide = prs.slides.add_slide(prs.slide_layouts[1])
                slide.shapes.title.text = topic
                slide.placeholders[1].text = body
            prs.save(pptx_path)

            qm = QuestionManager()
            rep_ppt = qm.load_document(pptx_path, max_questions=10)
            self.assertTrue(rep_ppt.is_valid, rep_ppt.issues)
            self.assertEqual(rep_ppt.source_mode, "auto_generated")
            self.assertGreaterEqual(rep_ppt.valid_count, 5)
            for q in rep_ppt.questions:
                self.assertEqual(set(q.options.keys()), {"A", "B", "C", "D"})
                self.assertIn(q.correct_option, {"A", "B", "C", "D"})

            # 2. Word (.docx)
            docx_path = os.path.join(tmpdir, "notes.docx")
            doc = DocxDoc()
            for topic, body in sample_notes:
                doc.add_heading(topic, level=1)
                doc.add_paragraph(body)
            doc.save(docx_path)

            rep_doc = qm.load_document(docx_path, max_questions=10)
            self.assertTrue(rep_doc.is_valid, rep_doc.issues)
            self.assertEqual(rep_doc.source_mode, "auto_generated")
            self.assertGreaterEqual(rep_doc.valid_count, 5)

            # 3. PDF (.pdf)
            pdf_path = os.path.join(tmpdir, "handout.pdf")
            c = canvas.Canvas(pdf_path)
            y = 760
            for topic, body in sample_notes:
                c.drawString(50, y, topic)
                y -= 18
                c.drawString(50, y, body)
                y -= 28
            c.save()

            rep_pdf = qm.load_document(pdf_path, max_questions=10)
            self.assertTrue(rep_pdf.is_valid, rep_pdf.issues)
            self.assertEqual(rep_pdf.source_mode, "auto_generated")
            self.assertGreaterEqual(rep_pdf.valid_count, 5)

            # 4. Unstructured Excel (.xlsx)
            xls_path = os.path.join(tmpdir, "concepts.xlsx")
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.append(["Topic", "Term", "Definition"])
            for topic, body in sample_notes:
                term, defn = body.split(":", 1)
                ws.append([topic, term.strip(), defn.strip()])
            wb.save(xls_path)

            rep_xls = qm.load_document(xls_path, max_questions=10)
            self.assertTrue(rep_xls.is_valid, rep_xls.issues)
            self.assertEqual(rep_xls.source_mode, "auto_generated")
            self.assertGreaterEqual(rep_xls.valid_count, 5)

            # 5. Export generated bank as structured Excel & test reasoning submission receipt over TCP
            exported_q = os.path.join(tmpdir, "saved_bank.xlsx")
            qm.export_questions_to_excel(exported_q)
            self.assertTrue(os.path.isfile(exported_q))

            probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
            probe.close()

            srv = SecureExamServer(host="127.0.0.1", port=port)
            ok, rep_srv = srv.load_question_bank(pptx_path, max_questions=6)
            self.assertTrue(ok, rep_srv.issues)
            srv.start()
            cli = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                cli.settimeout(5.0)
                cli.connect(("127.0.0.1", port))
                send_message(cli, MSG_REGISTER, make_register("Zainab Tariq", "22K-9001"))
                ack = recv_message(cli)
                self.assertEqual(ack["payload"]["action"], "REGISTERED")
                srv.start_exam()
                q_msg = recv_message(cli)
                qs = q_msg["payload"]["questions"]
                time.sleep(1.1)

                answers = {q["question_id"]: "A" for q in qs[:4]}
                reasons = {q["question_id"]: f"Technical reasoning for {q['question_id']}" for q in qs[:4]}
                send_message(cli, MSG_SUBMIT, {"answers": answers, "reasons": reasons, "reason": "MANUAL"})
                receipt = recv_message(cli)["payload"]
                self.assertEqual(receipt["action"], "SUBMIT_CONFIRMED")
                self.assertEqual(receipt["attempted"], 4)
                self.assertEqual(receipt["correct"] + receipt["wrong"], 4)
                self.assertEqual(receipt["unattempted"], len(qs) - 4)
                self.assertGreaterEqual(receipt["duration_used_seconds"], 1)
                self.assertIn("m ", receipt["duration_formatted"])
                self.assertEqual(len(receipt["question_breakdown"]), len(qs))
                for item in receipt["question_breakdown"]:
                    self.assertNotIn("expected", item)
                    if item["question_id"] in reasons:
                        self.assertEqual(item["student_reason"], reasons[item["question_id"]])

                # Verify Excel export contains Student Reasoning sheet
                res_xlsx = os.path.join(tmpdir, "results_with_reasoning.xlsx")
                export_results_excel(srv.get_grade_records(), res_xlsx, violation_logs=srv.get_all_violation_logs())
                wb_res = openpyxl.load_workbook(res_xlsx)
                self.assertIn("Student Reasoning", wb_res.sheetnames)
                ws_r = wb_res["Student Reasoning"]
                self.assertGreaterEqual(ws_r.max_row, 5)
            finally:
                cli.close()
                srv.stop()


if __name__ == "__main__":
    unittest.main(verbosity=2)
