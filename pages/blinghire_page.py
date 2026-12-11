"""Page Object Model for the BlingHire candidate onboarding journey."""

from collections.abc import Callable
import logging
from pathlib import Path
import re
import time

from playwright.sync_api import Dialog, FrameLocator, Locator, Page, expect

from config.settings import (
    CandidateProfile,
    OfferAddress,
    OfferReviewDetails,
    PreScreeningData,
    UploadAssets,
)

LOGGER = logging.getLogger(__name__)


class BlingHirePage:
    """Encapsulates all interactions and transition waits across BlingHire.

    Every button click waits for the triggered operation to finish executing and
    the expected next step element/state to appear before moving forward.
    """

    AI_INTERVIEW_IFRAME = 'iframe[title="AI Interview"]'
    MSG_CARD_SELECTOR = '[id^="msg-"]'
    DOWNSTREAM_FORM_SELECTOR = (
        '[id*="-application-form-"], '
        '[id*="-offer-letter-"], '
        '[id*="-background-check-"], '
        '[id*="-new-orientation-"], '
        '[id*="-on-boarding-experience-"], '
        '[id*="-production-skill-training-"]'
    )

    def __init__(
        self,
        page: Page,
        step_wait_seconds: float = 0.5,
        stage_wait_seconds: float = 1.0,
        transition_timeout_ms: int = 60_000,
    ) -> None:
        self.page = page
        self.step_wait_seconds = step_wait_seconds
        self.stage_wait_seconds = stage_wait_seconds
        self.transition_timeout_ms = transition_timeout_ms

    # ------------------------------------------------------------------
    # Synchronization, pacing & transition primitives
    # ------------------------------------------------------------------

    def pause(self, reason: str, seconds: float | None = None) -> None:
        """Apply an optional human-paced pause after a transition has completed."""
        duration = self.step_wait_seconds if seconds is None else seconds
        if duration <= 0:
            return
        LOGGER.info("Pausing %.1fs (%s)", duration, reason)
        self.page.wait_for_timeout(int(duration * 1000))

    def stage_pause(self, reason: str) -> None:
        """Apply a slightly longer pause after major workflow transitions."""
        self.pause(reason, seconds=self.stage_wait_seconds)

    def _active_view_snapshot(self) -> str:
        """Capture lightweight DOM state to detect in-place or appended transitions."""
        cards = self.page.locator(self.MSG_CARD_SELECTOR)
        try:
            card_count = cards.count()
            if card_count > 0:
                return f"cards={card_count}|{cards.last.inner_text(timeout=1000)}"
            return self.page.locator("body").inner_text(timeout=1000)
        except Exception:
            return ""

    def _wait_until(
        self,
        description: str,
        predicate: Callable[[], bool],
        *,
        timeout_ms: int | None = None,
        poll_ms: int = 100,
    ) -> None:
        """Poll a condition cleanly via Playwright's event loop until satisfied or timed out."""
        limit_ms = self.transition_timeout_ms if timeout_ms is None else timeout_ms
        deadline = time.monotonic() + (limit_ms / 1000.0)
        while time.monotonic() < deadline:
            if predicate():
                return
            self.page.wait_for_timeout(poll_ms)
        raise TimeoutError(f"Timed out after {limit_ms}ms waiting for: {description}")

    def _resolve_button(
        self,
        name: str | re.Pattern[str],
        *,
        exact: bool = False,
        use_last: bool = True,
        root: Page | FrameLocator | None = None,
    ) -> Locator:
        scope = self.page if root is None else root
        locator = scope.get_by_role("button", name=name, exact=exact)
        return locator.last if use_last else locator

    def _wait_locator_ready(
        self,
        locator: Locator,
        *,
        attached_only: bool = False,
        timeout_ms: int | None = None,
    ) -> None:
        limit_ms = self.transition_timeout_ms if timeout_ms is None else timeout_ms
        if attached_only:
            expect(locator).to_be_attached(timeout=limit_ms)
            return
        expect(locator).to_be_visible(timeout=limit_ms)
        expect(locator).to_be_enabled(timeout=limit_ms)

    def _click_and_wait_for_locator(
        self,
        button_name: str | re.Pattern[str],
        next_locator: Locator,
        *,
        exact: bool = False,
        use_last: bool = True,
        attached_only: bool = False,
        detect_repeated_step: bool = False,
        is_stage_transition: bool = False,
        pause_after: bool = True,
        root: Page | FrameLocator | None = None,
        next_scope_locator: Locator | None = None,
    ) -> None:
        """Click a button and block until its execution renders the next expected step."""
        button = self._resolve_button(button_name, exact=exact, use_last=use_last, root=root)
        self._wait_locator_ready(button)
        button.scroll_into_view_if_needed()

        if detect_repeated_step:
            target_collection = next_scope_locator if next_scope_locator is not None else next_locator
            prev_target_count = target_collection.count()
            prev_msg_count = self.page.locator(self.MSG_CARD_SELECTOR).count()
            prev_snapshot = self._active_view_snapshot()

            LOGGER.info("Clicking '%s' and waiting for step transition", button_name)
            button.click()

            def transitioned() -> bool:
                if target_collection.count() > prev_target_count:
                    return True
                if self.page.locator(self.MSG_CARD_SELECTOR).count() > prev_msg_count:
                    return True
                try:
                    if not button.is_visible() or not button.is_enabled():
                        return True
                except Exception:
                    return True
                return self._active_view_snapshot() != prev_snapshot

            self._wait_until(
                f"transition after clicking '{button_name}'",
                transitioned,
            )
        else:
            LOGGER.info("Clicking '%s' and waiting for next step", button_name)
            button.click()

        self._wait_locator_ready(next_locator, attached_only=attached_only)
        if pause_after:
            if is_stage_transition:
                self.stage_pause(f"after '{button_name}' transitioned")
            else:
                self.pause(f"after '{button_name}' transitioned")

    def _click_and_wait_for_condition(
        self,
        button_name: str | re.Pattern[str],
        condition_desc: str,
        wait_fn: Callable[[], None],
        *,
        exact: bool = False,
        use_last: bool = True,
        is_stage_transition: bool = True,
    ) -> None:
        """Click a button and wait for a custom post-execution check (e.g. URL/modal state)."""
        button = self._resolve_button(button_name, exact=exact, use_last=use_last)
        self._wait_locator_ready(button)
        button.scroll_into_view_if_needed()

        LOGGER.info("Clicking '%s' and waiting for: %s", button_name, condition_desc)
        button.click()
        wait_fn()

        if is_stage_transition:
            self.stage_pause(condition_desc)
        else:
            self.pause(condition_desc)

    def _fill_textbox(
        self,
        name: str | re.Pattern[str],
        value: str,
        *,
        exact: bool = False,
        use_last: bool = True,
    ) -> None:
        locator = self.page.get_by_role("textbox", name=name, exact=exact)
        target = locator.last if use_last else locator
        self._wait_locator_ready(target)
        target.scroll_into_view_if_needed()
        target.fill(value)
        expect(target).to_have_value(value)

    def _select_by_id_suffix(self, id_suffix: str, option_value: str) -> None:
        select_el = self.page.locator(f'[id$="{id_suffix}"]').last
        self._wait_locator_ready(select_el)
        select_el.scroll_into_view_if_needed()
        select_el.select_option(option_value)
        expect(select_el).to_have_value(option_value)

    def _wait_for_chatbot_settle(
        self,
        *,
        quiet_ms: int = 1600,
        max_wait_ms: int = 5000,
    ) -> None:
        """Wait until any double-emitted/typing chatbot cards finish rendering."""
        cards = self.page.locator(self.MSG_CARD_SELECTOR)
        last_signature: tuple[int, str] | None = None
        stable_since = time.monotonic()
        deadline = time.monotonic() + (max_wait_ms / 1000.0)

        while time.monotonic() < deadline:
            try:
                count = cards.count()
                last_id = cards.last.get_attribute("id") or "" if count > 0 else ""
                sig = (count, last_id)
            except Exception:
                sig = (-1, "")

            if sig != last_signature:
                last_signature = sig
                stable_since = time.monotonic()
            elif (time.monotonic() - stable_since) * 1000.0 >= quiet_ms:
                return

            self.page.wait_for_timeout(150)

    def _upload_by_id_suffix(self, id_suffix: str, file_path: Path) -> None:
        assert file_path.exists(), f"Missing upload test asset: {file_path}"
        file_input = self.page.locator(f'[id$="{id_suffix}"]').last
        expect(file_input).to_be_attached(timeout=self.transition_timeout_ms)
        prev_name_count = self.page.get_by_text(file_path.name).count()
        file_input.set_input_files(str(file_path))
        expect(self.page.get_by_text(file_path.name).nth(prev_name_count)).to_be_visible(
            timeout=10_000
        )

    def _upload_choose_file_last(self, file_path: Path) -> None:
        assert file_path.exists(), f"Missing upload test asset: {file_path}"
        choose_btn = self.page.get_by_role("button", name="Choose File").last
        self._wait_locator_ready(choose_btn)
        choose_btn.scroll_into_view_if_needed()
        prev_name_count = self.page.get_by_text(file_path.name).count()
        choose_btn.set_input_files(str(file_path))
        expect(self.page.get_by_text(file_path.name).nth(prev_name_count)).to_be_visible(
            timeout=10_000
        )

    def _upload_three_document_stage(
        self,
        stage_name: str,
        first_suffix: str,
        first_file: Path,
        second_suffix: str,
        second_file: Path,
        third_file: Path,
        next_stage_locator: Locator,
        *,
        next_stage_attached_only: bool = True,
    ) -> None:
        """Upload 3 files for a stage, click Submit, and wait for the next stage."""
        LOGGER.info("Uploading documents for stage: %s", stage_name)
        self._wait_for_chatbot_settle()
        self._upload_by_id_suffix(first_suffix, first_file)
        self._upload_by_id_suffix(second_suffix, second_file)
        self._upload_choose_file_last(third_file)
        self._click_and_wait_for_locator(
            "Submit",
            next_stage_locator,
            exact=True,
            use_last=True,
            attached_only=next_stage_attached_only,
            is_stage_transition=True,
        )

    def _answer_pre_screening_step(
        self,
        option_name: str,
        next_step_locator: Locator,
        *,
        option_exact: bool = False,
        click_next: bool = True,
        next_step_collection: Locator | None = None,
    ) -> None:
        """Select a pre-screening answer, advance via Next if required, and wait for next question."""
        if click_next:
            next_btn = self.page.get_by_role("button", name="Next", exact=True).last
            self._click_and_wait_for_locator(
                option_name,
                next_btn,
                exact=option_exact,
                use_last=True,
                detect_repeated_step=False,
                is_stage_transition=False,
                pause_after=False,
            )
            self._click_and_wait_for_locator(
                "Next",
                next_step_locator,
                exact=True,
                use_last=True,
                detect_repeated_step=True,
                is_stage_transition=False,
                next_scope_locator=next_step_collection,
            )
        else:
            self._click_and_wait_for_locator(
                option_name,
                next_step_locator,
                exact=option_exact,
                use_last=True,
                detect_repeated_step=False,
                is_stage_transition=True,
            )

    # ------------------------------------------------------------------
    # Journey stages
    # ------------------------------------------------------------------

    def login(self, login_url: str, email: str, password: str) -> None:
        """Navigate to BlingHire login, sign in, and wait until the portal menu loads."""
        LOGGER.info("Step 1: Signing in at %s", login_url)
        self.page.goto(login_url, wait_until="domcontentloaded")
        self._wait_locator_ready(self.page.get_by_role("textbox", name="Email", exact=True))

        self._fill_textbox("Email", email, exact=True, use_last=False)
        self._fill_textbox("Password", password, exact=True, use_last=False)

        def verify_login_redirect() -> None:
            expect(self.page).to_have_url(
                re.compile(r".*/blinghire/?$"),
                timeout=self.transition_timeout_ms,
            )
            # Wait for Menu (present both on fresh accounts and resumed failed sessions)
            self._wait_locator_ready(
                self.page.get_by_role("button", name="Menu", exact=True).last
            )

        self._click_and_wait_for_condition(
            "Sign in",
            "redirect to BlingHire portal and Menu ready",
            verify_login_redirect,
            exact=True,
            use_last=False,
            is_stage_transition=True,
        )

    def start_application(self) -> None:
        """Click 'Yes' and wait until the application form country dropdown renders."""
        LOGGER.info("Step 2: Starting candidate application")
        country_select = self.page.locator('[id$="-application-form-countryName"]').last
        self._click_and_wait_for_locator(
            "Yes",
            country_select,
            exact=True,
            use_last=True,
            is_stage_transition=True,
        )

    def submit_application_form(
        self,
        profile: CandidateProfile,
        resume_path: Path,
    ) -> None:
        """Fill and submit the application form, waiting for the video stage to load."""
        LOGGER.info("Step 3: Completing candidate application form")
        self._select_by_id_suffix("-application-form-countryName", profile.country)
        self._fill_textbox("Enter your first name", profile.first_name)
        self._fill_textbox("Enter your last name", profile.last_name)
        self._fill_textbox("Enter Phone Number", profile.phone)
        self._select_by_id_suffix("-application-form-jobTypes", profile.job_type)
        self._select_by_id_suffix("-application-form-referralSource", profile.referral_source)
        self._upload_choose_file_last(resume_path)

        consent_checkbox = self.page.get_by_role(
            "checkbox", name=re.compile(r"By clicking Submit, you are", re.I)
        ).last
        self._wait_locator_ready(consent_checkbox)
        consent_checkbox.check()
        expect(consent_checkbox).to_be_checked()
        self.pause("after checking application consent")

        video_btn = self.page.get_by_role("button", name="I have viewed the video").last
        self._click_and_wait_for_locator(
            "Submit",
            video_btn,
            exact=True,
            use_last=True,
            is_stage_transition=True,
        )

    def complete_video_intro(self, first_language_option: str = "French") -> None:
        """Click through video acknowledgement and Pre-Screening intro cards sequentially."""
        LOGGER.info("Step 4: Completing video intro and launching Pre-Screening")
        self._click_and_wait_for_locator(
            "I have viewed the video",
            self.page.get_by_role("button", name="Go to Pre-Screening").last,
        )
        self._click_and_wait_for_locator(
            "Go to Pre-Screening",
            self.page.get_by_role("button", name="Start Pre-Screening").last,
        )
        self._click_and_wait_for_locator(
            "Start Pre-Screening",
            self.page.get_by_role("button", name="I'm Ready – Begin →").last,
        )
        self._click_and_wait_for_locator(
            "I'm Ready – Begin →",
            self.page.get_by_role("button", name=first_language_option).last,
            is_stage_transition=True,
        )

    def complete_pre_screening(self, answers: PreScreeningData) -> None:
        """Answer every pre-screening question, waiting for each transition before proceeding."""
        LOGGER.info("Step 5: Completing Pre-Screening questionnaire")
        next_btn_collection = self.page.get_by_role("button", name="Next", exact=True)

        # Q1: Language -> Next (wait for either an intermediate Next or Q2 option)
        self._click_and_wait_for_locator(
            answers.language,
            next_btn_collection.last,
            use_last=True,
            pause_after=False,
        )

        exp1_collection = self.page.get_by_role("button", name=answers.experience_years_1)
        prev_msg_count = self.page.locator(self.MSG_CARD_SELECTOR).count()
        prev_snapshot = self._active_view_snapshot()
        next_btn = next_btn_collection.last
        self._wait_locator_ready(next_btn)
        next_btn.click()

        self._wait_until(
            "pre-screening transition after language step",
            lambda: (
                exp1_collection.count() > 0
                or self.page.locator(self.MSG_CARD_SELECTOR).count() > prev_msg_count
                or self._active_view_snapshot() != prev_snapshot
            ),
        )
        self.pause("after advancing from language question")

        # Handle optional intermediate Next screen before experience_years_1
        if not exp1_collection.last.is_visible() and next_btn_collection.last.is_visible():
            self._click_and_wait_for_locator(
                "Next",
                exp1_collection.last,
                exact=True,
                use_last=True,
                detect_repeated_step=True,
                next_scope_locator=exp1_collection,
            )

        # Q2 -> Q3
        obligations_collection = self.page.get_by_role("button", name=answers.schedule_obligations)
        self._answer_pre_screening_step(
            answers.experience_years_1,
            obligations_collection.last,
            next_step_collection=obligations_collection,
        )

        # Q3 -> Q4
        salary_collection = self.page.get_by_role("button", name=answers.salary_expectation)
        self._answer_pre_screening_step(
            answers.schedule_obligations,
            salary_collection.last,
            next_step_collection=salary_collection,
        )

        # Q4 -> Q5
        exp2_collection = self.page.get_by_role("button", name=answers.experience_years_2)
        self._answer_pre_screening_step(
            answers.salary_expectation,
            exp2_collection.last,
            next_step_collection=exp2_collection,
        )

        # Q5 -> Q6
        yes_collection = self.page.get_by_role("button", name="Yes", exact=True)
        self._answer_pre_screening_step(
            answers.experience_years_2,
            yes_collection.last,
            next_step_collection=yes_collection,
        )

        # Q6 -> Q7
        industry_collection = self.page.get_by_role("button", name=answers.industry_background)
        self._answer_pre_screening_step(
            answers.availability_confirm,
            industry_collection.last,
            option_exact=True,
            next_step_collection=industry_collection,
        )

        # Q7 -> Q8 (first trailing confirmation)
        self._answer_pre_screening_step(
            answers.industry_background,
            yes_collection.last,
            next_step_collection=yes_collection,
        )

        # Q8..Q11 -> final step opens Assessment Link
        last_index = len(answers.trailing_confirmations) - 1
        assessment_btn = self.page.get_by_role("button", name="Assessment Link").last
        for idx, choice in enumerate(answers.trailing_confirmations):
            is_final = idx == last_index
            if is_final:
                self._answer_pre_screening_step(
                    choice,
                    assessment_btn,
                    option_exact=True,
                    click_next=False,
                )
            else:
                self._answer_pre_screening_step(
                    choice,
                    yes_collection.last,
                    option_exact=True,
                    click_next=True,
                    next_step_collection=yes_collection,
                )

    def complete_assessment(
        self,
        response_text: str = (
            "In the midst of a bustling day, attentive listening and clear communication "
            "ensure every customer receives prompt and empathetic support."
        ),
    ) -> None:
        """Open assessment, enter response, trigger CTRL+X, and proceed to interview."""
        LOGGER.info("Step 6: Completing Assessment")
        textbox_collection = self.page.get_by_role("textbox")
        self._click_and_wait_for_locator(
            "Assessment Link",
            textbox_collection.last,
            detect_repeated_step=True,
            next_scope_locator=textbox_collection,
        )

        textbox = textbox_collection.last
        self._wait_locator_ready(textbox)
        textbox.click()
        textbox.fill(response_text)
        expect(textbox).to_have_value(response_text)
        self.pause("after entering assessment response")

        LOGGER.info("Triggering CTRL+X (ControlOrMeta+x) in assessment textbox")
        textbox.click()
        textbox.press("ControlOrMeta+x")
        self.pause("after pressing CTRL+X in assessment")

        self._click_and_wait_for_locator(
            "Go to Interview",
            self.page.get_by_role("button", name="Start Interview").last,
            is_stage_transition=True,
        )

    def _capture_verified_selfie(
        self,
        ai_frame: FrameLocator,
        *,
        max_attempts: int = 5,
    ) -> None:
        """Capture selfie and automatically retry if facial validation fails."""
        take_photo_btn = ai_frame.get_by_role("button", name="Take Photo")
        retake_btn = ai_frame.get_by_role("button", name="Retake")
        continue_btn = ai_frame.get_by_role("button", name="Continue to Interview")
        validation_err = ai_frame.get_by_text(
            re.compile(r"Validation Failed|Facial validation failed", re.I)
        ).first

        for attempt in range(1, max_attempts + 1):
            self._wait_locator_ready(take_photo_btn)
            # Clear any lingering validation banner/toast from a prior failed attempt
            try:
                if validation_err.is_visible():
                    expect(validation_err).to_be_hidden(timeout=10_000)
            except Exception:
                pass

            # Allow webcam stream to stabilize on an actual frame before capture
            warmup_s = max(2.0, self.step_wait_seconds) if self.step_wait_seconds > 0 else 0.6
            self.pause(f"warming camera before selfie attempt {attempt}/{max_attempts}", seconds=warmup_s)
            LOGGER.info("Capturing AI Interview selfie (attempt %d/%d)", attempt, max_attempts)
            take_photo_btn.click()

            state = {"saw_processing": False, "outcome": "pending"}

            def check_selfie_result() -> bool:
                try:
                    if continue_btn.is_visible() and continue_btn.is_enabled():
                        state["outcome"] = "passed"
                        return True
                    if retake_btn.is_visible() or not take_photo_btn.is_visible():
                        state["saw_processing"] = True
                    if validation_err.is_visible():
                        state["outcome"] = "failed"
                        return True
                    if (
                        state["saw_processing"]
                        and take_photo_btn.is_visible()
                        and take_photo_btn.is_enabled()
                    ):
                        state["outcome"] = "reset_to_capture"
                        return True
                except Exception:
                    return False
                return False

            self._wait_until(
                f"selfie validation result (attempt {attempt}/{max_attempts})",
                check_selfie_result,
            )

            if state["outcome"] == "passed":
                LOGGER.info("Selfie validation passed on attempt %d", attempt)
                ai_pause = max(2.0, self.step_wait_seconds) if self.step_wait_seconds > 0 else 0.0
                self.pause("after selfie validation passed", seconds=ai_pause)
                return

            err_msg = ""
            try:
                if validation_err.is_visible():
                    err_msg = validation_err.inner_text(timeout=1000).strip()
            except Exception:
                pass
            LOGGER.warning(
                "Selfie attempt %d/%d did not pass (%s). Preparing retry...",
                attempt,
                max_attempts,
                err_msg or state["outcome"],
            )

            if attempt == max_attempts:
                break

            # App usually auto-resets from Retake -> Take Photo; click Retake if still shown
            try:
                if not take_photo_btn.is_visible():
                    self.page.wait_for_timeout(1500)
                if not take_photo_btn.is_visible() and retake_btn.is_visible() and retake_btn.is_enabled():
                    LOGGER.info("Clicking 'Retake' button to re-enable camera capture")
                    retake_btn.click()
            except Exception:
                pass

            self._wait_locator_ready(take_photo_btn)

        raise AssertionError(
            f"AI Interview selfie facial validation failed after {max_attempts} attempts."
        )

    def complete_ai_interview(self, *, selfie_max_attempts: int = 5) -> None:
        """Run AI Interview iframe steps sequentially and wait for interview scheduling."""
        LOGGER.info("Step 7: Completing AI Interview inside iframe")
        ai_frame = self.page.frame_locator(self.AI_INTERVIEW_IFRAME)
        ai_step_wait = max(2.0, self.step_wait_seconds) if self.step_wait_seconds > 0 else 0.0
        ai_stage_wait = max(3.0, self.stage_wait_seconds) if self.stage_wait_seconds > 0 else 0.0

        self._click_and_wait_for_locator(
            "Start Interview",
            ai_frame.get_by_role("button", name="Take Photo"),
            is_stage_transition=True,
            pause_after=False,
        )
        self.pause("after opening AI Interview frame", seconds=ai_stage_wait)

        self._capture_verified_selfie(ai_frame, max_attempts=selfie_max_attempts)

        self._click_and_wait_for_locator(
            "Continue to Interview",
            ai_frame.get_by_role("button", name="Start Interview →"),
            use_last=False,
            root=ai_frame,
            pause_after=False,
        )
        self.pause("before starting AI Interview session", seconds=ai_step_wait)

        # Start Interview inside iframe -> wait until button disappears (session started) before finishing
        start_inner_btn = ai_frame.get_by_role("button", name="Start Interview →")
        done_btn = self.page.get_by_role("button", name="I am done with the interview").last
        self._wait_locator_ready(start_inner_btn)
        start_inner_btn.scroll_into_view_if_needed()
        LOGGER.info("Clicking 'Start Interview →' inside AI Interview iframe")
        start_inner_btn.click()
        expect(start_inner_btn).to_be_hidden(timeout=self.transition_timeout_ms)
        self._wait_locator_ready(done_btn)
        self.pause("after AI Interview session started", seconds=ai_stage_wait)

        self._click_and_wait_for_locator(
            "I am done with the interview",
            self.page.get_by_role("button", name="Schedule interview").last,
            is_stage_transition=True,
            pause_after=False,
        )
        self.pause("after finishing AI Interview", seconds=ai_stage_wait)

    def schedule_interview(self) -> None:
        """Schedule the follow-up interview and wait until Offer Letter details load."""
        LOGGER.info("Step 8: Scheduling interview")
        self._click_and_wait_for_locator(
            "Schedule interview",
            self.page.get_by_role("button", name="I am done").last,
        )
        self._click_and_wait_for_locator(
            "I am done",
            self.page.get_by_role("textbox", name="Enter address 1").last,
            is_stage_transition=True,
        )

    def submit_offer_letter_details(self, address: OfferAddress) -> None:
        """Submit Offer Letter address and wait until Review Offer Letter appears."""
        LOGGER.info("Step 9: Submitting Offer Letter details")
        self._fill_textbox("Enter address 1", address.address_line_1)
        self._fill_textbox("Enter address 2", address.address_line_2)
        self._fill_textbox("Enter city", address.city)
        self._select_by_id_suffix("-offer-letter-details-region-us", address.region)
        self._fill_textbox("Enter postal code", address.postal_code)

        self._click_and_wait_for_locator(
            "Submit",
            self.page.get_by_role("button", name="Review Offer Letter").last,
            exact=True,
            is_stage_transition=True,
        )

    def _select_today_in_calendar(self) -> None:
        """Open the date picker and dynamically select today's date in the browser timezone."""
        today_info = self.page.evaluate(
            """() => {
                const d = new Date();
                const weekday = d.toLocaleDateString('en-US', { weekday: 'long' });
                const month = d.toLocaleDateString('en-US', { month: 'long' });
                const day = d.getDate();
                const mod100 = day % 100;
                const suffix = (mod100 >= 11 && mod100 <= 13)
                    ? 'th'
                    : ({ 1: 'st', 2: 'nd', 3: 'rd' }[day % 10] || 'th');
                return { weekday, month, day, suffix, year: d.getFullYear() };
            }"""
        )
        day_pattern = re.compile(
            rf"{today_info['weekday']},\s+{today_info['month']}\s+{today_info['day']}{today_info['suffix']}",
            re.I,
        )

        pick_date_btn = self.page.get_by_role("button", name="Pick date").last
        self._wait_locator_ready(pick_date_btn)
        pick_date_btn.scroll_into_view_if_needed()
        pick_date_btn.click()

        day_btn = self.page.get_by_role("button", name=day_pattern).last
        fallback_today = self.page.locator(
            '[aria-current="date"], [data-today="true"] button, button[data-today="true"]'
        ).last

        self._wait_until(
            f"calendar day button for {today_info['weekday']}, {today_info['month']} {today_info['day']}{today_info['suffix']}",
            lambda: (
                (day_btn.count() > 0 and day_btn.is_visible() and day_btn.is_enabled())
                or (fallback_today.count() > 0 and fallback_today.is_visible() and fallback_today.is_enabled())
            ),
        )

        target_day = day_btn if (day_btn.count() > 0 and day_btn.is_visible()) else fallback_today
        LOGGER.info(
            "Selecting today's date in calendar: %s, %s %s%s, %s",
            today_info["weekday"],
            today_info["month"],
            today_info["day"],
            today_info["suffix"],
            today_info["year"],
        )
        target_day.click()
        self.pause("after selecting today's date")

    def _sign_signature_pad(self) -> None:
        """Draw a signature stroke inside the Signature pad canvas."""
        pad = self.page.get_by_label("Signature pad").last
        self._wait_locator_ready(pad)
        pad.scroll_into_view_if_needed()
        box = pad.bounding_box()
        assert box is not None, "Signature pad bounding box was not available."

        x0 = box["x"] + box["width"] * 0.15
        y0 = box["y"] + box["height"] * 0.65
        x1 = box["x"] + box["width"] * 0.40
        y1 = box["y"] + box["height"] * 0.35
        x2 = box["x"] + box["width"] * 0.65
        y2 = box["y"] + box["height"] * 0.65
        x3 = box["x"] + box["width"] * 0.85
        y3 = box["y"] + box["height"] * 0.40

        LOGGER.info("Signing offer letter Signature pad")
        self.page.mouse.move(x0, y0)
        self.page.mouse.down()
        self.page.mouse.move(x1, y1, steps=6)
        self.page.mouse.move(x2, y2, steps=6)
        self.page.mouse.move(x3, y3, steps=6)
        self.page.mouse.up()
        self.pause("after signing offer letter")

    def review_and_accept_offer_letter(self, details: OfferReviewDetails) -> None:
        """Open Review Offer Letter, populate offer details + today's date, sign, and accept."""
        LOGGER.info("Step 9b: Reviewing and accepting Offer Letter")
        self._click_and_wait_for_locator(
            "Review Offer Letter",
            self.page.get_by_role("textbox", name="Offer Title").last,
            is_stage_transition=True,
        )

        self._fill_textbox("Offer Title", details.offer_title)
        self._select_today_in_calendar()
        self._fill_textbox("Probationary Weeks", details.probationary_weeks)
        self._fill_textbox("Hourly Rate", details.hourly_rate)
        self._fill_textbox("Night Differential Rate", details.night_differential_rate)
        self._fill_textbox("Rice Allowance Amount", details.rice_allowance_amount)
        self._fill_textbox("Meal Allowance Amount", details.meal_allowance_amount)
        self._fill_textbox(
            "Program Complexity Allowance",
            details.program_complexity_allowance,
        )
        self._sign_signature_pad()

        self._click_and_wait_for_locator(
            "Accept Offer",
            self.page.get_by_role("button", name="Workday").last,
            is_stage_transition=True,
        )

    def complete_workday_background_check(
        self,
        assets: UploadAssets,
        *,
        verify_faq_modal: bool = True,
    ) -> None:
        """Launch Workday, upload background documents, check FAQ modal, and wait for Orientation."""
        LOGGER.info("Step 10: Completing Workday / Background Check")
        first_bg_input = self.page.locator(
            '[id$="-background-check-upload-previous-employment-certificate-file"]'
        ).last
        self._click_and_wait_for_locator(
            "Workday",
            first_bg_input,
            attached_only=True,
            pause_after=False,
        )
        # Wait for any duplicate chatbot card / typing animation to finish before uploading
        self._wait_for_chatbot_settle()

        def upload_bg_fields() -> None:
            self._upload_by_id_suffix(
                "-background-check-upload-previous-employment-certificate-file",
                assets.employment_cert_docx,
            )
            self._upload_by_id_suffix(
                "-background-check-upload-education-diploma-file",
                assets.diploma_pdf,
            )
            proof_input = self.page.locator(
                '[id$="-background-check-upload-proof-of-address-file"]'
            ).last
            if proof_input.count() > 0:
                self._upload_by_id_suffix(
                    "-background-check-upload-proof-of-address-file",
                    assets.id_image_png,
                )
            else:
                self._upload_choose_file_last(assets.id_image_png)

        upload_bg_fields()

        if verify_faq_modal:
            close_modal_btn = self.page.get_by_role("button", name="Close modal").last
            self._click_and_wait_for_locator("FAQ", close_modal_btn)
            self._click_and_wait_for_condition(
                "Close modal",
                "FAQ modal closed",
                lambda: expect(close_modal_btn).to_be_hidden(timeout=self.transition_timeout_ms),
                is_stage_transition=False,
            )
            # If the UI re-rendered a fresh BG upload card after FAQ, fill it before Submit
            if first_bg_input.count() > 0:
                LOGGER.info("Detected un-uploaded BG check inputs after FAQ; re-uploading")
                upload_bg_fields()

        next_stage_input = self.page.locator('[id$="-new-orientation-upload-resume-file"]').last
        self._click_and_wait_for_locator(
            "Submit",
            next_stage_input,
            exact=True,
            attached_only=True,
            is_stage_transition=True,
        )

    def submit_new_orientation_documents(self, assets: UploadAssets) -> None:
        """Upload New Orientation documents and wait for Onboarding Experience stage."""
        next_stage_input = self.page.locator(
            '[id$="-on-boarding-experience-upload-Resume-file"]'
        ).last
        self._upload_three_document_stage(
            stage_name="New Orientation",
            first_suffix="-new-orientation-upload-resume-file",
            first_file=assets.resume_pdf,
            second_suffix="-new-orientation-upload-Void cheque-file",
            second_file=assets.void_cheque_pdf,
            third_file=assets.photo_jpeg,
            next_stage_locator=next_stage_input,
        )

    def submit_onboarding_experience_documents(self, assets: UploadAssets) -> None:
        """Upload Onboarding Experience documents and wait for Production Skill Training stage."""
        next_stage_input = self.page.locator(
            '[id$="-production-skill-training-upload-Resume-file"]'
        ).last
        self._upload_three_document_stage(
            stage_name="Onboarding Experience",
            first_suffix="-on-boarding-experience-upload-Resume-file",
            first_file=assets.resume_pdf,
            second_suffix="-on-boarding-experience-upload-Void cheque-file",
            second_file=assets.employment_cert_docx,
            third_file=assets.photo_jpeg,
            next_stage_locator=next_stage_input,
        )

    def submit_production_skill_training(self, assets: UploadAssets) -> None:
        """Upload Production Skill Training document and verify menu readiness."""
        LOGGER.info("Step 13: Uploading Production Skill Training document")
        self._wait_for_chatbot_settle()
        self._upload_by_id_suffix(
            "-production-skill-training-upload-Resume-file",
            assets.photo_jpeg,
        )
        self._wait_locator_ready(self.page.get_by_role("button", name="Menu", exact=True).last)
        self.stage_pause("after Production Skill Training upload")

    def _trigger_menu_action(self, action_name: str, *, accept_dialog: bool) -> None:
        """Open Menu, wait for action button, handle dialog, and wait for completion."""
        action_btn = self.page.get_by_role("button", name=action_name, exact=True).last
        self._click_and_wait_for_locator("Menu", action_btn, exact=True)

        prev_snapshot = self._active_view_snapshot()
        yes_btn = self.page.get_by_role("button", name="Yes", exact=True).last
        downstream_forms = self.page.locator(self.DOWNSTREAM_FORM_SELECTOR)
        had_downstream = downstream_forms.count() > 0
        was_already_initial = (not had_downstream) and yes_btn.is_visible()
        dialog_handled = {"done": False}

        def handle_dialog(dialog: Dialog) -> None:
            LOGGER.info(
                "Handling '%s' confirmation dialog (%s): %s",
                action_name,
                "accept" if accept_dialog else "dismiss",
                dialog.message,
            )
            if accept_dialog:
                dialog.accept()
            else:
                dialog.dismiss()
            dialog_handled["done"] = True

        self.page.once("dialog", handle_dialog)
        action_btn.click()
        self._wait_until(
            f"'{action_name}' dialog handled",
            lambda: dialog_handled["done"],
            timeout_ms=15_000,
            poll_ms=100,
        )

        if accept_dialog and action_name == "Logout":
            expect(self.page).to_have_url(
                re.compile(r".*/blinghire/login/?$"),
                timeout=self.transition_timeout_ms,
            )
        elif accept_dialog and action_name == "Reset":
            if not was_already_initial:
                def reset_completed() -> bool:
                    try:
                        if downstream_forms.count() > 0:
                            return False
                        if not (yes_btn.is_visible() and yes_btn.is_enabled()):
                            return False
                        return had_downstream or self._active_view_snapshot() != prev_snapshot
                    except Exception:
                        return False

                self._wait_until(
                    "page reset back to initial prompt",
                    reset_completed,
                )
            self._wait_locator_ready(yes_btn)
            self.stage_pause("after Reset completed")
            return

        self.pause(f"after Menu -> {action_name}")

    def reset_journey(self, *, accept_dialog: bool = False) -> None:
        """Open Menu -> Reset and handle confirmation dialog."""
        LOGGER.info("Menu Action: Reset (accept_dialog=%s)", accept_dialog)
        self._trigger_menu_action("Reset", accept_dialog=accept_dialog)

    def logout(self, *, accept_dialog: bool = False) -> None:
        """Open Menu -> Logout and handle confirmation dialog."""
        LOGGER.info("Menu Action: Logout (accept_dialog=%s)", accept_dialog)
        self._trigger_menu_action("Logout", accept_dialog=accept_dialog)
