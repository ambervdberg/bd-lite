"""Check picture sample data without a browser."""

import importlib.util
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("retake_board_pictures", ROOT / "scripts" / "retake_board_pictures.py")
pictures = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pictures)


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


def test_server_cleans_up_on_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(pictures.tempfile, "tempdir", str(tmp_path))
    with pytest.raises(RuntimeError, match="picture failed"):
        with pictures.temporary_server() as url:
            assert not url.endswith(":8790")
            assert list(tmp_path.iterdir())
            raise RuntimeError("picture failed")
    assert not list(tmp_path.iterdir())
