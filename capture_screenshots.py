#!/usr/bin/env python3
"""Seed the local app through its UI and capture the requested screenshots."""

import os
import re
import tempfile
import time
from pathlib import Path

import pymupdf as fitz
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

import app as project


BASE = os.environ.get("SCHEMESAATHI_URL", "http://127.0.0.1:5000")
ROOT = Path(__file__).resolve().parent
OUT = ROOT / "paper_screenshots"
USER_EMAIL = os.environ.get("SCHEMESAATHI_USER_EMAIL", "denjikunn@outlook.com")
USER_PASSWORD = os.environ.get("SCHEMESAATHI_USER_PASSWORD", "")
ADMIN_EMAIL = os.environ.get("SCHEMESAATHI_ADMIN_EMAIL", project.ADMIN_EMAIL)
ADMIN_PASSWORD = os.environ.get("SCHEMESAATHI_ADMIN_PASSWORD", project.ADMIN_PASSWORD)

EXPECTED = {
    "01_home.png": ("/", "Home hero and quick-action cards"),
    "02_home_login_modal.png": ("/", "Home login modal"),
    "03_home_register_modal.png": ("/", "Home registration modal"),
    "04_registration_pending.png": ("/", "Registration success and pending approval notice"),
    "05_login_pending.png": ("/", "Pending-account login notice"),
    "06_explore_schemes.png": ("/schemes", "Scheme catalogue"),
    "07_explore_andhra_pradesh.png": ("/schemes", "Catalogue filtered to Andhra Pradesh"),
    "08_explore_search.png": ("/schemes", "Catalogue search results"),
    "09_scheme_detail.png": ("/schemes", "Expanded scheme details"),
    "10_benefits.png": ("/benefits", "Benefits page"),
    "11_eligibility_pm_kisan_form.png": ("/eligibility", "Filled PM-KISAN eligibility form"),
    "12_eligibility_pm_kisan_eligible.png": ("/eligibility", "Eligible PM-KISAN result and download link"),
    "13_eligibility_pm_kisan_not_eligible.png": ("/eligibility", "PM-KISAN exclusion reasons and clause IDs"),
    "14_eligibility_ap_scheme.png": ("/eligibility", "Indicative Andhra Pradesh scheme result"),
    "15_eligibility_pdf_page1.png": ("PDF", "Rendered first page of a downloaded eligibility PDF"),
    "16_assistant_english.png": ("/assistant", "English assistant conversation with scheme cards"),
    "17_assistant_telugu.png": ("/assistant", "Telugu assistant conversation"),
    "18_assistant_hindi_tenglish.png": ("/assistant", "Hindi and Tenglish assistant conversation"),
    "19_my_activity.png": ("/my-activity", "User activity summary"),
    "20_admin_login.png": ("/admin/login", "Administrator login page"),
    "21_admin_overview.png": ("/admin/overview", "Admin overview with activity charts"),
    "22_admin_analytics.png": ("/admin/analytics", "Full analytics dashboard"),
    "23_analytics_chart_grid.png": ("/admin/analytics", "Analytics chart grid"),
    "24_trend.png": ("/admin/analytics", "Activity trend chart"),
    "25_ai_categories.png": ("/admin/analytics", "Assistant questions by category chart"),
    "26_eligibility_results.png": ("/admin/analytics", "Eligibility result chart"),
    "27_top_schemes.png": ("/admin/analytics", "Most searched schemes chart"),
    "28_schemes_by_category.png": ("/admin/analytics", "Schemes by category chart"),
    "29_schemes_by_state.png": ("/admin/analytics", "Schemes by state chart"),
    "30_user_search_history.png": ("/admin/search-history", "User search history list"),
    "31_user_history_detail.png": ("/admin/search-history/<user_id>", "Test user's activity detail"),
    "32_registered_users_pending.png": ("/admin/users", "Registered users with pending account actions"),
    "33_add_scheme.png": ("/admin/add-scheme", "Add scheme form"),
    "34_documents.png": ("/admin/documents", "Uploaded reference documents"),
    "35_assistant_queries.png": ("/admin/assistant-queries", "Recent assistant questions"),
    "36_login_history.png": ("/admin/login-history", "Recent user login history"),
}

