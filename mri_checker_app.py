import json
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
import tkinter as tk
from tkinter import ttk, messagebox

DB_FILE = "mri_history.db"
APP_TITLE = "EMR 연동 타병원 MRI 중복처방 차단기"
LISTEN_HOST = "127.0.0.1"
LISTEN_PORT = 8765

# 기본 규칙 설정
CONFIG = {
    "block_days": 30,          # 차단 기준 일수 (타병원 포함)
    "warn_days": 90,           # 주의 경고 기준 일수
    "check_external": True,    # 타병원 이력 포함 여부
    "require_override_reason": True,
    "timeout_sec": 1.0,        # Fail-Open 타임아웃 (초)
}

def init_db():
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS mri_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_id TEXT NOT NULL,
            patient_name TEXT,
            hospital_name TEXT NOT NULL,
            is_external INTEGER NOT NULL DEFAULT 0,
            exam_date TEXT NOT NULL,
            body_part TEXT NOT NULL,
            edi_code TEXT,
            contrast INTEGER DEFAULT 0
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS check_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            checked_at TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            body_part TEXT NOT NULL,
            result TEXT NOT NULL,
            reason TEXT,
            override_reason TEXT
        )
    """)
    cur.execute("SELECT COUNT(*) FROM mri_records")
    if cur.fetchone()[0] == 0:
        today = datetime.now()
        samples = [
            ("P001", "김철수", "서울대학병원(타병원)", 1, (today - timedelta(days=12)).strftime("%Y-%m-%d"), "Brain", "HE101", 0),
            ("P001", "김철수", "본원", 0, (today - timedelta(days=180)).strftime("%Y-%m-%d"), "L-Spine", "HE201", 0),
            ("P002", "이영희", "부산삼성병원(타병원)", 1, (today - timedelta(days=45)).strftime("%Y-%m-%d"), "Knee(Rt)", "HE301", 1),
            ("P003", "박민수", "연세의료원(타병원)", 1, (today - timedelta(days=5)).strftime("%Y-%m-%d"), "C-Spine", "HE202", 0),
            ("P004", "정수진", "본원", 0, (today - timedelta(days=120)).strftime("%Y-%m-%d"), "Brain", "HE101", 0),
        ]
        cur.executemany("""
            INSERT INTO mri_records (patient_id, patient_name, hospital_name, is_external, exam_date, body_part, edi_code, contrast)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, samples)
    conn.commit()
    conn.close()

def evaluate_mri_order(patient_id: str, body_part: str, order_date_str: str = None, contrast: int = 0):
    if not order_date_str:
        order_date_str = datetime.now().strftime("%Y-%m-%d")
    order_dt = datetime.strptime(order_date_str, "%Y-%m-%d")

    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    if CONFIG["check_external"]:
        cur.execute(
            "SELECT * FROM mri_records WHERE patient_id = ? AND body_part = ? ORDER BY exam_date DESC",
            (patient_id.strip(), body_part.strip())
        )
    else:
        cur.execute(
            "SELECT * FROM mri_records WHERE patient_id = ? AND body_part = ? AND is_external = 0 ORDER BY exam_date DESC",
            (patient_id.strip(), body_part.strip())
        )
    rows = cur.fetchall()
    conn.close()

    for r in rows:
        exam_dt = datetime.strptime(r["exam_date"], "%Y-%m-%d")
        diff_days = (order_dt - exam_dt).days
        if diff_days < 0:
            continue
        source = "타병원" if r["is_external"] else "본원"
        if diff_days <= CONFIG["block_days"]:
            return {
                "status": "BLOCK",
                "message": f"[처방 차단] {source}({r['hospital_name']})에서 {diff_days}일 전({r['exam_date']}) 동일 부위({r['body_part']}) MRI 촬영 이력이 존재합니다.",
                "matched_record": dict(r),
                "days_diff": diff_days,
            }
        elif diff_days <= CONFIG["warn_days"]:
            return {
                "status": "WARN",
                "message": f"[중복 주의] {source}({r['hospital_name']})에서 {diff_days}일 전({r['exam_date']}) 동일 부위({r['body_part']}) MRI 촬영 이력이 있습니다.",
                "matched_record": dict(r),
                "days_diff": diff_days,
            }

    return {
        "status": "PASS",
        "message": "[정상 통과] 최근 기준일 이내 중복 MRI 촬영 이력이 없습니다.",
        "matched_record": None,
        "days_diff": None,
    }

