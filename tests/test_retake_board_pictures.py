"""Check picture sample data without a browser."""

import importlib.util
import urllib.request
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("retake_board_pictures", ROOT / "scripts" / "retake_board_pictures.py")
pictures = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pictures)


def test_example_names():
    assert set(pictures.EXAMPLES) == {"teal-square", "serif-paper"}


@pytest.mark.parametrize("css", pictures.EXAMPLES.values())
def test_server_serves_custom_css(css):
    with pictures.temporary_server(css) as url:
        pictures.request(url, "/api/admin/board", {"board": True})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(url + "/board", timeout=10) as response:
            assert css in response.read().decode("utf-8")


def test_seed_column_counts():
    with pictures.temporary_server() as url:
        pictures.seed(url)
        issues = pictures.request(url, "/api/r/shop-app/list?all=1&limit=0")
        ready = {item["id"] for item in pictures.request(url, "/api/r/shop-app/ready?limit=0")}
        columns = Counter("ready" if item["id"] in ready else item["status"] for item in issues)
        assert columns == {"deferred": 3, "open": 1, "ready": 4, "in_progress": 3, "blocked": 1, "closed": 3}
        assert sum(item["status"] != "closed" and "human" in item.get("labels", []) for item in issues) == 2
        listed = [item["title"] for item in pictures.request(url, "/api/r/shop-app/ready?limit=0")]
        assert listed == ["Checkout redesign", "Pick the payment provider",
                          "Product search returns no results for plurals", "Approve the new checkout copy"]
        assert pictures.request(url, "/api/repos") == [{"name": "shop-app", "prefix": "shop"}]
        working = {item["assignee"] for item in issues if item["status"] == "in_progress"}
        assert working == {"Ada", "Grace", "Linus"}


def test_seed_item_page():
    with pictures.temporary_server() as url:
        pictures.seed(url)
        item_id = pictures.seed_item_page(url)
        item = pictures.request(url, f"/api/r/demo-shop/show?id={item_id}&include_dependents=1")[0]
        assert item["title"] == "Fix the price rounding on the cart page"
        assert item["issue_type"] == "bug"
        assert item["priority"] == 0
        assert item["status"] == "in_progress"
        assert item["assignee"] == "Claude"
        assert {file["name"] for file in item["attachments"]} == {"cart-wrong-price.png", "rounding-trace.md"}
        comments = pictures.request(url, f"/api/r/demo-shop/comments?id={item_id}")
        assert [comment["author"] for comment in comments] == ["Claude", "Claude", "Review agent"]
        assert "Rounding happens twice, in cart.js and in the API." in [comment["text"] for comment in comments]
        parent = next(dep for dep in item["dependencies"] if dep["dependency_type"] == "parent-child")
        assert parent["title"] == "Cart and checkout fixes"
        linked = next(dep for dep in item["dependents"] if dep["dependency_type"] == "blocks")
        assert linked["title"] == "Show prices with two decimals everywhere"
        assert pictures.request(url, "/api/repos") == [
            {"name": "demo-shop", "prefix": "demo-shop"}, {"name": "shop-app", "prefix": "shop"},
        ]


def test_server_cleans_up_on_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(pictures.tempfile, "tempdir", str(tmp_path))
    with pytest.raises(RuntimeError, match="picture failed"):
        with pictures.temporary_server() as url:
            assert not url.endswith(":8790")
            assert list(tmp_path.iterdir())
            raise RuntimeError("picture failed")
    assert not list(tmp_path.iterdir())
