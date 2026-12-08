"""Browser smoke test of a running Yatta: sign in, open each page, check errors.

    YATTA_KEY=<key> YATTA_URL=http://localhost:8790 \\
        uv run --no-project --with playwright python scripts/e2e.py [OUT]

Works with an owner or a guest key and any data, as long as at least one
avatar is visible. Uses Chrome or Chromium at $CHROME (default
/usr/bin/google-chrome). Screenshots go to OUT, a temporary folder by default.
"""

import os
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = os.environ.get("YATTA_URL", "http://localhost:8790")
KEY = os.environ["YATTA_KEY"]
OUT = Path(
    sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp(prefix="yatta-e2e-")
)
VIEWPORTS = {
    "desktop": {"width": 1440, "height": 1000},
    "phone": {"width": 390, "height": 844},
}
PAGES = ("avatars", "voices", "train", "library")


def assert_fits(page, viewport, what):
    width = page.evaluate("document.documentElement.scrollWidth")
    assert width <= viewport["width"] + 1, f"{what} overflows: {width}px"


def check(browser, name, viewport):
    page = browser.new_page(viewport=viewport)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    # A 401 before signing in is expected; any other console error is a bug.
    page.on(
        "console",
        lambda m: (
            m.type == "error" and "401" not in m.text and errors.append(m.text)
        ),
    )

    page.goto(URL, wait_until="networkidle")
    page.wait_for_selector(".hero")
    page.screenshot(path=str(OUT / f"{name}-landing.png"))
    page.fill("input[type=password]", "wrong key")
    page.click("button:has-text('Enter')")
    page.wait_for_selector("text=Wrong key")

    page.fill("input[type=password]", KEY)
    page.click("button:has-text('Enter')")
    page.wait_for_selector(".settings img.thumb")
    page.locator("textarea").fill("Hello from the Yatta browser test.")
    page.wait_for_timeout(300)
    page.screenshot(path=str(OUT / f"{name}-create.png"), full_page=True)
    assert_fits(page, viewport, f"{name} /create")

    for route in PAGES:
        page.goto(f"{URL}/{route}", wait_until="networkidle")
        page.wait_for_timeout(500)
        page.screenshot(path=str(OUT / f"{name}-{route}.png"), full_page=True)
        assert_fits(page, viewport, f"{name} /{route}")
    assert not errors, errors
    page.close()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=os.environ.get("CHROME", "/usr/bin/google-chrome"),
            headless=True,
            args=["--no-sandbox"],
        )
        for name, viewport in VIEWPORTS.items():
            check(browser, name, viewport)
        browser.close()
    print(f"ok; screenshots in {OUT}")


if __name__ == "__main__":
    main()
