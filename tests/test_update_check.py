import io
import json
from concurrent.futures import ThreadPoolExecutor
from unittest import mock
from urllib.error import HTTPError, URLError

import pytest
from helpers import TempHomeCase

from bd_lite.server import update_check, writes
from bd_lite.server.db import Db


@pytest.mark.parametrize(("releases", "expected"), [
    ({"1.9": [{"yanked": False}], "1.10": [{"yanked": False}],
      "2.0rc1": [{"yanked": False}], "3.0.dev1": [{"yanked": False}],
      "4.0.post1": [{"yanked": False}], "5.0": [{"yanked": True}], "6.0": []}, "1.10"),
    ({"2.0": [{"yanked": True}, {"yanked": False}], "3.0": [{"yanked": True}]}, "2.0"),
    ({"1.0": [{"yanked": True}], "2.0rc1": [{"yanked": False}]}, None),
    ({}, None),
])
def test_fetch_filters_releases(releases, expected):
    with mock.patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps({"releases": releases}).encode())) as opened:
        assert update_check.fetch_newest(timeout=2) == expected
    opened.assert_called_once_with("https://pypi.org/pypi/bd-lite/json", timeout=2)


@pytest.mark.parametrize("error", [URLError("offline"), TimeoutError(),
                                  HTTPError("https://pypi.org/pypi/bd-lite/json", 404, "missing", {}, None)])
def test_fetch_errors_are_silent(error):
    with mock.patch("urllib.request.urlopen", side_effect=error):
        assert update_check.fetch_newest() is None


@pytest.mark.parametrize("body", [b"not json", b"{}", b"null", b'{"releases": []}'])
def test_fetch_bad_json_is_silent(body):
    with mock.patch("urllib.request.urlopen", return_value=io.BytesIO(body)):
        assert update_check.fetch_newest() is None


@pytest.mark.parametrize(("candidate", "current", "expected"), [
    ("1.10.0", "1.9.0", True), ("1.0.0", "1.0.0", False), ("0.9.0", "1.0.0", False),
    ("1.0.0", "0.9.0.dev3+g123", True), ("0.9.0", "0.9.0.dev3+g123", False),
    ("1.0rc1", "0.9.0", False), ("", "0.9.0", False),
])
def test_is_newer(candidate, current, expected):
    assert update_check.is_newer(candidate, current) is expected


@pytest.mark.parametrize(("direct_url", "expected"), [
    ('{"dir_info": {"editable": true}}', True), ('{"dir_info": {"editable": false}}', False),
    ('{}', False), (None, False), ("bad json", False),
])
def test_editable_detection(direct_url, expected):
    with mock.patch("importlib.metadata.distribution") as distribution:
        distribution.return_value.read_text.return_value = direct_url
        update_check.is_editable.cache_clear()
        assert update_check.is_editable() is expected
    distribution.assert_called_once_with("bd-lite")
    distribution.return_value.read_text.assert_called_once_with("direct_url.json")


def test_editable_detection_failure():
    with mock.patch("importlib.metadata.distribution", side_effect=RuntimeError("missing")):
        update_check.is_editable.cache_clear()
        assert update_check.is_editable() is False


def test_start_uses_a_daemon_and_retries_hourly_after_an_exception():
    db = mock.Mock()
    with mock.patch.object(update_check.threading, "Thread") as thread:
        update_check.start(db)
    assert thread.call_args.kwargs["daemon"] is True
    thread.return_value.start.assert_called_once_with()
    with mock.patch.object(update_check, "check_once", side_effect=[RuntimeError("failed"), None]) as check, \
            mock.patch.object(update_check.time, "sleep", side_effect=[None, KeyboardInterrupt]) as sleep, \
            mock.patch.object(update_check.log, "exception") as log:
        with pytest.raises(KeyboardInterrupt):
            thread.call_args.kwargs["target"]()
    assert check.call_args_list == [mock.call(db), mock.call(db)]
    assert sleep.call_args_list == [mock.call(3600), mock.call(3600)]
    log.assert_called_once_with("bd-lite update check failed")


