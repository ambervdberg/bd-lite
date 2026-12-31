import socket
import sys
import threading
import unittest
from unittest import mock

from bd_lite.server.serve import make_server
from bd_lite.server import serve, writes

from helpers import DbCase


class AcceptQueueTest(DbCase):
    def test_main_applies_startup_before_serving(self):
        self.db.write(lambda c: writes.set_board_on(c, False))
        self.db.write(lambda c: writes.set_board_startup(c, True))

        def make(db, *args):
            with db.read() as conn:
                self.assertTrue(writes.is_board_on(conn))
            return mock.MagicMock()
        with mock.patch.object(serve, "Db", return_value=self.db), \
                mock.patch.object(serve, "make_server", side_effect=make) as server, \
                mock.patch.object(serve.update_check, "start") as update_start, \
                mock.patch.object(serve.run_log, "redirect_output"), \
                mock.patch.object(serve.auth, "read_token", return_value=""):
            serve.main(["serve", "--port", "0"])
        server.assert_called_once()
        update_start.assert_called_once_with(self.db)

    def test_second_live_server_on_same_port_fails(self):
        """A live listener keeps exclusive use of its port on every platform."""
        server = make_server(self.db, "127.0.0.1", 0)
        self.addCleanup(server.server_close)
        port = server.server_address[1]
        with self.assertRaises(OSError):
            second = make_server(self.db, "127.0.0.1", port)
            self.addCleanup(second.server_close)

    @unittest.skipUnless(sys.platform in ("linux", "darwin"), "TIME_WAIT reuse requires Linux or macOS")
    def test_restart_with_connections_in_time_wait(self):
        """A closed listener can restart while its old connection sits in TIME_WAIT."""
        server = make_server(self.db, "127.0.0.1", 0)
        self.addCleanup(server.server_close)
        port = server.server_address[1]
        server.timeout = 3
        thread = threading.Thread(target=server.handle_request)
        thread.start()
        self.addCleanup(thread.join, 5)
        client = socket.create_connection(server.server_address, timeout=3)
        self.addCleanup(client.close)
        client.sendall(b"GET /api/health HTTP/1.0\r\n\r\n")
        while client.recv(4096):
            pass
        thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        server.server_close()
        restarted = make_server(self.db, "127.0.0.1", port)
        self.addCleanup(restarted.server_close)

    def test_a_burst_of_connects_waits_in_the_queue(self):
        # tailscale serve opens one backend connection per HTTP/2 stream, so the board's 24 list reads arrive at
        # once. A queue of 5 (the Python default) made Windows reset the rest, which the phone saw as empty 502s.
        server = make_server(self.db, "127.0.0.1", 0)
        self.addCleanup(server.server_close)
        sockets = []
        self.addCleanup(lambda: [s.close() for s in sockets])
        # Nothing accepts here, so each connect has to sit in the listen queue.
        for _ in range(40):
            sockets.append(socket.create_connection(server.server_address, timeout=3))
