"""Comprehensive end-to-end Playwright test suite for the BlingHire candidate portal."""

import logging

from playwright.sync_api import Page, expect
import pytest

from config.settings import (
    AppConfig,
    CandidateProfile,
    OfferAddress,
    OfferReviewDetails,
    PreScreeningData,
    UploadAssets,
)
from pages.blinghire_page import BlingHirePage

LOGGER = logging.getLogger(__name__)


@pytest.mark.smoke
def test_login_page_loads(configured_page: Page, app_config: AppConfig) -> None:
    """Verify the BlingHire login page renders core authentication controls."""
    configured_page.goto(app_config.login_url, wait_until="domcontentloaded")
    expect(configured_page.get_by_role("textbox", name="Email", exact=True)).to_be_visible()
    expect(configured_page.get_by_role("textbox", name="Password", exact=True)).to_be_visible()
    expect(configured_page.get_by_role("button", name="Sign in", exact=True)).to_be_visible()


@pytest.mark.e2e
def test_full_candidate_onboarding_journey(
    configured_page: Page,
    app_config: AppConfig,
    upload_assets: UploadAssets,
) -> None:
    """Execute the full BlingHire candidate journey from login through onboarding.

    Stages covered:
      1. Authentication & portal redirect
      2. Initial readiness confirmation
      3. Candidate application form & resume upload
      4. Intro video acknowledgement & pre-screening launch
      5. Pre-screening questionnaire
      6. Written assessment submission
      7. AI Interview inside iframe (camera/mic simulated)
      8. Interview scheduling
      9. Offer letter address submission
     9b. Review Offer Letter, dynamic today date, signature & Accept Offer
     10. Workday background check uploads & FAQ modal check
     11. New orientation document uploads
     12. Onboarding experience document uploads
     13. Production skill training document upload
     14. Menu Reset & Logout dialog handling
    """
    blinghire = BlingHirePage(
        page=configured_page,
        step_wait_seconds=app_config.step_wait_seconds,
        stage_wait_seconds=app_config.stage_wait_seconds,
        transition_timeout_ms=app_config.transition_timeout_ms,
    )
    profile = CandidateProfile()
    pre_screening = PreScreeningData()
    offer_address = OfferAddress()
    offer_review = OfferReviewDetails()

    LOGGER.info(
        "Starting BlingHire E2E journey (step_wait=%.1fs, stage_wait=%.1fs, transition_timeout=%dms)",
        app_config.step_wait_seconds,
        app_config.stage_wait_seconds,
        app_config.transition_timeout_ms,
    )

    # 1. Login
    blinghire.login(
        login_url=app_config.login_url,
        email=app_config.email,
        password=app_config.password,
    )

    # 1b. Reset immediately after login so reruns after any failure start clean
    if app_config.reset_after_login:
        LOGGER.info("Resetting page state immediately after login for a clean start")
        blinghire.reset_journey(accept_dialog=True)

    # 2. Welcome prompt
    blinghire.start_application()

    # 3. Application form
    blinghire.submit_application_form(
        profile=profile,
        resume_path=upload_assets.resume_pdf,
    )

    # 4. Video acknowledgement & pre-screening launch
    blinghire.complete_video_intro(first_language_option=pre_screening.language)

    # 5. Pre-screening questions
    blinghire.complete_pre_screening(pre_screening)

    # 6. Assessment
    blinghire.complete_assessment()

    # 7. AI Interview (iframe with selfie retry handling)
    blinghire.complete_ai_interview(
        selfie_max_attempts=app_config.selfie_max_attempts,
    )

    # 8. Schedule interview
    blinghire.schedule_interview()

    # 9. Offer letter details
    blinghire.submit_offer_letter_details(offer_address)

    # 9b. Review and accept offer letter (dynamic today date + signature)
    blinghire.review_and_accept_offer_letter(offer_review)

    # 10. Workday / Background check & FAQ modal verification
    blinghire.complete_workday_background_check(
        assets=upload_assets,
        verify_faq_modal=True,
    )

    # 11. New orientation uploads
    blinghire.submit_new_orientation_documents(upload_assets)

    # 12. Onboarding experience uploads
    blinghire.submit_onboarding_experience_documents(upload_assets)

    # 13. Production skill training upload
    blinghire.submit_production_skill_training(upload_assets)

    # 14. Menu actions (Reset / Logout)
    blinghire.reset_journey(accept_dialog=app_config.reset_on_completion)
    blinghire.logout(accept_dialog=app_config.confirm_logout)

    LOGGER.info("BlingHire E2E candidate journey completed successfully.")