def log_check(patient_id: str, body_part: str, result: str, reason: str, override_reason: str = ""):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO check_logs (checked_at, patient_id, body_part, result, reason, override_reason)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), patient_id, body_part, result, reason, override_reason))
    conn.commit()
    conn.close()


class EMRWebhookHandler(BaseHTTPRequestHandler):
    app_ref = None

    def _send_json(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != "/check":
            self._send_json(404, {"error": "Not Found. Use POST /check"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8")
            data = json.loads(raw)
            patient_id = data.get("patient_id", "")
            body_part = data.get("body_part", "")
            order_date = data.get("order_date")
            contrast = int(data.get("contrast", 0))

            res = evaluate_mri_order(patient_id, body_part, order_date, contrast)
            log_check(patient_id, body_part, res["status"], res["message"])

            if self.app_ref:
                self.app_ref.after(0, self.app_ref.on_external_check, patient_id, body_part, res)

            self._send_json(200, res)
        except Exception as e:
            # Fail-Open 원칙: 예외 시 처방 차단하지 않고 PASS 반환
            self._send_json(200, {"status": "PASS", "message": f"Fail-Open (오류로 통과): {e}"})

    def log_message(self, format, *args):
        return


class MRICheckerApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("760x560")
        self.configure(bg="#f4f6f9")
        self._build_ui()
        self._refresh_history()
        self._start_webhook_server()

    def _build_ui(self):
        header = tk.Frame(self, bg="#1e3a5f", height=58)
        header.pack(fill="x")
        tk.Label(
            header,
            text=APP_TITLE,
            fg="white",
            bg="#1e3a5f",
            font=("Malgun Gothic", 14, "bold"),
        ).pack(side="left", padx=18, pady=12)
        tk.Label(
            header,
            text=f"EMR 연동 대기: http://{LISTEN_HOST}:{LISTEN_PORT}/check",
            fg="#cbd5e1",
            bg="#1e3a5f",
            font=("Malgun Gothic", 9),
        ).pack(side="right", padx=18)

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=14, pady=12)

        # 탭 1: 수동/시뮬레이션 검증
        tab_check = ttk.Frame(nb, padding=14)
        nb.add(tab_check, text="실시간 중복처방 검증")

        frm = ttk.LabelFrame(tab_check, text="처방 정보 입력 (EMR 연동 수신 항목)", padding=12)
        frm.pack(fill="x")

        ttk.Label(frm, text="환자 ID:").grid(row=0, column=0, sticky="w", padx=6, pady=6)
        self.ent_pid = ttk.Entry(frm, width=18)
        self.ent_pid.insert(0, "P001")
        self.ent_pid.grid(row=0, column=1, padx=6, pady=6)

        ttk.Label(frm, text="촬영 부위:").grid(row=0, column=2, sticky="w", padx=6, pady=6)
        self.cmb_part = ttk.Combobox(frm, values=["Brain", "C-Spine", "L-Spine", "Knee(Rt)", "Knee(Lt)", "Shoulder(Rt)"], width=18)
        self.cmb_part.set("Brain")
        self.cmb_part.grid(row=0, column=3, padx=6, pady=6)

        btn_check = ttk.Button(frm, text="중복 체크 실행", command=self.run_manual_check)
        btn_check.grid(row=0, column=4, padx=10, pady=6)

        self.lbl_result = tk.Label(
            tab_check,
            text="환자 ID와 촬영 부위를 입력하고 '중복 체크 실행'을 누르세요.",
            bg="#e2e8f0",
            fg="#1e293b",
            font=("Malgun Gothic", 11, "bold"),
            wraplength=680,
            justify="left",
            padx=14,
            pady=18,
        )
        self.lbl_result.pack(fill="x", pady=14)

        # 예외 사유 입력
        ovr = ttk.LabelFrame(tab_check, text="예외 승인 (차단/주의 시 의학적 사유 기록)", padding=10)
        ovr.pack(fill="x")
        self.ent_override = ttk.Entry(ovr, width=62)
        self.ent_override.pack(side="left", padx=6)
        ttk.Button(ovr, text="예외 승인 로그 저장", command=self.save_override).pack(side="left", padx=6)

        # 탭 2: 타병원/본원 이력 관리
        tab_hist = ttk.Frame(nb, padding=14)
        nb.add(tab_hist, text="MRI 촬영 이력 DB")

        cols = ("patient_id", "patient_name", "hospital_name", "source", "exam_date", "body_part")
        self.tree = ttk.Treeview(tab_hist, columns=cols, show="headings", height=14)
        headers = [("patient_id", "환자ID", 80), ("patient_name", "이름", 80), ("hospital_name", "병원명", 170), ("source", "구분", 70), ("exam_date", "촬영일", 100), ("body_part", "부위", 110)]
        for c, t, w in headers:
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor="center")
        self.tree.pack(fill="both", expand=True)

        ttk.Button(tab_hist, text="이력 새로고침", command=self._refresh_history).pack(anchor="e", pady=8)

    def run_manual_check(self):
        pid = self.ent_pid.get().strip()
        part = self.cmb_part.get().strip()
        if not pid or not part:
            messagebox.showwarning("입력 오류", "환자 ID와 촬영 부위를 입력하세요.")
            return
        res = evaluate_mri_order(pid, part)
        log_check(pid, part, res["status"], res["message"])
        self._display_result(res)

    def on_external_check(self, pid, part, res):
        self.ent_pid.delete(0, "end")
        self.ent_pid.insert(0, pid)
        self.cmb_part.set(part)
        self._display_result(res)
        if res["status"] == "BLOCK":
            self.lift()
            self.attributes("-topmost", True)
            messagebox.showerror("MRI 중복처방 차단", res["message"])
            self.attributes("-topmost", False)

    def _display_result(self, res):
        status = res["status"]
        color = {"BLOCK": "#fee2e2", "WARN": "#fef3c7", "PASS": "#dcfce7"}.get(status, "#e2e8f0")
        fg = {"BLOCK": "#991b1b", "WARN": "#92400e", "PASS": "#166534"}.get(status, "#1e293b")
        self.lbl_result.config(text=res["message"], bg=color, fg=fg)

    def save_override(self):
        reason = self.ent_override.get().strip()
        if not reason:
            messagebox.showwarning("사유 누락", "예외 승인 사유를 입력해 주세요.")
            return
        pid = self.ent_pid.get().strip()
        part = self.cmb_part.get().strip()
        log_check(pid, part, "OVERRIDE", "의사 예외 승인", reason)
        self.ent_override.delete(0, "end")
        messagebox.showinfo("저장 완료", "예외 승인 사유가 감사 로그에 저장되었습니다.")

    def _refresh_history(self):
        for i in self.tree.get_children():
            self.tree.delete(i)
        conn = sqlite3.connect(DB_FILE)
        cur = conn.cursor()
        cur.execute("SELECT patient_id, patient_name, hospital_name, is_external, exam_date, body_part FROM mri_records ORDER BY exam_date DESC")
        for r in cur.fetchall():
            src = "타병원" if r[3] else "본원"
            self.tree.insert("", "end", values=(r[0], r[1], r[2], src, r[4], r[5]))
        conn.close()

    def _start_webhook_server(self):
        EMRWebhookHandler.app_ref = self
        def serve():
            server = HTTPServer((LISTEN_HOST, LISTEN_PORT), EMRWebhookHandler)
            server.serve_forever()
        t = threading.Thread(target=serve, daemon=True)
        t.start()


if __name__ == "__main__":
    init_db()
    app = MRICheckerApp()
    app.mainloop()