class UpdateCheckTest(TempHomeCase):
    def set_setting(self, key, value):
        self.db.write(lambda conn: writes.set_setting(conn, key, value))

    def setting(self, key):
        with self.db.read() as conn:
            return writes.get_setting(conn, key)

    def setUp(self):
        super().setUp()
        self.db = Db(self.tmp / "tracker.db")
        self.addCleanup(lambda: self.db.close())
        self.set_setting("update_check", "1")

    def test_daily_check_survives_a_restart_and_records_time_before_fetch(self):
        def fetched():
            self.assertEqual(self.setting("update_check_at"), "100.0")
            return "1.1.0"

        fetch = mock.Mock(side_effect=fetched)
        update_check.check_once(self.db, fetch=fetch, now=lambda: 100.0)
        self.assertEqual(self.setting("update_newest"), "1.1.0")
        self.db.close()
        self.db = Db(self.db.path)
        update_check.check_once(self.db, fetch=fetch, now=lambda: 86499.0)
        fetch.assert_called_once_with()
        fetch.side_effect = None
        fetch.return_value = "1.2.0"
        update_check.check_once(self.db, fetch=fetch, now=lambda: 86500.0)
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(self.setting("update_newest"), "1.2.0")

    def test_failed_fetch_records_time_and_keeps_previous_result(self):
        self.set_setting("update_newest", "1.1.0")
        fetch = mock.Mock(return_value=None)
        update_check.check_once(self.db, fetch=fetch, now=lambda: 100.0)
        update_check.check_once(self.db, fetch=fetch, now=lambda: 101.0)
        fetch.assert_called_once_with()
        self.assertEqual(self.setting("update_check_at"), "100.0")
        self.assertEqual(self.setting("update_newest"), "1.1.0")

    def test_concurrent_checks_fetch_once(self):
        fetch = mock.Mock(return_value="1.1.0")
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda _: update_check.check_once(self.db, fetch=fetch, now=lambda: 100.0), range(2)))
        fetch.assert_called_once_with()

    def test_off_skips_fetch_and_timestamp(self):
        self.set_setting("update_check", "0")
        fetch = mock.Mock()
        update_check.check_once(self.db, fetch=fetch)
        fetch.assert_not_called()
        self.assertEqual(self.setting("update_check_at"), "")

    def test_missing_setting_defaults_to_off_only_for_editable(self):
        self.db.write(lambda conn: conn.execute("DELETE FROM settings WHERE key = 'update_check'"))
        for editable in (True, False):
            with self.subTest(editable=editable), mock.patch.object(update_check, "is_editable", return_value=editable):
                fetch = mock.Mock(return_value=None)
                update_check.check_once(self.db, fetch=fetch)
                self.assertEqual(fetch.call_count, 0 if editable else 1)

    def test_dev_build_sees_only_a_higher_release_as_new(self):
        with mock.patch.object(update_check, "VERSION", "1.1.0+gabc1234"):
            for version, expected in [("1.1.0", None), ("1.0.9", None), ("1.1.1", "1.1.1"), ("1.2.0", "1.2.0")]:
                with self.subTest(version=version):
                    self.set_setting("update_newest", version)
                    self.set_setting("update_check", "1")
                    with self.db.read() as conn:
                        self.assertEqual(update_check.new_version(conn), expected)

    def test_new_version_only_when_on_and_newer(self):
        with mock.patch.object(update_check, "VERSION", "1.0.0"):
            for version, on, expected in [("1.1.0", "1", "1.1.0"), ("1.0.0", "1", None),
                                          ("0.9.0", "1", None), ("1.1.0", "0", None), ("", "1", None)]:
                with self.subTest(version=version, on=on):
                    self.set_setting("update_newest", version)
                    self.set_setting("update_check", on)
                    with self.db.read() as conn:
                        self.assertEqual(update_check.new_version(conn), expected)
