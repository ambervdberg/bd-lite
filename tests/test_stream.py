"""Board commit notifications over a real HTTP connection and at the transaction boundary."""

import http.client
import json
import sqlite3
import threading
import time
from unittest import mock

from bd_lite.server import auth
from bd_lite.server.errors import BdError
from bd_lite.server.serve import make_server
from bd_lite.server.stream import MAX_STREAMS
from helpers import DbCase


class StreamServerTest(DbCase):
    def setUp(self):
        super().setUp()
        self.server = make_server(self.db, "127.0.0.1", 0, "secret")
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)

    def stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)

    def request(self, method="GET", path="/api/stream", body=None, headers=None):
        client = http.client.HTTPConnection(*self.server.server_address, timeout=0.8)
        self.addCleanup(client.close)
        client.request(method, path, body=body, headers=headers if headers is not None else
                       {"Authorization": "Bearer secret"})
        response = client.getresponse()
        self.addCleanup(response.close)
        return response

    def read_event(self, response):
        self.assertEqual(response.readline(), b"event: change\n")
        line = response.readline()
        self.assertTrue(line.startswith(b"data: "))
        self.assertEqual(response.readline(), b"\n")
        return json.loads(line.removeprefix(b"data: "))

    def test_first_event_has_current_seq_and_stream_headers(self):
        self.create(title="Before the stream")
        with self.db.read() as conn:
            seq = conn.execute("SELECT MAX(seq) FROM events").fetchone()[0]
        response = self.request()
        self.assertEqual(response.status, 200)
        self.assertEqual(response.getheader("Content-Type"), "text/event-stream")
        self.assertEqual(response.getheader("Cache-Control"), "no-store")
        self.assertEqual(response.getheader("X-Accel-Buffering"), "no")
        self.assertIsNone(response.getheader("Content-Length"))
        self.assertEqual(self.read_event(response), {"seq": seq})

    def test_api_commit_arrives_within_one_second(self):
        response = self.request()
        before = self.read_event(response)["seq"]
        started = time.monotonic()
        answer = self.request("POST", "/api/r/repo/create",
                              json.dumps({"actor": "test", "issues": [{"title": "Live update"}]}),
                              {"Authorization": "Bearer secret", "X-BD-Lite": "1"})
        self.assertEqual(answer.status, 200, answer.read())
        self.assertGreater(self.read_event(response)["seq"], before)
        self.assertLess(time.monotonic() - started, 1)

    def test_token_header_and_board_cookie_and_host_checks_apply(self):
        for headers in ({}, {"Authorization": "Bearer wrong"}, {"Cookie": "bd_lite_token=wrong"}):
            with self.subTest(headers=headers):
                response = self.request(headers=headers)
                self.assertEqual(response.status, 401)
                self.assertIn("error", json.loads(response.read()))
        for headers in ({"Cookie": auth.cookie_header("secret")}, {"Authorization": "Bearer secret"}):
            with self.subTest(headers=headers):
                response = self.request(headers=headers)
                self.assertEqual(response.status, 200)
                self.read_event(response)
        response = self.request(headers={"Host": "hostile.example", "Authorization": "Bearer secret"})
        self.assertEqual(response.status, 403)

    def test_no_token_configured_allows_stream(self):
        self.server.api.token = ""
        response = self.request(headers={})
        self.assertEqual(response.status, 200)
        self.read_event(response)

    def test_ninth_stream_is_refused_and_disconnected_client_frees_slot(self):
        self.db.notifier.ping_seconds = 0.02
        responses = [self.request() for _ in range(MAX_STREAMS)]
        for response in responses:
            self.assertEqual(response.status, 200)
            self.read_event(response)
        refused = self.request()
        self.assertEqual(refused.status, 503)
        self.assertIn("error", json.loads(refused.read()))
        responses[0].close()
        with self.db.notifier.condition:
            freed = self.db.notifier.condition.wait_for(lambda: self.db.notifier._streams < MAX_STREAMS, timeout=1)
        self.assertTrue(freed)
        replacement = self.request()
        self.assertEqual(replacement.status, 200)
        self.read_event(replacement)

    def test_shutdown_ends_open_stream_promptly(self):
        response = self.request()
        self.read_event(response)
        started = time.monotonic()
        self.stop_server()
        self.assertEqual(response.read(), b"")
        self.assertLess(time.monotonic() - started, 2)
        self.assertFalse(self.thread.is_alive())
        self.assertTrue(self.server.daemon_threads)


