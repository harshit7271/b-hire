"""Typed runtime configuration and test data definitions for BlingHire E2E tests."""

from dataclasses import dataclass, field
import os
from pathlib import Path

from dotenv import load_dotenv

from test_data.generate_assets import generate_all

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TEST_DATA_DIR = PROJECT_ROOT / "test_data"
ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class AppConfig:
    """Environment-driven test execution configuration."""

    base_url: str
    email: str
    password: str
    step_wait_seconds: float = 0.5
    stage_wait_seconds: float = 1.0
    action_timeout_ms: int = 30_000
    transition_timeout_ms: int = 60_000
    use_fake_camera: bool = False
    fake_video_capture_path: Path | None = None
    selfie_max_attempts: int = 5
    enable_trace: bool = True
    reset_after_login: bool = True
    reset_on_completion: bool = False
    confirm_logout: bool = False

    @property
    def login_url(self) -> str:
        return f"{self.base_url.rstrip('/')}/login/"

    @property
    def portal_url(self) -> str:
        return f"{self.base_url.rstrip('/')}/"


@dataclass(frozen=True)
class CandidateProfile:
    """Candidate application form data."""

    country: str = "united-states"
    first_name: str = "Harshit"
    last_name: str = "Singh"
    phone: str = "4158901234"
    job_type: str = "customer-care"
    referral_source: str = "billboard"


@dataclass(frozen=True)
class PreScreeningData:
    """Ordered pre-screening answers matching the recorded candidate flow."""

    language: str = "French"
    experience_years_1: str = "-2 years"
    schedule_obligations: str = "Yes - I have obligations that"
    salary_expectation: str = "$16,000 - $20,000 Salary"
    experience_years_2: str = "-2 years"
    availability_confirm: str = "Yes"
    industry_background: str = "Food Services (Restaurants,"
    trailing_confirmations: tuple[str, ...] = ("Yes", "Yes", "Yes", "Yes")


@dataclass(frozen=True)
class OfferAddress:
    """Offer letter mailing address details."""

    address_line_1: str = "123 Main Street"
    address_line_2: str = "Suite 400"
    city: str = "Varanasi"
    region: str = "Goa"
    postal_code: str = "221008"


@dataclass(frozen=True)
class OfferReviewDetails:
    """Offer letter review compensation and terms details."""

    offer_title: str = "Testing"
    probationary_weeks: str = "1"
    hourly_rate: str = "454"
    night_differential_rate: str = "63"
    rice_allowance_amount: str = "65"
    meal_allowance_amount: str = "65"
    program_complexity_allowance: str = "6352"


@dataclass(frozen=True)
class UploadAssets:
    """File paths used across application, background check, orientation, and onboarding."""

    resume_pdf: Path = field(default_factory=lambda: TEST_DATA_DIR / "sample_resume.pdf")
    employment_cert_docx: Path = field(
        default_factory=lambda: TEST_DATA_DIR / "sample_employment_cert.docx"
    )
    diploma_pdf: Path = field(default_factory=lambda: TEST_DATA_DIR / "sample_diploma.pdf")
    void_cheque_pdf: Path = field(default_factory=lambda: TEST_DATA_DIR / "sample_void_cheque.pdf")
    id_image_png: Path = field(default_factory=lambda: TEST_DATA_DIR / "sample_id_image.png")
    photo_jpeg: Path = field(default_factory=lambda: TEST_DATA_DIR / "sample_photo.jpeg")

    @classmethod
    def ensure_ready(cls) -> "UploadAssets":
        """Ensure sample test files exist on disk and return an UploadAssets instance."""
        assets = cls()
        required = (
            assets.resume_pdf,
            assets.employment_cert_docx,
            assets.diploma_pdf,
            assets.void_cheque_pdf,
            assets.id_image_png,
            assets.photo_jpeg,
        )
        if not all(path.exists() for path in required):
            generate_all(TEST_DATA_DIR)
        return assets


def load_config(step_wait_override: float | None = None) -> AppConfig:
    """Load runtime configuration from .env and environment variables."""
    load_dotenv(PROJECT_ROOT / ".env")

    base_url = os.getenv(
        "BLINGHIRE_BASE_URL",
        "https://main.d16c69spnlg4oz.amplifyapp.com/blinghire",
    ).strip()
    email = os.getenv("BLINGHIRE_EMAIL", "").strip()
    password = os.getenv("BLINGHIRE_PASSWORD", "").strip()

    if not email or not password:
        raise ValueError(
            "BLINGHIRE_EMAIL and BLINGHIRE_PASSWORD must be set in .env or environment variables."
        )

    step_wait = (
        step_wait_override
        if step_wait_override is not None
        else float(os.getenv("STEP_WAIT_SECONDS", "0.5"))
    )
    stage_wait = float(os.getenv("STAGE_WAIT_SECONDS", "1.0"))
    action_timeout_ms = int(os.getenv("ACTION_TIMEOUT_MS", "30000"))
    transition_timeout_ms = int(os.getenv("TRANSITION_TIMEOUT_MS", "60000"))
    use_fake_camera = _parse_bool(os.getenv("USE_FAKE_CAMERA"), default=False)
    fake_video_raw = os.getenv("FAKE_VIDEO_CAPTURE_PATH", "").strip()
    if fake_video_raw:
        fake_video_capture_path = Path(fake_video_raw)
    elif use_fake_camera and (TEST_DATA_DIR / "fake_webcam_face.y4m").exists():
        fake_video_capture_path = TEST_DATA_DIR / "fake_webcam_face.y4m"
    else:
        fake_video_capture_path = None
    selfie_max_attempts = int(os.getenv("SELFIE_MAX_ATTEMPTS", "5"))
    enable_trace = _parse_bool(os.getenv("ENABLE_TRACE"), default=True)

    return AppConfig(
        base_url=base_url,
        email=email,
        password=password,
        step_wait_seconds=step_wait,
        stage_wait_seconds=stage_wait,
        action_timeout_ms=action_timeout_ms,
        transition_timeout_ms=transition_timeout_ms,
        use_fake_camera=use_fake_camera,
        fake_video_capture_path=fake_video_capture_path,
        selfie_max_attempts=selfie_max_attempts,
        enable_trace=enable_trace,
        reset_after_login=_parse_bool(os.getenv("RESET_AFTER_LOGIN"), default=True),
        reset_on_completion=_parse_bool(os.getenv("RESET_ON_COMPLETION"), default=False),
        confirm_logout=_parse_bool(os.getenv("CONFIRM_LOGOUT"), default=False),
    )
