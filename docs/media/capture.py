"""Capture dashboard screenshots for the demo video (run with the dashboard on :8765)."""
import getpass
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8765"
OUT = Path(__file__).resolve().parent / "shots"
OUT.mkdir(exist_ok=True)
EXPORT = sorted((Path(__file__).resolve().parents[2] / "data" / "exports").glob("incident-*/report.html"))[-1]


# Privacy: blur anything that shows a path on this computer or the account name.
BLUR_JS = """(user) => {
  const pathRe = /(\\/(Users|Volumes|private|home|tmp|var)\\/)|([A-Za-z]:\\\\)/;
  const userRe = new RegExp("\\b" + user + "\\b", "i");
  const hits = new Set();
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    const t = n.textContent;
    if (t && (pathRe.test(t) || userRe.test(t)) && n.parentElement) hits.add(n.parentElement);
  }
  for (const el of document.querySelectorAll("input, textarea")) {
    if (pathRe.test(el.value) || pathRe.test(el.placeholder || "") || userRe.test(el.value)) hits.add(el);
  }
  for (const el of hits) { el.style.filter = "blur(7px)"; el.style.userSelect = "none"; }
  return hits.size;
}"""


def shot(page, name, wait=1200):
    page.wait_for_timeout(wait)
    n = page.evaluate(BLUR_JS, getpass.getuser())
    page.wait_for_timeout(150)
    page.screenshot(path=str(OUT / f"{name}.png"))
    print(f"saved {name} (blurred {n} path/user elements)")


with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    page = b.new_page(viewport={"width": 1600, "height": 900}, device_scale_factor=1.2)

    page.goto(BASE + "/"); shot(page, "01-sources")

    ready = "(() => { const v = document.getElementById('player'); return v && v.readyState >= 2 && !v.seeking; })()"
    page.goto(BASE + "/source/4"); page.wait_for_selector(".ev"); page.wait_for_function(ready, timeout=30000)
    shot(page, "02-timeline")
    page.locator(".ev").nth(6).click(); page.wait_for_function(ready, timeout=30000); shot(page, "03-event-seek", 1500)

    page.goto(BASE + "/source/2"); page.wait_for_selector(".ev")
    page.wait_for_function(ready, timeout=30000)
    page.evaluate("document.getElementById('player').currentTime = 4")
    page.wait_for_function(ready, timeout=30000)
    shot(page, "04-descriptions", 1500)

    page.goto(BASE + "/search")
    page.fill("input[name=q]", "hallway"); page.click("#search-form button")
    page.wait_for_selector("#results .card"); shot(page, "05-search")

    page.goto(BASE + "/summary"); shot(page, "06-summary", 2000)

    page.goto(BASE + "/incidents"); shot(page, "07-incidents")

    page.goto(BASE + "/incident/1"); page.wait_for_selector("#people tr[data-pid]")
    shot(page, "08-incident", 2000)
    page.locator("#people tr[data-pid]").first.click(); page.wait_for_timeout(2500)
    page.locator("#detail").scroll_into_view_if_needed(); shot(page, "09-person-review", 1500)

    page.goto(EXPORT.as_uri()); shot(page, "10-evidence-report")
    page.mouse.wheel(0, 900); shot(page, "11-evidence-timeline")
    b.close()