captured = {}
failures = []
throwaway_email = ""
throwaway_password = ""
downloaded_pdfs = []


def wait_ready(page):
    try:
        page.wait_for_load_state("networkidle", timeout=15_000)
    except PlaywrightTimeoutError:
        pass
    page.wait_for_timeout(500)


def redact_other_emails(page):
    allowed = [USER_EMAIL.lower(), ADMIN_EMAIL.lower(), throwaway_email.lower()]
    page.evaluate(
        """allowed => {
          const keep = new Set(allowed.filter(Boolean));
          const email = /[A-Z0-9._%+-]+@[A-Z0-9.-]+\\.[A-Z]{2,}/ig;
          const redact = text => text.replace(email, value =>
            keep.has(value.toLowerCase()) ? value : '[redacted email]');
          const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
          let node;
          while ((node = walker.nextNode())) node.nodeValue = redact(node.nodeValue);
          document.querySelectorAll('input, textarea').forEach(el => {
            if (el.value) el.value = redact(el.value);
          });
        }""",
        allowed,
    )


def capture(page, filename, description=None, full_page=True, selector=None, redact=False):
    try:
        wait_ready(page)
        if filename == "34_documents.png" and "no pdf documents uploaded yet" in page.locator("body").inner_text().lower():
            failures.append((filename, "no reference PDFs are uploaded; skipped the empty-state screenshot"))
            print(f"skipped {filename}: no reference PDFs are uploaded")
            return
        if redact:
            redact_other_emails(page)
        if not selector:
            page.evaluate("window.scrollTo(0, 0)")
        target = OUT / filename
        if selector:
            page.locator(selector).screenshot(path=str(target), animations="allow")
        else:
            page.screenshot(path=str(target), full_page=full_page, animations="allow")
        route, fallback = EXPECTED[filename]
        if filename == "31_user_history_detail.png":
            route = page.url.removeprefix(BASE)
        captured[filename] = (route, description or fallback)
        print(f"saved {filename}")
    except Exception as error:
        failures.append((filename, f"capture failed: {type(error).__name__}"))
        print(f"failed {filename}: {type(error).__name__}")


def go(page, path):
    page.goto(BASE + path, wait_until="networkidle", timeout=45_000)
    wait_ready(page)


def open_home_modal(page, modal):
    page.locator(f'[data-open="{modal}"]').click()
    page.locator(f"#{modal}.show").wait_for(state="visible", timeout=5_000)


def close_notice(page):
    notice = page.locator("#noticeModal")
    if notice.count() and notice.is_visible():
        notice.locator("[data-close]").first.click()
        page.wait_for_timeout(150)


def admin_login(admin_page):
    go(admin_page, "/admin/login")
    if "20_admin_login.png" not in captured:
        capture(admin_page, "20_admin_login.png", full_page=False)
    admin_page.locator('input[name="email"]').fill(ADMIN_EMAIL)
    admin_page.locator('input[name="password"]').fill(ADMIN_PASSWORD)
    admin_page.locator('button[type="submit"]').click()
    try:
        admin_page.wait_for_url(re.compile(r".*/admin(?:/.*)?$"), timeout=15_000)
    except PlaywrightTimeoutError:
        if "Invalid admin email or password" in admin_page.locator("body").inner_text():
            raise RuntimeError("administrator login was rejected")
        raise RuntimeError("administrator login did not reach the dashboard")
    wait_ready(admin_page)


def approve_user(admin_page, email):
    go(admin_page, "/admin/users")
    row = admin_page.locator("tbody tr").filter(has_text=email).first
    if row.count() == 0:
        raise RuntimeError("pending test account was not present in Registered Users")
    approve = row.locator("button.approve")
    if approve.count():
        approve.click()
        wait_ready(admin_page)


def user_login(user_page, email, password):
    go(user_page, "/")
    close_notice(user_page)
    open_home_modal(user_page, "loginModal")
    form = user_page.locator("#loginModal form")
    form.locator('input[name="email"]').fill(email)
    form.locator('input[name="password"]').fill(password)
    form.locator('button[type="submit"]').click()
    wait_ready(user_page)
    notice = user_page.locator("#noticeModal")
    text = notice.inner_text() if notice.count() and notice.is_visible() else ""
    if "waiting for admin approval" in text.lower():
        return "pending"
    if "invalid email or password" in text.lower():
        return "invalid"
    if user_page.locator('a[href="/logout"]').count() == 0:
        return "not-logged-in"
    close_notice(user_page)
    return "approved"


