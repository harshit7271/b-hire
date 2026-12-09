# BlingHire Playwright Automation Suite (Python)

Structured Page Object Model (`pytest-playwright`) suite built from the recorded BlingHire candidate onboarding flow.

## Project Structure

```text
bling-hire/
├── config/
│   └── settings.py          # Typed configuration & test data models (.env driven)
├── pages/
│   └── blinghire_page.py    # BlingHirePage POM with resilient dynamic-ID locators
├── test_data/
│   ├── generate_assets.py   # Generates minimal valid .pdf, .docx, .png, .jpeg files
│   └── sample_*.*           # Ready-to-use upload fixtures
├── tests/
│   └── test_blinghire_e2e.py # Smoke & full E2E candidate journey tests
├── conftest.py              # Fake camera/mic flags, viewport, failure screenshots & traces
├── pytest.ini               # Pytest & live CLI logging configuration
├── .env.example             # Environment variable template
└── requirements.txt         # Python dependencies
```

## Key Engineering Highlights

- **Resilient Dynamic Selectors**: BlingHire chat cards generate timestamped IDs (`#msg-<epoch>-...`). Locators match stable ID suffixes (`[id$="-application-form-countryName"]`) and scope duplicate buttons (e.g., `Submit`, `Yes`, `Next`, `Choose File`) to the latest active card (`.last`).
- **AI Interview Camera & Selfie Retry**: `conftest.py` auto-accepts permission prompts (`--use-fake-ui-for-media-stream`) and uses your real webcam by default (`USE_FAKE_CAMERA=false`) so facial validation passes; optional `USE_FAKE_CAMERA=true` + `FAKE_VIDEO_CAPTURE_PATH` supports `.y4m`/`.mjpeg` streams for headless CI. `complete_ai_interview()` automatically retries `Take Photo` / `Retake` up to `SELFIE_MAX_ATTEMPTS=5` times if validation fails.
- **Execution-Driven Step Transitions**: Every button click blocks until the triggered action finishes executing and the next step's controls render/enable (handling both appended chat cards and in-place updates via count-delta and DOM-snapshot checks, with `TRANSITION_TIMEOUT_MS=60000`).
- **Auto-Reset After Login**: With `RESET_AFTER_LOGIN=true` (default), the first action after login is `Menu -> Reset` (accepted), so rerunning after any failed test always starts cleanly from the initial prompt.
- **Assessment Shortcut**: `complete_assessment()` fills the response, triggers `CTRL+X` (`ControlOrMeta+x`), and proceeds via `Go to Interview`.
- **Configurable Human-Paced Waits**: Optional non-blocking pauses (`STEP_WAIT_SECONDS=2.0`, `STAGE_WAIT_SECONDS=3.0`) run *after* each transition succeeds.
- **Failure Diagnostics**: Automatically saves full-page screenshots and Playwright trace zips to `artifacts/` if a test fails.

## Setup & Execution

1. Copy `.env.example` to `.env` and fill in `BLINGHIRE_EMAIL` and `BLINGHIRE_PASSWORD` (already pre-configured in local `.env`).
2. Run the smoke test:
   ```powershell
   pytest -m smoke --headed
   ```
3. Run the full E2E suite (headed, with 2s step waits):
   ```powershell
   pytest -m e2e --headed
   ```
4. Override step waits from the CLI:
   ```powershell
   pytest -m e2e --headed --step-wait=3.0
   ```
5. View a failure trace if a run fails:
   ```powershell
   python -m playwright show-trace artifacts/traces/<trace_file>.zip
   ```

## Hosted 1-Button Web Link (For Non-Technical Boss)

Your boss does not need Python, Playwright, or any code installed. You give him a single web URL (`https://...` or your internal network link) with a **"▶ Run Demo Check"** button and a 14-step green/red checklist.

### 1. Prepare Unattended Selfie Camera (One-Time Setup)
Because the AI Interview checks for a human face and no one is sitting in front of a server webcam, convert any clear headshot photo into a fake-webcam `.y4m` stream:
```powershell
python test_data/make_fake_camera.py path\to\headshot.jpg
```
This creates `test_data/fake_webcam_face.y4m` (~2.2 MB), which is automatically used whenever `USE_FAKE_CAMERA=true`.

### 2. Deploy as a Hosted Web Link (Recommended)
Deploy this repository using the included [Dockerfile](file:///C:/Users/samsung/OneDrive/Desktop/Alorica-automation/bling-hire/Dockerfile) and [render.yaml](file:///C:/Users/samsung/OneDrive/Desktop/Alorica-automation/bling-hire/render.yaml) (to Render, Railway, Fly.io, AWS, or an internal Docker host), and set environment variables:
- `BLINGHIRE_EMAIL` & `BLINGHIRE_PASSWORD`
- `DEMO_ACCESS_PIN` (optional short passcode so only your team can trigger runs)
- `HOSTED_MODE=true` and `USE_FAKE_CAMERA=true` (pre-set in `Dockerfile`)

Then share the hosted URL with your boss. He simply opens the link, clicks **"▶ Run Demo Check"**, and sees `Everything is working!` or the exact failing step + screenshot.

### 3. Local Office PC / Network Share Alternative
To host directly from an office Windows PC on your company network:
```powershell
set HOSTED_MODE=false
python demo_runner.py --host 0.0.0.0 --port 8765 --no-browser
```
Or double-click [Run_Demo_Dashboard.bat](file:///C:/Users/samsung/OneDrive/Desktop/Alorica-automation/bling-hire/Run_Demo_Dashboard.bat) on a local machine.
