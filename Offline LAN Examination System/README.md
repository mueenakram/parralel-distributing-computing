# SecureExam – Offline LAN Examination System (CSC-334)

**SecureExam** is a multi-client desktop examination management and proctoring platform built for **CSC-334 Parallel and Distributed Computing**. It enables an instructor on a local Wi-Fi or Ethernet LAN to host, manage, monitor, and grade secure MCQ examinations across 30+ concurrent student terminals without internet access.

---

## System Architecture

```
+-----------------------------------+           TCP Sockets + 10-byte zfill JSON
|        Teacher Server             | <==========================================> Student 1 (client.py)
|   server.py + teacher/ GUI        | <==========================================> Student 2 (client.py)
| • Question Bank Validation        | <==========================================> Student N (30+ clients)
| • Server-Authoritative Timer      |
| • Live Monitoring & Grading       |     All communication runs offline on local Wi-Fi / Ethernet LAN
+-----------------------------------+
```

---

## Project Structure

| File / Folder | Purpose |
| :--- | :--- |
| `server.py` | Multi-threaded TCP server (`SecureExamServer`), 30+ client concurrency, `threading.RLock` state protection, server-authoritative clock, and Teacher GUI launcher. |
| `client.py` | Student TCP client (`StudentPortalApp`), background receiver thread, queue-dispatched UI sync, and Student Portal launcher. |
| `protocol.py` | Wire protocol implementing **10-byte zero-padded payload headers** (`zfill(10)`), partial-read safe `recv_exact()`, UTF-8 JSON encoding, and the 6 message types (`REGISTER`, `QUIZ`, `VIOLATION`, `SUBMIT`, `ACK`, `ERROR`). |
| `question_manager.py` | Pandas + OpenPyXL Excel question bank loader, row-by-row validator, multi-format routing, and per-student question/option shuffler (never transmits answer keys). |
| `document_generator.py` | Offline technical MCQ generator converting PowerPoint (`.pptx`), PDF (`.pdf`), Word (`.docx`), and unstructured Excel notes into validated 4-option MCQs with zero internet access. |
| `grading.py` | Server-side automatic grading engine, cohort statistics calculator, CSV exporter, and styled OpenPyXL Excel report generator (including Violation Audit Log & Student Reasoning sheets). |
| `ui_theme.py` | Shared blue-and-white commercial UI palette, typography, rounded KPI cards, and semantic status pills. |
| `teacher/dashboard.py` | Teacher Admin Dashboard GUI (`Overview`, `Question Bank`, `Live Monitoring`, `Results & Analytics`, `Server & Security`). |
| `teacher/monitoring.py` | Live Student Monitoring table and `StudentDetailModal` for individual student inspection, violation timelines, submitted answers/reasoning, and force-submit / unlock actions. |
| `teacher/results.py` | Results table, embedded Matplotlib score distribution & outcome charts, and Excel/CSV export buttons. |
| `student/registration.py` | Student registration form (name, roll number, LAN IP/port validation) and waiting lobby. |
| `student/exam_window.py` | Full-screen MCQ interface with dynamic questions, 4 clickable options, mandatory justification per attempted question, Previous/Next/Grid navigation, countdown timer, and detailed post-submission result receipt (Correct, Wrong, Time Taken, Per-Question Reasoning). |
| `student/lockdown.py` | Anti-cheating kiosk manager (`ExamLockdownManager`) and Teacher-Authorized Exit passcode modal. |
| `data/questions.xlsx` | Sample validated 15-question CSC-334 Excel question bank. |
| `results/` | Default directory for exported `.xlsx` and `.csv` exam reports. |

---

## Installation

1. Ensure **Python 3.10+** is installed.
2. Install dependencies from `requirements.txt`:

```bash
pip install -r requirements.txt
```

---

## Running on Local LAN (Wi-Fi / Ethernet) or Localhost

### 1. Start the Teacher Server & Admin Dashboard
```bash
python server.py
```
- The sidebar displays your **LAN Server Endpoint** (e.g. `192.168.1.10:5555`).
- The sample question bank (`data/questions.xlsx`) is automatically loaded and validated on startup, or you can upload any `.pptx`, `.pdf`, `.docx`, or `.xlsx` file in the **Question Bank** tab to auto-generate technical MCQs offline.
- Set the exam duration (in minutes) and click **Start Exam** once students connect.

