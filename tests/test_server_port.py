"""The server port comes from this user's config.json, so two users on one machine do not share 8790."""

import json
from unittest import mock

from helpers import TempHomeCase

from bd_lite import services
from bd_lite.client import settings
from bd_lite.server import backup


class ServerPortTest(TempHomeCase):
    def save_url(self, url):
        settings.config_home().mkdir(parents=True, exist_ok=True)
        (settings.config_home() / "config.json").write_text(json.dumps({"server_url": url}), encoding="utf-8")

    def test_port_of_reads_the_port_and_falls_back_to_8790(self):
        self.assertEqual(8793, settings.port_of("http://127.0.0.1:8793"))
        self.assertEqual(8790, settings.port_of("http://mini"))

    def test_no_config_means_8790(self):
        self.assertEqual(8790, settings.server_port())

    def test_saved_port_drives_the_server_port(self):
        self.save_url("http://127.0.0.1:8793")
        self.assertEqual(8793, settings.server_port())

    def test_services_check_the_saved_port(self):
        self.save_url("http://127.0.0.1:8793")
        self.assertEqual("http://127.0.0.1:8793/api/health", services.health_url())

    def test_backup_asks_the_saved_port(self):
        self.save_url("http://127.0.0.1:8793")
        api = mock.Mock()
        api.post.return_value = {"folder": str(self.tmp / "snap")}
        with mock.patch.object(backup, "Api", return_value=api) as make_api:
            backup.snapshot_from_server("2026-10-26")
        make_api.assert_called_once_with("http://127.0.0.1:8793", "")