def search_and_view(page, query, viewed):
    box = page.locator("#schemeSearch")
    box.fill(query)
    page.wait_for_timeout(1_350)
    cards = page.locator(".scheme-card:visible")
    if cards.count():
        for index in range(cards.count()):
            card = cards.nth(index)
            scheme_id = card.get_attribute("data-id")
            if scheme_id not in viewed:
                details = card.locator("details")
                details.locator("summary").click()
                viewed.add(scheme_id)
                page.wait_for_timeout(250)
                return scheme_id
    return None


def view_scheme_by_id(page, scheme_id, viewed):
    page.locator("#schemeSearch").fill("")
    card = page.locator(f'.scheme-card[data-id="{scheme_id}"]')
    if card.count() == 0:
        return False
    card.scroll_into_view_if_needed()
    details = card.locator("details")
    if not details.evaluate("(el) => el.open"):
        details.locator("summary").click()
    viewed.add(scheme_id)
    page.wait_for_timeout(250)
    return True


def apply_scheme(page, scheme_id):
    page.locator("#schemeSearch").fill("")
    card = page.locator(f'.scheme-card[data-id="{scheme_id}"]')
    if not card.count():
        return False
    card.scroll_into_view_if_needed()
    details = card.locator("details")
    if not details.evaluate("(el) => el.open"):
        details.locator("summary").click()
    page.wait_for_timeout(150)
    card.locator("a.js-apply").click()
    page.wait_for_timeout(500)
    return True


def fill_eligibility(page, scheme_id, values):
    page.locator("#scheme_id").select_option(scheme_id)
    for key, value in values.items():
        control = page.locator(f"#f_{key}")
        control.wait_for(state="visible", timeout=5_000)
        if control.evaluate("(el) => el.tagName === 'SELECT'"):
            control.select_option(label=str(value))
        else:
            control.fill(str(value))


def submit_eligibility(page, expected_label):
    page.locator("#checkBtn").click()
    page.locator("#result .verdict .big").wait_for(state="visible", timeout=20_000)
    label = page.locator("#result .verdict .big").inner_text().strip().upper()
    if expected_label not in label:
        raise RuntimeError("eligibility result did not match the requested test case")
    wait_ready(page)


def download_eligibility_pdf(page, filename, temp_dir, render=False):
    link = page.locator("#result a.btn-dl")
    if not link.count():
        return False
    with page.expect_download(timeout=20_000) as download_info:
        link.click()
    download = download_info.value
    path = Path(temp_dir) / download.suggested_filename
    download.save_as(path)
    downloaded_pdfs.append(path)
    if render:
        doc = fitz.open(path)
        pixmap = doc[0].get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
        pixmap.save(str(OUT / filename))
        doc.close()
        captured[filename] = ("PDF", EXPECTED[filename][1])
        print(f"saved {filename}")
    return True


def ask_assistant(page, category, question):
    page.locator("#category").select_option(label=category)
    old_count = page.locator("#messages .message.user").count()
    page.locator("#question").fill(question)
    page.locator("#sendBtn").click()
    page.wait_for_function(
        "() => !document.querySelector('#sendBtn').disabled",
        timeout=90_000,
    )
    page.wait_for_function(
        "count => document.querySelectorAll('#messages .message.user').length >= count",
        arg=old_count + 1,
        timeout=5_000,
    )
    page.wait_for_timeout(500)
    latest = page.locator("#messages .message.bot:not(:has(.typing))").last
    if not latest.inner_text().strip():
        raise RuntimeError("assistant returned an empty answer")


def write_index():
    rows = ["# SchemeSaathi screenshots", "", "| Filename | Page/URL | What it shows |",
            "|---|---|---|"]
    for filename, (route, description) in EXPECTED.items():
        if filename in captured:
            actual_route, actual_description = captured[filename]
            rows.append(f"| `{filename}` | `{actual_route}` | {actual_description} |")
        else:
            reason = next((why for name, why in failures if name == filename),
                          "not captured because an earlier workflow step stopped")
            rows.append(f"| `{filename}` | `{route}` | FAILED: {reason} |")
    if failures:
        rows.extend(["", "## Failures", ""])
        rows.extend(f"- `{name}` — {reason}" for name, reason in failures)
    (OUT / "INDEX.md").write_text("\n".join(rows) + "\n", encoding="utf-8")


