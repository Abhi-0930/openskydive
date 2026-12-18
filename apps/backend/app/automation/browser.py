"""Browser automation with Playwright driving the installed Microsoft Edge.

A separate, fresh browser profile is used: never the user's own profile, cookies or logins.
Call only from the automation thread (Playwright's sync API is thread-bound).
"""

from typing import Any

from playwright.sync_api import Browser as PwBrowser
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, Playwright, sync_playwright

from app.automation.desktop import ActionError


class Browser:
    def __init__(self, headless: bool) -> None:
        self._headless = headless
        self._pw: Playwright | None = None
        self._browser: PwBrowser | None = None
        self._page: Page | None = None

    def _get_page(self) -> Page:
        if self._page is None or self._page.is_closed():
            if self._pw is None:
                self._pw = sync_playwright().start()
            if self._browser is None or not self._browser.is_connected():
                self._browser = self._pw.chromium.launch(channel="msedge", headless=self._headless)
            self._page = self._browser.new_context().new_page()
        return self._page

    def _state(self) -> dict[str, Any]:
        page = self._get_page()
        return {"url": page.url, "title": page.title()}  # page-controlled text: untrusted data

    def navigate(self, url: str) -> dict[str, Any]:
        self._run(lambda p: p.goto(url, wait_until="domcontentloaded", timeout=30_000))
        return self._state()

    def click(self, selector: str) -> dict[str, Any]:
        self._run(lambda p: p.click(selector, timeout=10_000))
        return self._state()

    def type(self, selector: str, text: str, submit: bool) -> dict[str, Any]:
        def do(p: Page) -> None:
            p.fill(selector, text, timeout=10_000)
            if submit:
                p.press(selector, "Enter")

        self._run(do)
        return self._state()

    def _run(self, fn: Any) -> None:
        try:
            fn(self._get_page())
        except PlaywrightError as e:
            raise ActionError(str(e).splitlines()[0][:300]) from e

    def close(self) -> None:
        if self._browser is not None:
            self._browser.close()
        if self._pw is not None:
            self._pw.stop()
        self._pw = self._browser = self._page = None