class NotifierTest(DbCase):
    def open_stream(self):
        stream = self.db.notifier.open(self.db)
        self.addCleanup(stream.close)
        return stream

    def test_ping_waits_for_the_interval(self):
        self.db.notifier.ping_seconds = 0.05
        stream = self.open_stream()
        next(stream)
        started = time.monotonic()
        self.assertEqual(next(stream), b": ping\n\n")
        self.assertGreaterEqual(time.monotonic() - started, 0.04)
        self.assertLess(time.monotonic() - started, 1)

    def test_settings_commit_notifies_even_when_seq_does_not_change(self):
        stream = self.open_stream()
        first = next(stream)
        self.db.write(lambda conn: conn.execute("UPDATE settings SET value='other' WHERE key='board_actor'"))
        self.assertEqual(next(stream), first)

    def test_multiple_commits_can_fold_into_one_event(self):
        self.db.notifier.ping_seconds = 0.01
        stream = self.open_stream()
        next(stream)
        self.create(title="First")
        self.create(title="Second")
        with self.db.read() as conn:
            seq = conn.execute("SELECT MAX(seq) FROM events").fetchone()[0]
        self.assertEqual(next(stream), f'event: change\ndata: {{"seq": {seq}}}\n\n'.encode())
        self.assertEqual(next(stream), b": ping\n\n")

    def test_rollback_sends_no_notification(self):
        self.db.notifier.ping_seconds = 0.01
        stream = self.open_stream()
        next(stream)

        def fail(conn):
            conn.execute("UPDATE settings SET value='other' WHERE key='board_actor'")
            raise RuntimeError("write failed")

        with mock.patch.object(self.db.notifier, "committed", wraps=self.db.notifier.committed) as committed:
            with self.assertRaises(RuntimeError):
                self.db.write(fail)
            committed.assert_not_called()
        self.assertEqual(next(stream), b": ping\n\n")

    def test_failed_commit_sends_no_notification(self):
        writer = self.db._writer
        failing = mock.Mock(wraps=writer)

        def execute(sql, *args):
            if sql == "COMMIT":
                raise sqlite3.OperationalError("commit failed")
            return writer.execute(sql, *args)

        failing.execute.side_effect = execute
        with mock.patch.object(self.db, "_writer", failing), mock.patch.object(self.db.notifier, "committed") as committed:
            with self.assertRaises(sqlite3.OperationalError):
                self.db.write(lambda conn: conn.execute("UPDATE settings SET value='other' WHERE key='board_actor'"))
            committed.assert_not_called()

    def test_parallel_opens_obey_cap_and_early_close_is_idempotent(self):
        barrier = threading.Barrier(16)
        streams, errors = [], []

        def open_one():
            barrier.wait()
            try:
                streams.append(self.open_stream())
            except BdError as error:
                errors.append(error)

        threads = [threading.Thread(target=open_one) for _ in range(16)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(2)
            self.assertFalse(thread.is_alive())
        self.assertEqual(len(streams), MAX_STREAMS)
        self.assertEqual([error.status for error in errors], [503] * 8)
        streams[0].close()
        streams[0].close()
        self.open_stream()
        with self.assertRaises(BdError):
            self.open_stream()

    def test_close_wakes_a_waiting_iterator(self):
        stream = self.open_stream()
        next(stream)
        result = []
        thread = threading.Thread(target=lambda: result.append(next(stream, None)), daemon=True)
        thread.start()
        self.db.notifier.close()
        thread.join(1)
        self.assertFalse(thread.is_alive())
        self.assertEqual(result, [None])
