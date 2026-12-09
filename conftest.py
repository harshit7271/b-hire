"""Pytest configuration and Playwright fixtures for BlingHire automation."""

import logging
import os
from pathlib import Path
from typing import Generator

from playwright.sync_api import BrowserContext, Page
import pytest

from config.settings import ARTIFACTS_DIR, AppConfig, UploadAssets, load_config

LOGGER = logging.getLogger(__name__)


def pytest_addoption(parser: pytest.Parser) -> None:
    """Register custom CLI flags for pace control."""
    parser.addoption(
        "--step-wait",
        action="store",
        type=float,
        default=None,
        help="Override wait time in seconds between test steps (default from STEP_WAIT_SECONDS).",
    )


@pytest.hookimpl(tryfirst=True, hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]):
    """Attach phase outcome reports onto the test item for failure diagnostics."""
    outcome = yield
    report = outcome.get_result()
    setattr(item, f"rep_{report.when}", report)


@pytest.fixture(scope="session")
def app_config(request: pytest.FixtureRequest) -> AppConfig:
    """Session-wide BlingHire configuration loaded from .env / CLI."""
    step_wait_override = request.config.getoption("--step-wait")
    return load_config(step_wait_override=step_wait_override)


@pytest.fixture(scope="session")
def upload_assets() -> UploadAssets:
    """Provide verified upload file paths for all document submission stages."""
    return UploadAssets.ensure_ready()


@pytest.fixture(scope="session")
def browser_type_launch_args(
    browser_type_launch_args: dict,
    app_config: AppConfig,
) -> dict:
    """Configure Chromium media flags for AI Interview camera/microphone access.

    Always auto-accepts permission prompts (--use-fake-ui-for-media-stream).
    Uses the real system webcam by default because AI Interview performs facial
    validation; set USE_FAKE_CAMERA=true (optionally with FAKE_VIDEO_CAPTURE_PATH
    pointing to a .y4m/.mjpeg face video) for synthetic camera streams.
    """
    existing_args = list(browser_type_launch_args.get("args", []))
    media_args = [
        "--use-fake-ui-for-media-stream",
        "--disable-dev-shm-usage",
    ]
    if os.getenv("HOSTED_MODE", "").strip().lower() in {"1", "true", "yes", "on"}:
        media_args.extend(["--no-sandbox", "--disable-gpu"])

    if app_config.use_fake_camera:
        media_args.append("--use-fake-device-for-media-stream")
        if app_config.fake_video_capture_path:
            video_path = app_config.fake_video_capture_path.resolve()
            if not video_path.exists():
                raise FileNotFoundError(
                    f"FAKE_VIDEO_CAPTURE_PATH does not exist: {video_path}"
                )
            media_args.append(f"--use-file-for-fake-video-capture={video_path}")

    for flag in media_args:
        if flag not in existing_args:
            existing_args.append(flag)

    return {
        **browser_type_launch_args,
        "args": existing_args,
    }


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args: dict) -> dict:
    """Configure consistent viewport and pre-granted media permissions."""
    return {
        **browser_context_args,
        "viewport": {"width": 1366, "height": 768},
        "permissions": ["camera", "microphone"],
    }


@pytest.fixture
def configured_page(
    page: Page,
    context: BrowserContext,
    app_config: AppConfig,
    request: pytest.FixtureRequest,
) -> Generator[Page, None, None]:
    """Yield a Playwright Page with configured timeouts, tracing, and failure screenshots."""
    page.set_default_timeout(app_config.action_timeout_ms)
    page.set_default_navigation_timeout(app_config.action_timeout_ms)

    traces_dir = ARTIFACTS_DIR / "traces"
    screenshots_dir = ARTIFACTS_DIR / "screenshots"
    traces_dir.mkdir(parents=True, exist_ok=True)
    screenshots_dir.mkdir(parents=True, exist_ok=True)

    if app_config.enable_trace:
        context.tracing.start(screenshots=True, snapshots=True, sources=True)
    yield page

    failed = hasattr(request.node, "rep_call") and request.node.rep_call.failed
    safe_name = request.node.name.replace("/", "_").replace(" ", "_")

    if failed:
        screenshot_path = screenshots_dir / f"{safe_name}_failure.png"
        try:
            page.screenshot(path=str(screenshot_path), full_page=True)
            LOGGER.error("Saved failure screenshot to %s", screenshot_path)
        except Exception as exc:  # pragma: no cover - best-effort diagnostic capture
            LOGGER.warning("Could not capture failure screenshot: %s", exc)
        if app_config.enable_trace:
            trace_path = traces_dir / f"{safe_name}_trace.zip"
            context.tracing.stop(path=str(trace_path))
            LOGGER.error("Saved failure Playwright trace to %s", trace_path)
    elif app_config.enable_trace:
        context.tracing.stop()
