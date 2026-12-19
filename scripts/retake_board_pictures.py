"""Retake wiki board and item attachment pictures with default and example custom themes."""

import base64
import json
import math
import os
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
import zlib
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bd_lite.proc import NO_WINDOW  # noqa: E402

EXAMPLES = {
    "teal-square": """:root {
  --accent: light-dark(#24837B, #3AA99F);
  --need: light-dark(#24837B, #3AA99F);
  --drop: light-dark(#24837B, #3AA99F);
  --radius-card: 0;
  --radius: 0;
}
""",
    "serif-paper": """:root {
  --font: Georgia, "Times New Roman", serif;
  --bg: light-dark(#FAF7EE, #14120F);
  --card: light-dark(#FFFFFF, #1F1C18);
  --radius-card: 10px;
}
""",
}


def request(url: str, path: str, body: dict | None = None):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url + path, data=data, headers={"Content-Type": "application/json", "X-BD-Lite": "1"})
    with opener.open(req, timeout=10) as response:
        return json.load(response)


@contextmanager
def temporary_server(custom_css: str | None = None):
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder)
        storage, config = home / "server", home / "client"
        storage.mkdir()
        config.mkdir()
        if custom_css is not None:
            (storage / "board-custom.css").write_text(custom_css, encoding="utf-8")
        env = {key: value for key, value in os.environ.items() if not key.upper().startswith(("BEADS_", "BD_"))}
        env.update(BD_LITE_HOME=str(storage), BD_LITE_CONFIG_HOME=str(config), PYTHONPATH=str(ROOT / "src"))
        while True:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            if port != 8790:
                break
        url = f"http://127.0.0.1:{port}"
        (config / "config.json").write_text(json.dumps({"server_url": url, "real_bd": ""}), encoding="utf-8")
        log_path = home / "server-output.log"
        with log_path.open("wb") as log:
            process = subprocess.Popen(
                [sys.executable, "-m", "bd_lite.server.serve", "serve", "--port", str(port)],
                cwd=ROOT, env=env, stdout=log, stderr=log, creationflags=NO_WINDOW,
            )
            try:
                deadline = time.monotonic() + 20
                while process.poll() is None and time.monotonic() < deadline:
                    if f"bd-lite server on 127.0.0.1:{port}," in log_path.read_text(encoding="utf-8", errors="replace"):
                        break
                    time.sleep(0.05)
                else:
                    raise RuntimeError(f"temporary server did not start: {log_path.read_text(encoding='utf-8', errors='replace')}")
                yield url
            finally:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


def sample_png(blocks) -> bytes:
    width, height = 320, 180
    pixels = bytearray()
    for y in range(height):
        pixels.append(0)
        for x in range(width):
            color = (248, 250, 252)
            for left, top, right, bottom, fill in blocks:
                if left <= x < right and top <= y < bottom:
                    color = fill
            pixels.extend(color)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
             + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b""))


