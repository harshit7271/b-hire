"""Hosted one-click web dashboard for non-technical stakeholders.

Provides a clean executive UI with a single "Run Demo Check" button, live
14-step checklist progress, clear PASS/FAIL banner, failure screenshot preview,
and an HTML summary report. Works both locally and on hosted cloud platforms
(Render, Railway, Fly.io, EC2, or internal servers) via ``PORT`` and ``HOSTED_MODE``.
"""

import argparse
from datetime import datetime
from functools import partial
import hmac
import html
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import threading
import time
from urllib.parse import urlparse
import webbrowser

PROJECT_ROOT = Path(__file__).resolve().parent
ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
REPORTS_DIR = ARTIFACTS_DIR / "reports"
SCREENSHOT_PATH = (
    ARTIFACTS_DIR
    / "screenshots"
    / "test_full_candidate_onboarding_journey[chromium]_failure.png"
)

STAGE_PATTERNS: list[tuple[str, str]] = [
    (r"Step 1:", "1. Sign In to BlingHire"),
    (r"Resetting page state|Menu Action: Reset", "2. Reset Demo Session"),
    (r"Step 2:", "3. Start Application"),
    (r"Step 3:", "4. Candidate Details & Resume"),
    (r"Step 4:", "5. Intro Video Acknowledgement"),
    (r"Step 5:", "6. Pre-Screening Questions"),
    (r"Step 6:", "7. Skills Assessment"),
    (r"Step 7:", "8. AI Interview & Selfie Check"),
    (r"Step 8:", "9. Schedule Interview"),
    (r"Step 9:", "10. Offer Letter Details"),
    (r"Step 9b:", "11. Review & Accept Offer Letter"),
    (r"Step 10:", "12. Workday Background Check"),
    (r"Uploading documents for stage: New Orientation", "13. New Orientation Docs"),
    (r"Uploading documents for stage: Onboarding Experience", "14. Onboarding Experience Docs"),
    (r"Step 13:", "15. Production Skill Training"),
]

STAGE_LABELS: list[str] = [label for _, label in STAGE_PATTERNS]


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def is_hosted_mode() -> bool:
    """Detect server/headless hosting environment."""
    if os.getenv("HOSTED_MODE") is not None:
        return _parse_bool(os.getenv("HOSTED_MODE"), default=False)
    if os.getenv("PORT") is not None:
        return True
    if sys.platform.startswith("linux") and not os.getenv("DISPLAY"):
        return True
    return False