def run():
    global throwaway_email, throwaway_password
    OUT.mkdir(exist_ok=True)
    if not USER_PASSWORD:
        raise RuntimeError("set SCHEMESAATHI_USER_PASSWORD for the provided test account")

    with tempfile.TemporaryDirectory(prefix="schemesaathi-pdfs-") as temp_dir:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            context_options = {
                "viewport": {"width": 1440, "height": 900},
                "device_scale_factor": 2,
                "color_scheme": "light",
                "accept_downloads": True,
            }
            user_context = browser.new_context(**context_options)
            admin_context = browser.new_context(**context_options)
            user_page = user_context.new_page()
            admin_page = admin_context.new_page()
            user_page.on("popup", lambda popup: popup.close())
            admin_page.on("popup", lambda popup: popup.close())

            try:
                status = user_login(user_page, USER_EMAIL, USER_PASSWORD)
                if status == "pending":
                    admin_login(admin_page)
                    approve_user(admin_page, USER_EMAIL)
                    status = user_login(user_page, USER_EMAIL, USER_PASSWORD)
                if status != "approved":
                    raise RuntimeError("provided user account could not be logged in")

                # Seed searches, scheme views and official-link opens through the UI.
                go(user_page, "/schemes")
                viewed = set()
                for term in ("kisan", "scholarship", "pension", "women", "health"):
                    search_and_view(user_page, term, viewed)
                scheme_ids = user_page.locator(".scheme-card").evaluate_all(
                    "(cards) => cards.map(card => card.dataset.id)"
                )
                for scheme_id in scheme_ids:
                    if len(viewed) >= 8:
                        break
                    if scheme_id not in viewed:
                        view_scheme_by_id(user_page, scheme_id, viewed)
                for scheme_id in ("PMKISAN", "PMJAY", "AP_NTR_BHAROSA"):
                    apply_scheme(user_page, scheme_id)

                # Seed eligibility results using the actual dynamic form.
                go(user_page, "/eligibility")
                fill_eligibility(user_page, "PMKISAN", {
                    "occupation": "Farmer", "land_holding": "Yes", "land_acres": 2,
                    "income_tax_payer": "No", "monthly_pension": 0,
                })
                submit_eligibility(user_page, "ELIGIBLE")
                if not download_eligibility_pdf(
                    user_page, "15_eligibility_pdf_page1.png", temp_dir
                ):
                    failures.append(("15_eligibility_pdf_page1.png", "eligible result had no PDF download"))

                fill_eligibility(user_page, "PMKISAN", {
                    "occupation": "Government Employee", "land_holding": "Yes", "land_acres": 6,
                    "income_tax_payer": "Yes", "monthly_pension": 0,
                })
                submit_eligibility(user_page, "NOT ELIGIBLE")
                if not user_page.locator("#result .reason small").count():
                    raise RuntimeError("PM-KISAN exclusion result did not show policy clause IDs")

                additional_checks = [
                    ("NSAP_IGNOAPS", {"age": 65, "household_bpl": "Yes"}, "ELIGIBLE"),
                    ("NSAP_IGNOAPS", {"age": 45, "household_bpl": "Yes"}, "NOT ELIGIBLE"),
                    ("PMAYG", {"area": "Rural", "house_type": "Kutcha", "rooms": 2,
                               "owns_motor_vehicle": "No", "occupation": "Unemployed",
                               "income_tax_payer": "No", "annual_income": 120000}, "ELIGIBLE"),
                    ("PMAYG", {"area": "Rural", "house_type": "Pucca",
                               "owns_motor_vehicle": "No", "occupation": "Unemployed",
                               "income_tax_payer": "No", "annual_income": 120000}, "NOT ELIGIBLE"),
                    ("PMJAY", {"secc_deprived": "Yes", "occupation": "Unemployed",
                               "owns_motor_vehicle": "No", "income_tax_payer": "No"}, "ELIGIBLE"),
                    ("PMJAY", {"secc_deprived": "No", "occupation": "Unemployed",
                               "owns_motor_vehicle": "No", "income_tax_payer": "No"}, "NOT ELIGIBLE"),
                    ("PMUY", {"gender": "Female", "age": 30, "household_bpl": "Yes",
                              "has_lpg_connection": "No"}, "ELIGIBLE"),
                    ("PMUY", {"gender": "Male", "age": 30, "household_bpl": "Yes",
                              "has_lpg_connection": "No"}, "NOT ELIGIBLE"),
                    ("SSY", {"has_girl_child": "Yes", "girl_child_age": 5,
                             "existing_ssy_accounts": 0}, "ELIGIBLE"),
                    ("SSY", {"has_girl_child": "No", "existing_ssy_accounts": 0},
                     "NOT ELIGIBLE"),
                    ("AP_ANNADATA_SUKHIBHAVA", {"ap_resident": "Yes", "cultivates_land": "Yes",
                                                "occupation": "Farmer", "income_tax_payer": "No"},
                     "ELIGIBLE"),
                    ("AP_ANNADATA_SUKHIBHAVA", {"ap_resident": "No", "cultivates_land": "Yes",
                                                "occupation": "Farmer", "income_tax_payer": "No"},
                     "NOT ELIGIBLE"),
                    ("AP_TALLIKI_VANDANAM", {"ap_resident": "Yes", "school_child": "Yes",
                                             "household_bpl": "Yes"}, "ELIGIBLE"),
                    ("AP_TALLIKI_VANDANAM", {"ap_resident": "Yes", "school_child": "No",
                                             "household_bpl": "Yes"}, "NOT ELIGIBLE"),
                    ("AP_NTR_BHAROSA", {"ap_resident": "Yes",
                                        "pension_category": "Elderly (60 years or above)",
                                        "age": 65, "household_bpl": "Yes"}, "ELIGIBLE"),
                    ("AP_NTR_BHAROSA", {"ap_resident": "Yes", "pension_category": "None of these",
                                        "age": 45, "household_bpl": "No"}, "NOT ELIGIBLE"),
                ]
                for index, (scheme_id, values, verdict) in enumerate(additional_checks):
                    fill_eligibility(user_page, scheme_id, values)
                    submit_eligibility(user_page, verdict)
                    if verdict == "ELIGIBLE" and index in (2, 10):
                        download_eligibility_pdf(
                            user_page, "15_eligibility_pdf_page1.png", temp_dir
                        )

                fill_eligibility(user_page, "AP_TALLIKI_VANDANAM", {
                    "ap_resident": "Yes", "school_child": "Yes", "household_bpl": "Yes",
                })
                submit_eligibility(user_page, "ELIGIBLE")

                # Ask 12 questions, waiting for each rendered assistant response.
                assistant_pages = {}
                english = [
                    ("Education", "Scholarships for engineering students in AP"),
                    ("Farmers", "Am I eligible for PM Kisan if I have 3 acres?"),
                    ("Health Care", "What documents are needed for PM-JAY?"),
                    ("Household", "How can I apply for old age pension in Andhra Pradesh?"),
                    ("Women", "What are the benefits of Ujjwala for women?"),
                    ("Education", "Can a student from a low-income family get a scholarship?"),
                ]
                assistant_pages["16_assistant_english.png"] = user_context.new_page()
                go(assistant_pages["16_assistant_english.png"], "/assistant")
                for category, question in english:
                    ask_assistant(assistant_pages["16_assistant_english.png"], category, question)

                telugu = [
                    ("Farmers", "ఆంధ్రప్రదేశ్‌లో రైతులకు అందుబాటులో ఉన్న పథకాలు ఏమిటి?"),
                    ("Farmers", "పీఎం కిసాన్ పథకానికి అర్హత ఏమిటి?"),
                    ("Education", "విద్యార్థులకు స్కాలర్‌షిప్ ఎలా పొందాలి?"),
                ]
                assistant_pages["17_assistant_telugu.png"] = user_context.new_page()
                go(assistant_pages["17_assistant_telugu.png"], "/assistant")
                for category, question in telugu:
                    ask_assistant(assistant_pages["17_assistant_telugu.png"], category, question)

                hindi_tenglish = [
                    ("Farmers", "प्रधानमंत्री किसान सम्मान निधि के लिए कौन पात्र है?"),
                    ("Farmers", "AP lo 3 acres unna farmer PM Kisan ki eligible aa?"),
                    ("Women", "Mahila ke liye Ujjwala yojana ke benefits kya hain?"),
                ]
                assistant_pages["18_assistant_hindi_tenglish.png"] = user_context.new_page()
                go(assistant_pages["18_assistant_hindi_tenglish.png"], "/assistant")
                for category, question in hindi_tenglish:
                    ask_assistant(assistant_pages["18_assistant_hindi_tenglish.png"], category, question)

                # Four successful logins total (initial login plus three more).
                for _ in range(3):
                    go(user_page, "/logout")
                    go(user_page, "/")
                    close_notice(user_page)
                    status = user_login(user_page, USER_EMAIL, USER_PASSWORD)
                    if status != "approved":
                        raise RuntimeError("repeat user login failed")

                # The requested pending-account flow is part of the activity seed.
                go(user_page, "/")
                close_notice(user_page)
                capture(user_page, "01_home.png")
                go(user_page, "/logout")
                go(user_page, "/")
                close_notice(user_page)

                throwaway_email = f"papershots-{int(time.time())}@example.invalid"
                throwaway_password = f"Shot{int(time.time())}Pass"
                open_home_modal(user_page, "loginModal")
                capture(user_page, "02_home_login_modal.png", full_page=False)
                user_page.locator("#loginModal [data-close]").click()
                open_home_modal(user_page, "registerModal")
                capture(user_page, "03_home_register_modal.png", full_page=False)
                reg = user_page.locator("#registerModal form")
                reg.locator('input[name="full_name"]').fill("Paper Screenshot Test")
                reg.locator('input[name="email"]').fill(throwaway_email)
                reg.locator('input[name="password"]').fill(throwaway_password)
                reg.locator('button[type="submit"]').click()
                wait_ready(user_page)
                if "registration successful" not in user_page.locator("#noticeModal").inner_text().lower():
                    raise RuntimeError("throwaway test account registration did not succeed")
                capture(user_page, "04_registration_pending.png", full_page=False)

                close_notice(user_page)
                open_home_modal(user_page, "loginModal")
                login_form = user_page.locator("#loginModal form")
                login_form.locator('input[name="email"]').fill(throwaway_email)
                login_form.locator('input[name="password"]').fill(throwaway_password)
                login_form.locator('button[type="submit"]').click()
                wait_ready(user_page)
                if "waiting for admin approval" not in user_page.locator("#noticeModal").inner_text().lower():
                    raise RuntimeError("throwaway account did not show its pending-approval notice")
                capture(user_page, "05_login_pending.png", full_page=False)

                if not admin_page.url.startswith(BASE + "/admin"):
                    admin_login(admin_page)
                go(admin_page, "/admin/users")
                capture(admin_page, "32_registered_users_pending.png", redact=True)

                # Resume the main user account for scheme, eligibility and benefits pages.
                status = user_login(user_page, USER_EMAIL, USER_PASSWORD)
                if status != "approved":
                    raise RuntimeError("main test account could not be resumed after admin approval")

                go(user_page, "/schemes")
                capture(user_page, "06_explore_schemes.png")
                user_page.locator("#stateFilter").select_option(label="Andhra Pradesh")
                wait_ready(user_page)
                capture(user_page, "07_explore_andhra_pradesh.png")
                user_page.locator("#stateFilter").select_option(label="All governments")
                user_page.locator("#schemeSearch").fill("scholarship")
                wait_ready(user_page)
                capture(user_page, "08_explore_search.png")
                user_page.locator("#schemeSearch").fill("PM-KISAN")
                wait_ready(user_page)
                pm_card = user_page.locator('.scheme-card[data-id="PMKISAN"]')
                pm_card.locator("details summary").click()
                capture(user_page, "09_scheme_detail.png")
                go(user_page, "/benefits")
                capture(user_page, "10_benefits.png")

                go(user_page, "/eligibility")
                fill_eligibility(user_page, "PMKISAN", {
                    "occupation": "Farmer", "land_holding": "Yes", "land_acres": 2,
                    "income_tax_payer": "No", "monthly_pension": 0,
                })
                capture(user_page, "11_eligibility_pm_kisan_form.png")
                submit_eligibility(user_page, "ELIGIBLE")
                capture(user_page, "12_eligibility_pm_kisan_eligible.png")
                if downloaded_pdfs:
                    doc = fitz.open(downloaded_pdfs[0])
                    doc[0].get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False).save(
                        str(OUT / "15_eligibility_pdf_page1.png")
                    )
                    doc.close()
                    captured["15_eligibility_pdf_page1.png"] = (
                        "PDF", EXPECTED["15_eligibility_pdf_page1.png"][1]
                    )
                    print("saved 15_eligibility_pdf_page1.png")
                else:
                    failures.append(("15_eligibility_pdf_page1.png", "no eligible PDF was downloaded"))

                fill_eligibility(user_page, "PMKISAN", {
                    "occupation": "Government Employee", "land_holding": "Yes", "land_acres": 6,
                    "income_tax_payer": "Yes", "monthly_pension": 0,
                })
                submit_eligibility(user_page, "NOT ELIGIBLE")
                capture(user_page, "13_eligibility_pm_kisan_not_eligible.png")
                fill_eligibility(user_page, "AP_TALLIKI_VANDANAM", {
                    "ap_resident": "Yes", "school_child": "Yes", "household_bpl": "Yes",
                })
                submit_eligibility(user_page, "ELIGIBLE")
                capture(user_page, "14_eligibility_ap_scheme.png")

                for filename, assistant_page in assistant_pages.items():
                    capture(assistant_page, filename, full_page=False)
                go(user_page, "/my-activity")
                capture(user_page, "19_my_activity.png")

                go(admin_page, "/admin/overview")
                capture(admin_page, "21_admin_overview.png", redact=True)
                go(admin_page, "/admin/analytics")
                capture(admin_page, "22_admin_analytics.png", redact=True)
                capture(admin_page, "23_analytics_chart_grid.png", selector=".chart-grid", redact=True)
                empty_charts = admin_page.locator(".chart-box.is-empty").count()
                if empty_charts:
                    failures.append(("analytics charts", f"{empty_charts} chart(s) rendered an empty state"))
                for filename, canvas_id in (
                    ("24_trend.png", "ch-trend"),
                    ("25_ai_categories.png", "ch-ai"),
                    ("26_eligibility_results.png", "ch-elig"),
                    ("27_top_schemes.png", "ch-top"),
                    ("28_schemes_by_category.png", "ch-cat"),
                    ("29_schemes_by_state.png", "ch-state"),
                ):
                    capture(
                        admin_page, filename, selector=f"#{canvas_id}",
                        description=EXPECTED[filename][1], redact=True,
                    )

                go(admin_page, "/admin/search-history")
                capture(admin_page, "30_user_search_history.png", redact=True)
                detail_link = admin_page.locator("tbody tr").filter(
                    has_text=USER_EMAIL
                ).locator("a.user-link").first
                if detail_link.count():
                    detail_link.click()
                    wait_ready(admin_page)
                    capture(admin_page, "31_user_history_detail.png", redact=True)
                else:
                    failures.append(("31_user_history_detail.png", "test user's history link was not present"))

                for name, page in (
                    ("33_add_scheme.png", "add-scheme"),
                    ("34_documents.png", "documents"),
                    ("35_assistant_queries.png", "assistant-queries"),
                    ("36_login_history.png", "login-history"),
                ):
                    go(admin_page, "/admin/" + page)
                    capture(admin_page, name, redact=True)

                approve_user(admin_page, throwaway_email)
            finally:
                user_context.close()
                admin_context.close()
                browser.close()


if __name__ == "__main__":
    try:
        run()
    except Exception as error:
        failures.append(("workflow", f"{type(error).__name__}: {str(error)}"))
        print(f"workflow stopped: {type(error).__name__}: {error}")
    finally:
        for filename in EXPECTED:
            if filename not in captured and not any(name == filename for name, _ in failures):
                failures.append((filename, "not captured because the workflow stopped before this step"))
        write_index()
        print(f"saved {len(captured)} screenshots under {OUT}")
        print(f"failed screenshots: {sum(1 for name in EXPECTED if name not in captured)}")