def seed(url: str) -> str:
    request(url, "/api/admin/writable", {"writable": True})
    request(url, "/api/admin/board", {"board": True})
    request(url, "/api/admin/repos", {"name": "shop-app", "prefix": "shop"})

    def create(title, issue_type="task", priority=2, status="open", actor="sample", **fields):
        item = request(url, "/api/r/shop-app/create", {
            "actor": actor, "issues": [{"title": title, "issue_type": issue_type, "priority": priority, **fields}],
        })[0]
        if status != "open":
            request(url, "/api/r/shop-app/update", {"actor": actor, "ids": [item["id"]], "set": {"status": status}})
        return item["id"]

    # Cards of one priority sort by creation time, in whole seconds, so pairs that must keep their order wait.
    def tick():
        time.sleep(1.05)

    epic = create("Checkout redesign", "epic", 1)
    tick()
    decision = create("Pick the payment provider", "task", 1, labels=["human"])
    create("One page checkout form", "feature", 1, "in_progress", "Ada", parent=epic, assignee="Ada")
    create("Pay with iDEAL and cards", "feature", 1, parent=epic, deps=[f"blocks:{decision}"])
    tick()
    create("Discount code field rejects lowercase codes", "bug", 1, "in_progress", "Grace", assignee="Grace")
    create("Order email shows the wrong delivery date", "bug", status="blocked")
    create("Product search returns no results for plurals", "bug")
    tick()
    create("Approve the new checkout copy", labels=["human"])
    create("Save the cart between visits", status="in_progress", actor="Linus", assignee="Linus")
    for title in ("Add order history page", "Upgrade the image library"):
        create(title, status="deferred")
    for title in ("Show the cart item count", "Fix the checkout heading", "Add product thumbnails"):
        item = create(title)
        request(url, "/api/r/shop-app/close", {"actor": "sample", "ids": [item]})

    item = create("Checkout page mockup review", status="deferred",
                  description="Review the checkout layout and shopping notes attached below.",
                  acceptance_criteria="Keep the order summary clear and the checkout button easy to find.")
    blocks = [(16, 16, 304, 40, (63, 81, 181)), (16, 56, 184, 164, (220, 228, 240)),
              (200, 56, 304, 112, (255, 213, 128)), (200, 128, 304, 164, (46, 125, 92))]
    image = sample_png(blocks)
    notes = b"# Shopping notes\n\n- Add a canvas tote and two mugs.\n- Show delivery costs before payment.\n"
    for name, data in (("checkout-mockup.png", image), ("shopping-notes.md", notes)):
        attached = request(url, "/api/r/shop-app/attach", {
            "actor": "sample", "id": item, "name": name, "data": base64.b64encode(data).decode("ascii"),
        })
        assert attached["name"] == name and attached["size"] == len(data)
    return item


def seed_item_page(url: str) -> str:
    request(url, "/api/admin/repos", {"name": "demo-shop", "prefix": "demo-shop"})

    def create(title, issue_type="task", priority=1, **fields):
        return request(url, "/api/r/demo-shop/create", {
            "actor": "Claude", "issues": [{"title": title, "issue_type": issue_type, "priority": priority, **fields}],
        })[0]["id"]

    epic = create("Cart and checkout fixes", "epic")
    item = create(
        "Fix the price rounding on the cart page", "bug", 0, parent=epic, assignee="Claude",
        description="The cart total is off by one cent on discounted items. The cart rounds the discount before the API rounds the final total.",
        acceptance_criteria="- A discounted item totals the same in the cart and in the API.\n- Add a regression test for a half-cent discount.",
    )
    request(url, "/api/r/demo-shop/update", {"actor": "Claude", "ids": [item], "set": {"status": "in_progress"}})
    create("Show prices with two decimals everywhere", deps=[f"blocks:{item}"])

    blocks = [(24, 32, 40, 40, (63, 81, 181)), (36, 40, 44, 112, (63, 81, 181)),
              (44, 48, 144, 96, (220, 228, 240)), (44, 104, 144, 112, (63, 81, 181)),
              (52, 124, 68, 140, (63, 81, 181)), (120, 124, 136, 140, (63, 81, 181))]
    digits = ("010/110/010/010/111", "111/001/111/100/111", "000/000/000/000/010",
              "111/001/111/001/111", "101/101/111/001/001")
    for index, digit in enumerate(digits):
        for y, row in enumerate(digit.split("/")):
            for x, pixel in enumerate(row):
                if pixel == "1":
                    left, top = 168 + index * 24 + x * 6, 64 + y * 6
                    blocks.append((left, top, left + 6, top + 6, (190, 45, 45)))
    trace = (b"# Rounding trace\n\n"
             b"- Half-cent case: 13.00 minus 0.655 should round once to 12.35.\n"
             b"- Cart rounds the discount to 0.66, then rounds the total to 12.34.\n"
             b"- API rounds the exact total 12.345 to 12.35.\n")
    for name, data in (("cart-wrong-price.png", sample_png(blocks)), ("rounding-trace.md", trace)):
        request(url, "/api/r/demo-shop/attach", {
            "actor": "Claude", "id": item, "name": name, "data": base64.b64encode(data).decode("ascii"),
        })
    for actor, text in (
        ("Claude", "Reproduce with a 13.00 item and a 0.655 discount. The cart shows 12.34 while the API returns 12.35."),
        ("Claude", "Rounding happens twice, in cart.js and in the API."),
        ("Review agent", "Keep the rounding at the final total and cover the half-cent case with a regression test."),
    ):
        request(url, "/api/r/demo-shop/comment", {"actor": actor, "id": item, "text": text})
    return item