def resolve_python_executable() -> str:
    """Locate the project virtual environment Python if available, else sys.executable."""
    candidates = [
        PROJECT_ROOT / ".venv" / "Scripts" / "python.exe",
        PROJECT_ROOT.parent / ".venv" / "Scripts" / "python.exe",
        PROJECT_ROOT / ".venv" / "bin" / "python",
        PROJECT_ROOT.parent / ".venv" / "bin" / "python",
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return sys.executable


class DemoRunManager:
    """Manages single-flight pytest E2E execution and captures live run telemetry."""

    def __init__(self, *, hosted: bool, access_pin: str = "") -> None:
        self._lock = threading.Lock()
        self._process: subprocess.Popen[str] | None = None
        self.hosted = hosted
        self.access_pin = access_pin.strip()
        self.status: str = "idle"
        self.started_at: str | None = None
        self.finished_at: str | None = None
        self.started_ts: float | None = None
        self.duration_s: float = 0.0
        self.return_code: int | None = None
        self.current_stage: str = "Ready to check the BlingHire demo"
        self.completed_stages: list[str] = []
        self.failed_stage: str | None = None
        self.logs: list[str] = []
        self.report_path: Path | None = None

    def verify_pin(self, provided_pin: str | None) -> bool:
        """Verify optional passcode in constant time."""
        if not self.access_pin:
            return True
        return hmac.compare_digest(self.access_pin, (provided_pin or "").strip())

    def snapshot(self) -> dict:
        """Return a thread-safe status snapshot for the UI."""
        with self._lock:
            elapsed = self.duration_s
            if self.status == "running" and self.started_ts is not None:
                elapsed = round(time.monotonic() - self.started_ts, 1)
            return {
                "status": self.status,
                "hosted_mode": self.hosted,
                "requires_pin": bool(self.access_pin),
                "started_at": self.started_at,
                "finished_at": self.finished_at,
                "duration_s": elapsed,
                "return_code": self.return_code,
                "current_stage": self.current_stage,
                "stages": STAGE_LABELS,
                "completed_stages": list(self.completed_stages),
                "failed_stage": self.failed_stage,
                "total_stages": len(STAGE_LABELS),
                "logs": list(self.logs[-300:]),
                "has_report": bool(self.report_path and self.report_path.exists()),
                "has_failure_screenshot": (
                    self.status == "failed" and SCREENSHOT_PATH.exists()
                ),
            }

    def start_run(
        self,
        *,
        headed: bool | None = None,
        step_wait: float | None = None,
        reset_on_completion: bool = False,
    ) -> tuple[bool, str]:
        """Start the E2E suite in a background thread if no run is active."""
        effective_headed = (not self.hosted) if headed is None else (headed and not self.hosted)
        effective_wait = (0.0 if self.hosted else 1.5) if step_wait is None else step_wait
        with self._lock:
            if self.status == "running":
                return False, "A demo check is already running. Please wait for it to finish."

            self.status = "running"
            self.started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self.finished_at = None
            self.started_ts = time.monotonic()
            self.duration_s = 0.0
            self.return_code = None
            self.current_stage = "Starting check..."
            self.completed_stages = []
            self.failed_stage = None
            self.logs = [f"[{self.started_at}] Starting BlingHire Demo Health Check..."]

        thread = threading.Thread(
            target=self._execute_pytest,
            kwargs={
                "headed": effective_headed,
                "step_wait": effective_wait,
                "reset_on_completion": reset_on_completion,
            },
            daemon=True,
        )
        thread.start()
        return True, "Started"

    def stop_run(self) -> tuple[bool, str]:
        """Terminate an active test run."""
        with self._lock:
            proc = self._process
            if self.status != "running" or proc is None:
                return False, "No active run to stop."
            proc.terminate()
            self.logs.append("[Runner] Stop requested by user...")
            return True, "Stopping run"

    def _update_stage_from_line(self, line: str) -> None:
        for pattern, label in STAGE_PATTERNS:
            if re.search(pattern, line):
                if self.current_stage in STAGE_LABELS and self.current_stage != label:
                    if self.current_stage not in self.completed_stages:
                        self.completed_stages.append(self.current_stage)
                self.current_stage = label
                break

    def _write_html_report(self) -> None:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        report_file = REPORTS_DIR / "latest_report.html"
        badge_color = "#16a34a" if self.status == "passed" else "#dc2626"
        headline = (
            "Everything is working!"
            if self.status == "passed"
            else f"Issue found at: {self.failed_stage or self.current_stage}"
        )
        escaped_logs = html.escape("\n".join(self.logs))
        stages_html = "".join(
            f"<li>{html.escape(stage)}</li>" for stage in self.completed_stages
        )
        screenshot_block = ""
        if self.status != "passed" and SCREENSHOT_PATH.exists():
            screenshot_block = (
                "<p><strong>Failure Screenshot:</strong> "
                f"<code>{html.escape(str(SCREENSHOT_PATH))}</code></p>"
            )

        content = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>BlingHire Demo Check Report</title>
  <style>
    body {{ font-family: Segoe UI, Arial, sans-serif; margin: 32px; color: #0f172a; background: #f8fafc; }}
    .card {{ background: #fff; border-radius: 12px; padding: 24px; max-width: 960px; box-shadow: 0 2px 10px rgba(0,0,0,0.06); }}
    .badge {{ display: inline-block; padding: 6px 14px; border-radius: 999px; color: #fff; font-weight: 700; background: {badge_color}; }}
    pre {{ background: #0f172a; color: #e2e8f0; padding: 16px; border-radius: 8px; overflow-x: auto; font-size: 12px; }}
  </style>
</head>
<body>
  <div class="card">
    <h1>BlingHire Daily Health Check</h1>
    <p><span class="badge">{html.escape(self.status.upper())}</span> &nbsp; <strong>{html.escape(headline)}</strong></p>
    <p><strong>Started:</strong> {html.escape(self.started_at or '-')}<br/>
       <strong>Finished:</strong> {html.escape(self.finished_at or '-')}<br/>
       <strong>Duration:</strong> {self.duration_s:.1f}s</p>
    {screenshot_block}
    <h3>Completed Steps ({len(self.completed_stages)}/{len(STAGE_LABELS)})</h3>
    <ul>{stages_html or '<li>No steps completed</li>'}</ul>
    <h3>Technical Log</h3>
    <pre>{escaped_logs}</pre>
  </div>
</body>
</html>
"""
        report_file.write_text(content, encoding="utf-8")
        self.report_path = report_file

    def _execute_pytest(
        self,
        *,
        headed: bool,
        step_wait: float,
        reset_on_completion: bool,
    ) -> None:
        python_exe = resolve_python_executable()
        cmd = [
            python_exe,
            "-m",
            "pytest",
            "-m",
            "e2e",
            f"--step-wait={step_wait}",
        ]
        if headed:
            cmd.append("--headed")

        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        env["RESET_ON_COMPLETION"] = "true" if reset_on_completion else "false"
        if self.hosted:
            env.setdefault("USE_FAKE_CAMERA", "true")
            env.setdefault("STAGE_WAIT_SECONDS", "0")
            env.setdefault("ENABLE_TRACE", "false")

        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(PROJECT_ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
            )
            with self._lock:
                self._process = proc

            assert proc.stdout is not None
            for raw_line in proc.stdout:
                line = raw_line.rstrip()
                with self._lock:
                    self.logs.append(line)
                    self._update_stage_from_line(line)

            exit_code = proc.wait()
        except Exception as exc:
            with self._lock:
                self.logs.append(f"[Runner Error] {exc}")
            exit_code = 1

        with self._lock:
            self._process = None
            self.return_code = exit_code
            self.finished_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            if self.started_ts is not None:
                self.duration_s = round(time.monotonic() - self.started_ts, 1)
            if exit_code == 0:
                if self.current_stage in STAGE_LABELS and self.current_stage not in self.completed_stages:
                    self.completed_stages.append(self.current_stage)
                self.status = "passed"
                self.current_stage = f"All {len(STAGE_LABELS)} demo steps passed!"
            else:
                self.status = "failed"
                self.failed_stage = (
                    self.current_stage if self.current_stage in STAGE_LABELS else "Startup / Login"
                )
                self.current_stage = f"Issue found at {self.failed_stage}"
            self._write_html_report()


DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>BlingHire Daily Health Check</title>
  <style>
    :root {
      --bg: #f1f5f9;
      --card: #ffffff;
      --border: #e2e8f0;
      --text: #0f172a;
      --muted: #64748b;
      --primary: #2563eb;
      --primary-hover: #1d4ed8;
      --green-bg: #dcfce7;
      --green-fg: #166534;
      --red-bg: #fee2e2;
      --red-fg: #991b1b;
      --amber-bg: #fef3c7;
      --amber-fg: #92400e;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0; padding: 32px 16px;
      font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
      background: var(--bg);
      color: var(--text);
    }
    .container { max-width: 780px; margin: 0 auto; }
    .card {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 18px;
      padding: 28px;
      box-shadow: 0 10px 30px rgba(15, 23, 42, 0.06);
    }
    .top { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; flex-wrap: wrap; }
    h1 { margin: 0; font-size: 26px; font-weight: 700; }
    .subtitle { margin: 6px 0 0; color: var(--muted); font-size: 15px; }
    .banner {
      margin: 22px 0; padding: 16px 18px; border-radius: 12px;
      border: 1px solid var(--border); background: #f8fafc;
      display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap;
    }
    .banner.running { background: var(--amber-bg); color: var(--amber-fg); border-color: #fde68a; }
    .banner.passed { background: var(--green-bg); color: var(--green-fg); border-color: #bbf7d0; }
    .banner.failed { background: var(--red-bg); color: var(--red-fg); border-color: #fecaca; }
    .banner-title { font-weight: 700; font-size: 16px; }
    .banner-meta { font-size: 13px; opacity: 0.9; }
    .cta-row { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 18px; }
    .btn-run {
      background: var(--primary); color: #fff; border: none;
      padding: 15px 28px; border-radius: 12px; font-size: 17px; font-weight: 700;
      cursor: pointer; box-shadow: 0 4px 12px rgba(37, 99, 235, 0.25);
    }
    .btn-run:hover:not(:disabled) { background: var(--primary-hover); }
    .btn-run:disabled { opacity: 0.55; cursor: not-allowed; }
    .btn-stop {
      background: #e2e8f0; color: #334155; border: none;
      padding: 14px 18px; border-radius: 12px; font-size: 14px; font-weight: 600; cursor: pointer;
    }
    .btn-stop:disabled { display: none; }
    .pin-input {
      padding: 13px 14px; border: 1px solid var(--border); border-radius: 10px;
      font-size: 15px; width: 150px;
    }
    .pin-input.hidden { display: none; }
    .local-opt { font-size: 14px; color: var(--muted); display: inline-flex; align-items: center; gap: 6px; }
    .local-opt.hidden { display: none; }
    .progress-wrap {
      background: #e2e8f0; border-radius: 999px; height: 10px; overflow: hidden; margin-bottom: 22px;
    }
    .progress-bar {
      height: 100%; width: 0%; background: #2563eb; transition: width 0.3s ease;
    }
    .progress-bar.passed { background: #16a34a; }
    .progress-bar.failed { background: #dc2626; }
    .checklist {
      display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
      gap: 10px; margin-bottom: 20px;
    }
    .step-item {
      padding: 10px 12px; border-radius: 10px; border: 1px solid var(--border);
      font-size: 13.5px; display: flex; align-items: center; gap: 8px;
      background: #fff; color: var(--muted);
    }
    .step-item.done { background: #f0fdf4; border-color: #bbf7d0; color: #166534; font-weight: 600; }
    .step-item.active { background: #eff6ff; border-color: #93c5fd; color: #1d4ed8; font-weight: 700; }
    .step-item.fail { background: #fef2f2; border-color: #fecaca; color: #991b1b; font-weight: 700; }
    .links-row { display: flex; gap: 10px; flex-wrap: wrap; margin-bottom: 16px; }
    .link-btn {
      padding: 9px 14px; border-radius: 9px; border: 1px solid var(--border);
      background: #f8fafc; color: #1d4ed8; text-decoration: none; font-size: 13.5px; font-weight: 600;
    }
    .link-btn.hidden { display: none; }
    details { margin-top: 8px; border-top: 1px solid var(--border); padding-top: 14px; }
    summary { cursor: pointer; font-size: 13.5px; color: var(--muted); font-weight: 600; }
    pre.logs {
      margin-top: 10px; background: #0f172a; color: #e2e8f0; border-radius: 10px;
      padding: 12px; height: 260px; overflow-y: auto; font-size: 12px; white-space: pre-wrap;
    }
  </style>
</head>
<body>
  <div class="container">
    <div class="card">
      <div class="top">
        <div>
          <h1>BlingHire Daily Health Check</h1>
          <p class="subtitle">Click one button to test the complete candidate journey end-to-end.</p>
        </div>
      </div>

      <div id="banner" class="banner">
        <div>
          <div id="bannerTitle" class="banner-title">Ready to test</div>
          <div id="bannerMeta" class="banner-meta">No check run yet in this session</div>
        </div>
        <div id="durationText" class="banner-meta"></div>
      </div>

      <div class="cta-row">
        <input id="pinInput" type="password" class="pin-input hidden" placeholder="Enter Passcode" />
        <button id="runBtn" class="btn-run" onclick="startDemo()">&#9654; Run Demo Check</button>
        <button id="stopBtn" class="btn-stop" onclick="stopDemo()" disabled>Stop Check</button>
        <label id="headedWrap" class="local-opt hidden">
          <input type="checkbox" id="headedChk" checked />
          Watch browser on screen
        </label>
      </div>

      <div class="progress-wrap"><div id="progressBar" class="progress-bar"></div></div>

      <div id="checklist" class="checklist"></div>

      <div class="links-row">
        <a id="reportLink" class="link-btn hidden" href="/report" target="_blank">Open Summary Report</a>
        <a id="shotLink" class="link-btn hidden" href="/screenshot" target="_blank">View Failure Screenshot</a>
      </div>

      <details>
        <summary>Technical Details (For QA / Engineering)</summary>
        <pre id="logsBox" class="logs">Waiting for first run...</pre>
      </details>
    </div>
  </div>

  <script>
    let isHosted = false;

    async function startDemo() {
      const payload = {
        pin: document.getElementById('pinInput').value || '',
        headed: isHosted ? false : document.getElementById('headedChk').checked,
        step_wait: isHosted ? 0 : 1.5
      };
      const res = await fetch('/api/run', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      if (!res.ok) {
        const err = await res.json();
        alert(err.message || 'Could not start demo check');
      }
      refreshStatus();
    }

    async function stopDemo() {
      const pin = document.getElementById('pinInput').value || '';
      await fetch('/api/stop', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pin })
      });
      refreshStatus();
    }

    function renderChecklist(data) {
      const container = document.getElementById('checklist');
      const doneSet = new Set(data.completed_stages);
      container.innerHTML = data.stages.map((label) => {
        let cls = 'step-item';
        let icon = '&#9675;';
        if (doneSet.has(label)) {
          cls += ' done';
          icon = '&#10004;';
        } else if (data.status === 'failed' && data.failed_stage === label) {
          cls += ' fail';
          icon = '&#10006;';
        } else if (data.status === 'running' && data.current_stage === label) {
          cls += ' active';
          icon = '&#9203;';
        }
        return `<div class="${cls}"><span>${icon}</span><span>${label}</span></div>`;
      }).join('');
    }

    async function refreshStatus() {
      try {
        const res = await fetch('/api/status');
        const data = await res.json();
        isHosted = !!data.hosted_mode;

        document.getElementById('pinInput').classList.toggle('hidden', !data.requires_pin);
        document.getElementById('headedWrap').classList.toggle('hidden', isHosted);

        const running = data.status === 'running';
        document.getElementById('runBtn').disabled = running;
        document.getElementById('stopBtn').disabled = !running;

        const banner = document.getElementById('banner');
        banner.className = 'banner ' + (data.status === 'idle' ? '' : data.status);
        const title = document.getElementById('bannerTitle');
        const meta = document.getElementById('bannerMeta');

        if (data.status === 'idle') {
          title.textContent = 'Ready to test';
          meta.textContent = `Click "Run Demo Check" to test all ${data.total_stages} stages.`;
        } else if (data.status === 'running') {
          title.textContent = 'Check in progress...';
          meta.textContent = `Currently on: ${data.current_stage}`;
        } else if (data.status === 'passed') {
          title.textContent = 'Everything is working!';
          meta.textContent = `All ${data.total_stages} steps passed (Finished ${data.finished_at})`;
        } else {
          title.textContent = `Issue detected at ${data.failed_stage || 'startup'}`;
          meta.textContent = `Check failed at ${data.finished_at}. Open the screenshot or report below.`;
        }

        document.getElementById('durationText').textContent =
          data.duration_s > 0 ? `Elapsed: ${data.duration_s.toFixed(1)}s` : '';

        const pct = data.status === 'passed'
          ? 100
          : Math.min(95, Math.round((data.completed_stages.length / data.total_stages) * 100));
        const bar = document.getElementById('progressBar');
        bar.style.width = `${pct}%`;
        bar.className = 'progress-bar ' + (data.status === 'passed' || data.status === 'failed' ? data.status : '');

        renderChecklist(data);

        document.getElementById('reportLink').classList.toggle('hidden', !data.has_report);
        document.getElementById('shotLink').classList.toggle('hidden', !data.has_failure_screenshot);

        if (data.logs.length > 0) {
          const logsBox = document.getElementById('logsBox');
          logsBox.textContent = data.logs.join('\\n');
          if (running) logsBox.scrollTop = logsBox.scrollHeight;
        }
      } catch (err) {
        console.error(err);
      }
    }

    setInterval(refreshStatus, 1000);
    refreshStatus();
  </script>
</body>
</html>
"""


class DemoRequestHandler(BaseHTTPRequestHandler):
    """HTTP request handler serving the hosted executive UI and control APIs."""

    def __init__(self, *args, manager: DemoRunManager, **kwargs) -> None:
        self.manager = manager
        super().__init__(*args, **kwargs)

    def log_message(self, format: str, *args) -> None:
        return

    def _send_bytes(self, status: HTTPStatus, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: HTTPStatus, payload: dict) -> None:
        self._send_bytes(
            status,
            "application/json; charset=utf-8",
            json.dumps(payload).encode("utf-8"),
        )

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            return {}

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/":
            self._send_bytes(HTTPStatus.OK, "text/html; charset=utf-8", DASHBOARD_HTML.encode("utf-8"))
        elif path == "/healthz":
            self._send_json(HTTPStatus.OK, {"ok": True})
        elif path == "/api/status":
            self._send_json(HTTPStatus.OK, self.manager.snapshot())
        elif path == "/report":
            report = self.manager.report_path
            if report and report.exists():
                self._send_bytes(HTTPStatus.OK, "text/html; charset=utf-8", report.read_bytes())
            else:
                self._send_bytes(HTTPStatus.NOT_FOUND, "text/plain", b"No report available yet.")
        elif path == "/screenshot":
            if SCREENSHOT_PATH.exists():
                self._send_bytes(HTTPStatus.OK, "image/png", SCREENSHOT_PATH.read_bytes())
            else:
                self._send_bytes(HTTPStatus.NOT_FOUND, "text/plain", b"No failure screenshot found.")
        else:
            self._send_bytes(HTTPStatus.NOT_FOUND, "text/plain", b"Not found")

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        body = self._read_json_body()

        if not self.manager.verify_pin(body.get("pin")):
            self._send_json(HTTPStatus.UNAUTHORIZED, {"message": "Invalid passcode."})
            return

        if path == "/api/run":
            raw_wait = body.get("step_wait")
            started, msg = self.manager.start_run(
                headed=body.get("headed"),
                step_wait=None if raw_wait is None else float(raw_wait),
                reset_on_completion=bool(body.get("reset_on_completion", False)),
            )
            status = HTTPStatus.ACCEPTED if started else HTTPStatus.CONFLICT
            self._send_json(status, {"started": started, "message": msg})
        elif path == "/api/stop":
            stopped, msg = self.manager.stop_run()
            self._send_json(
                HTTPStatus.OK if stopped else HTTPStatus.CONFLICT,
                {"stopped": stopped, "message": msg},
            )
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})


def _find_open_port(host: str, preferred_port: int) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        if sock.connect_ex(("127.0.0.1", preferred_port)) != 0:
            return preferred_port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def main() -> None:
    hosted = is_hosted_mode()
    default_host = os.getenv("DEMO_RUNNER_HOST", "0.0.0.0" if hosted else "127.0.0.1")
    default_port = int(os.getenv("PORT", "8765"))

    parser = argparse.ArgumentParser(description="BlingHire Hosted Demo Health Check")
    parser.add_argument("--host", default=default_host)
    parser.add_argument("--port", type=int, default=default_port)
    parser.add_argument("--no-browser", action="store_true", default=hosted)
    args = parser.parse_args()

    port = args.port if os.getenv("PORT") else _find_open_port(args.host, args.port)
    manager = DemoRunManager(
        hosted=hosted,
        access_pin=os.getenv("DEMO_ACCESS_PIN", ""),
    )
    handler = partial(DemoRequestHandler, manager=manager)
    server = ThreadingHTTPServer((args.host, port), handler)

    display_host = "127.0.0.1" if args.host == "0.0.0.0" else args.host
    url = f"http://{display_host}:{port}/"
    print(f"BlingHire Demo Health Check listening on http://{args.host}:{port}/ (hosted={hosted})")
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