### 2. Start Student Clients (Run on 2+ Terminals or Windows)
```bash
python client.py
```
- Enter **Full Name**, **Roll Number** (e.g., `22K-4001`), and the Teacher's **Server IP** (`127.0.0.1` on the same machine, or the Teacher's LAN IP shown in the Teacher sidebar over Wi-Fi/Ethernet) with Port `5555`.
- Once connected, the student enters the Waiting Lobby and automatically enters Full-Screen Kiosk Exam mode when the Teacher clicks **Start Exam**.

> **Windows Firewall Tip for LAN Testing:** When running `python server.py` or `SecureExam_Teacher.exe` on a new Wi-Fi/Ethernet network for the first time, allow Private Network access when prompted—or open TCP port `5555` in an elevated PowerShell:
> ```powershell
> New-NetFirewallRule -DisplayName "SecureExam LAN TCP 5555" -Direction Inbound -LocalPort 5555 -Protocol TCP -Action Allow -Profile Private
> ```

---

## Standalone Windows Executables (`.exe`)

Pre-built standalone Windows executables are included in `dist/` (no Python installation required on lab PCs):

| Executable | Role | How to Run |
| :--- | :--- | :--- |
| `dist/SecureExam_Teacher.exe` | Teacher Server & Admin Dashboard | Run on the instructor PC; note the **LAN Server Endpoint** IP in the bottom-left sidebar. |
| `dist/SecureExam_Student.exe` | Student Examination Portal | Copy to student lab PCs; enter Name, Roll No, and Teacher's LAN IP (`5555`). |

To rebuild the `.exe` bundles from source:
```powershell
pyinstaller SecureExam_Teacher.spec
pyinstaller SecureExam_Student.spec
```

---

## Dual-Portal Live Demo Video

Watch both portals communicating live over TCP sockets in [`demo/SecureExam_Dual_Portal_Demo.mp4`](demo/SecureExam_Dual_Portal_Demo.mp4) — demonstrating offline PPTX-to-MCQ auto-generation, LAN multi-student registration, mandatory per-question student justification, anti-cheating violation tracking, detailed student result receipts (Correct, Wrong, Time Taken, Written Reasoning), and Teacher Excel/CSV export.

---

## Anti-Cheating Features & OS-Level Limitations

1. **Full-Screen Kiosk Mode:** Locks the exam window fullscreen topmost and intercepts window close events.
2. **Focus-Out Detection:** Detects focus leaving the exam application via Tkinter `<FocusOut>` and process-level checks.
3. **Window-Switch Violation Reporting:** Monitors foreground window changes (`GetForegroundWindow` on Windows) and immediately sends `VIOLATION` events with the switched window title.
4. **Keyboard & Clipboard Restrictions:** Intercepts `Ctrl+C`, `Ctrl+V`, `Ctrl+X`, `Ctrl+A`, `Alt+Tab`, `Alt+F4`, `F1`–`F12`, `PrintScreen`, right-click menus, and periodically clears the clipboard while active.
5. **Random Question & Option Ordering:** Each student receives an independently shuffled question sequence and option mapping while answer keys stay exclusively on the server.
6. **Server-Authoritative Timer & Single-Session Enforcement:** Server monotonic clock governs remaining time (`TIME_SYNC` / `TIME_EXPIRED`), and duplicate roll-number logins are blocked.
7. **3-Strike Automatic Submission:** Reaching `3 / 3` violations automatically locks and submits the exam (`VIOLATION_LIMIT`).
8. **Teacher-Authorized Exit:** Press `Ctrl+Shift+Q` (or click **Teacher Exit**) and enter the Teacher Override Passcode (default: `TEACHER123`, configurable in **Server & Security**) to exit kiosk mode safely.

### Documented OS-Level Limitations
- SecureExam **never permanently alters operating system settings, registry keys, or group policies**.
- Because unprivileged user-space GUI applications cannot intercept kernel-reserved OS sequences (`Ctrl+Alt+Del`, `Win+L`) or low-level OS desktop switchers without kernel drivers, SecureExam relies on non-destructive kiosk enforcement combined with active foreground-window and focus-out monitoring so any OS-level escape attempt is immediately detected, logged, counted toward the 3-strike limit, and pulled back into focus.