def take_pictures(url: str, attachment_item: str, board_name="board", item_name="item-attachments") -> None:
    from playwright.sync_api import sync_playwright

    output = ROOT / "wiki" / "public" / "images"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            for size, width in (("wide", 1100), ("phone", 390)):
                for theme in ("light", "dark"):
                    context = browser.new_context(viewport={"width": width, "height": 1200}, device_scale_factor=2, color_scheme=theme)
                    try:
                        page = context.new_page()
                        page.goto(url + "/board?repo=shop-app")
                        page.wait_for_function("document.getElementById('count-ready').textContent === '4'")
                        page.evaluate("document.fonts.ready")
                        if size == "phone":
                            page.locator('#colnav button[data-status="ready"]').click()
                            cards = page.locator("#col-ready .card")
                            bottom = cards.nth(2).bounding_box()
                            height = bottom["y"] + bottom["height"] + 8
                        else:
                            height = page.locator(".col:not(.folded) .card").evaluate_all(
                                "cards => Math.max(...cards.map(card => card.getBoundingClientRect().bottom)) + 25"
                            )
                        page.screenshot(path=str(output / f"{board_name}-{size}-{theme}.png"),
                                        clip={"x": 0, "y": 0, "width": width, "height": math.ceil(height)},
                                        animations="disabled")
                        page.goto(url + f"/board?repo=shop-app&theme={theme}#bead={attachment_item}")
                        page.wait_for_function("document.getElementById('d-attachments-count').textContent === '2'")
                        page.evaluate("document.fonts.ready")
                        if size == "phone":
                            # The fields panel fills the phone screen, the picture is about the attachments.
                            page.add_style_tag(content="#d-side { display: none }")
                        page.locator("#d-attachments img").evaluate("image => image.loading = 'eager'")
                        page.locator("#d-attachments img").evaluate("image => image.decode()")
                        bottom = page.locator("#d-attachments-block").bounding_box()
                        height = math.ceil(bottom["y"] + bottom["height"] + 16)
                        page.set_viewport_size({"width": width, "height": max(1200, height)})
                        page.screenshot(path=str(output / f"{item_name}-{size}-{theme}.png"),
                                        clip={"x": 0, "y": 0, "width": width, "height": height},
                                        animations="disabled")
                    finally:
                        context.close()
        finally:
            browser.close()


def take_item_page_pictures(url: str, item: str) -> None:
    from playwright.sync_api import sync_playwright

    output = ROOT / "wiki" / "public" / "images"
    width = 1440
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            for theme in ("light", "dark"):
                context = browser.new_context(viewport={"width": width, "height": 1200}, device_scale_factor=2, color_scheme=theme)
                try:
                    page = context.new_page()
                    page.goto(url + f"/board?repo=demo-shop&theme={theme}#bead={item}")
                    page.wait_for_function("document.getElementById('d-attachments-count').textContent === '2'")
                    page.wait_for_function("document.querySelectorAll('#d-comments li').length === 3 && document.querySelectorAll('#d-deps li').length > 0")
                    page.evaluate("document.fonts.ready")
                    page.locator("#d-attachments img").evaluate("image => image.loading = 'eager'")
                    page.locator("#d-attachments img").evaluate("image => image.decode()")
                    height = page.locator("#d-main, #d-side, #d-attachments-block").evaluate_all(
                        "elements => Math.max(...elements.map(element => element.getBoundingClientRect().bottom)) + 16"
                    )
                    height = math.ceil(height)
                    page.set_viewport_size({"width": width, "height": height})
                    page.screenshot(path=str(output / f"item-full-wide-{theme}.png"),
                                    clip={"x": 0, "y": 0, "width": width, "height": height}, animations="disabled")
                finally:
                    context.close()
        finally:
            browser.close()


def main() -> None:
    with temporary_server() as url:
        attachment_item = seed(url)
        item = seed_item_page(url)
        take_pictures(url, attachment_item)
        take_item_page_pictures(url, item)
    for name, css in EXAMPLES.items():
        with temporary_server(css) as url:
            item = seed(url)
            take_pictures(url, item, f"theme-{name}-board", f"theme-{name}-item")


if __name__ == "__main__":
    main()
