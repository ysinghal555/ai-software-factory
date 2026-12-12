"""Shared fixtures for browser end-to-end tests (copy to <workspace>/e2e/conftest.py).

The factory starts the application itself (from factory.json) and passes its
URL in APP_BASE_URL. Tests must never start the server or hard-code a port.

Example test (e2e/test_onboarding.py):

    def test_acknowledge_enables_chat(page, base_url):
        page.goto(base_url + "/")
        with page.expect_request(lambda r: r.url.endswith("/api/disclaimer/acknowledge")
                                 and r.method == "POST"):
            page.click("#ack-btn")
        page.wait_for_selector("#app:not(.hidden)")
        assert page.is_enabled("#message-input")
"""

import os

import pytest
from playwright.sync_api import sync_playwright


@pytest.fixture(scope="session")
def base_url():
    url = os.environ.get("APP_BASE_URL")
    if not url:
        pytest.fail("APP_BASE_URL not set - run e2e tests through: "
                    "python factory/core/cli.py test run --project <id> --suite e2e")
    return url.rstrip("/")


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        yield b
        b.close()


@pytest.fixture()
def page(browser):
    ctx = browser.new_context()
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    yield pg
    ctx.close()
    assert not errors, f"uncaught page errors: {errors}"
