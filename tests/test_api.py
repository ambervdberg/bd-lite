import json
import logging
import os
import threading
from unittest import mock

from helpers import DbCase, ServerCase

from bd_lite.server import board_upgrade, paths, reads, schema, writes
from bd_lite.server.api import Api


class BoardUpgradeApiTest(DbCase):
    def test_upgrade_checks_headers_token_origin_and_host(self):
        api = Api(self.db, token="secret")
        valid = {"Host": "localhost", "X-BD-Lite": "1", "Authorization": "Bearer secret",
                 "Origin": "http://localhost"}
        with mock.patch.object(board_upgrade, "start") as start:
            for change, status in [({"X-BD-Lite": ""}, 403), ({"Authorization": "Bearer wrong"}, 401),
                                   ({"Origin": "https://foreign.test"}, 403), ({"Host": "foreign.test"}, 403)]:
                response = api.handle("POST", "/api/admin/upgrade", {}, {**valid, **change}, b"")
                self.assertEqual(response.status, status)
            start.assert_not_called()

    def test_upgrade_ignores_body_and_works_while_read_only(self):
        self.db.write(lambda conn: writes.set_writable(conn, False))
        with mock.patch.object(board_upgrade, "start", return_value={"started": True, "log": "/fake/log"}) as start:
            response = Api(self.db).handle("POST", "/api/admin/upgrade", {}, {"X-BD-Lite": "1"}, b"not JSON")
        self.assertEqual(response.status, 200)
        self.assertEqual(json.loads(response.body), {"started": True, "log": "/fake/log"})
        start.assert_called_once_with()

    def test_upgrade_refused_during_tracker_switch(self):
        self.db.write(lambda conn: writes.set_setting(conn, writes.TRACKER_SWITCH, "switch"))
        with mock.patch.object(board_upgrade, "start") as start:
            response = Api(self.db).handle("POST", "/api/admin/upgrade", {}, {"X-BD-Lite": "1"}, b"")
        self.assertEqual(response.status, 409)
        self.assertEqual(json.loads(response.body)["error"], "a switch to tracker is in progress")
        start.assert_not_called()

    def test_upgrade_state(self):
        state = {"running": True, "version": "1.0.0", "log": "last line"}
        with mock.patch.object(board_upgrade, "state", return_value=state) as get_state:
            response = Api(self.db).handle("GET", "/api/upgrade", {}, {}, b"")
        self.assertEqual((response.status, json.loads(response.body)), (200, state))
        get_state.assert_called_once_with()


class BlockedTreeDeleteApiTest(DbCase):
    def request(self, method, action, *, query=None, body=None):
        response = Api(self.db).handle(method, f"/api/r/repo/{action}", query or {}, {"X-BD-Lite": "1"},
                                       json.dumps(body).encode() if body is not None else b"")
        return response.status, json.loads(response.body)

    def test_closed_search_parameters_and_bad_integer(self):
        bead = self.create(title="Needle", priority=0, issue_type="bug", labels=["area:UI"])
        self.db.write(lambda c: writes.close(c, "gx", "Claude", [bead], force=True))
        query = {"q": ["needle"], "label": ["ui"], "type": ["bug"], "priority": ["0"], "limit": ["1"]}
        status, found = self.request("GET", "closed-search", query=query)
        self.assertEqual((status, found["total"], [i["id"] for i in found["items"]]), (200, 1, [bead]))
        for name in ("priority", "limit"):
            self.assertEqual(self.request("GET", "closed-search", query={name: ["bad"]}),
                             self.request("GET", "list", query={"limit": ["bad"]}) if name == "limit"
                             else (400, {"error": "invalid number for priority: bad", "exit": 1, "stderr": [], "json": None}))

    def test_search_keeps_comment_and_close_reason_matches_without_total(self):
        commented = self.create()
        reason = self.create()
        self.db.write(lambda c: writes.comment(c, "gx", "Claude", commented, "unique needle"))
        for bead in (commented, reason):
            self.db.write(lambda c: writes.close(c, "gx", "Claude", [bead],
                                                 reason="unique needle" if bead == reason else "Done", force=True))
        with self.db.read() as conn:
            expected = reads.search(conn, "gx", "unique needle")
        status, found = self.request("GET", "search", query={"q": ["unique needle"]})
        self.assertEqual((status, found), (200, expected))
        self.assertIsInstance(found, list)
        self.assertCountEqual([i["id"] for i in found], [commented, reason])
        self.assertTrue(all("dependencies" not in i and "total" not in i for i in found))
        self.assertEqual(self.request("GET", "closed-search", query={"q": ["unique needle"]}),
                         (200, {"items": [], "total": 0}))

    def test_blocked_filters_and_dep_tree_routes(self):
        target = self.create()
        parent = self.create(deps=[target], labels=["team", "ui"])
        child = self.create(parent=parent)
        status, items = self.request("GET", "blocked", query={"parent": [parent], "label": ["team,ui"],
                                                              "label_any": ["ui,other"], "exclude_label": ["skip"]})
        self.assertEqual(status, 200)
        self.assertEqual([(i["id"], i["blocked_by"]) for i in items], [(child, [parent])])
        status, items = self.request("GET", "dep-tree", query={"id": [parent], "direction": ["down"], "max_depth": ["1"]})
        self.assertEqual(status, 200)
        self.assertEqual([i["id"] for i in items], [parent])
        self.assertEqual(self.request("GET", "dep-tree", query={"id": ["gx-absent"]}),
                         self.request("GET", "show", query={"id": ["gx-absent"]}))
        for value in ("0", "-1"):
            status, body = self.request("GET", "dep-tree", query={"id": [parent], "max_depth": [value]})
            self.assertEqual((status, body["error"]), (400, "--max-depth must be >= 1"))

    def test_delete_validates_types_and_preview_obeys_read_only(self):
        target = self.create()
        valid = {"actor": "Claude", "ids": [target], "force": False, "cascade": False, "dry_run": False}
        for changes in ({"actor": 1}, {"ids": target}, {"ids": [1]}, {"force": "false"},
                        {"cascade": 1}, {"dry_run": None}):
            with self.subTest(changes=changes):
                self.assertEqual(self.request("POST", "delete", body={**valid, **changes})[0], 400)
        self.db.write(lambda c: writes.set_writable(c, False))
        self.assertEqual(self.request("POST", "delete", body=valid)[0], 409)
        with self.db.read() as conn:
            self.assertEqual(conn.execute("SELECT id FROM issues").fetchone()[0], target)

    def test_delete_preview_is_unchanged_and_real_delete_uses_one_write(self):
        target = self.create()
        valid = {"actor": "Claude", "ids": [target], "force": False, "cascade": False, "dry_run": False}
        with self.db.read() as conn:
            before = list(conn.iterdump())
        status, preview = self.request("POST", "delete", body=valid)
        self.assertEqual((status, preview["deleted"]), (200, False))
        with self.db.read() as conn:
            self.assertEqual(list(conn.iterdump()), before)
        with mock.patch.object(self.db, "write", wraps=self.db.write) as write:
            status, result = self.request("POST", "delete", body={**valid, "force": True})
        self.assertEqual((status, result["deleted"]), (200, True))
        self.assertEqual(write.call_count, 1)


class ApiTest(ServerCase):
    def make(self, title="A task", **spec):
        status, body = self.call("POST", "/api/r/repo/create", {"actor": "Claude", "owner": "g@example.com",
                                                               "issues": [{"title": title, **spec}]})
        self.assertEqual(status, 200, body)
        return body[0]["id"]

    def test_health(self):
        status, body = self.call("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual((body["ok"], body["writable"], body["schema"]), (True, True, schema.SCHEMA_VERSION))
        self.assertEqual(body["home"], str(paths.server_home().resolve()))

    def test_post_without_header_is_403(self):
        status, body = self.call("POST", "/api/r/repo/create", {"actor": "x", "issues": [{"title": "t"}]}, header=False)
        self.assertEqual(status, 403)
        self.assertEqual(body["error"], "missing X-BD-Lite header")

    def test_write_while_read_only_is_409_and_admin_still_works(self):
        self.db.write(lambda c: writes.set_writable(c, False))
        status, body = self.call("POST", "/api/r/repo/create", {"actor": "x", "issues": [{"title": "t"}]})
        self.assertEqual(status, 409)
        self.assertEqual(body["error"], "tracker is read-only (a switch is running or writes are off), retry later. With no switch running, run: bd-lite writable on")
        status, body = self.call("POST", "/api/admin/writable", {"writable": True})
        self.assertEqual((status, body), (200, {"writable": True}))

    def test_unknown_repo_is_404_with_the_client_message(self):
        status, body = self.call("GET", "/api/r/nope/list")
        self.assertEqual((status, body["error"], body["exit"]), (404, "not in a bd-lite repo", 1))
        self.assertEqual(body["stderr"], ["not in a bd-lite repo"])

    def test_create_then_list_then_show(self):
        bead = self.make(labels=["area:ui"])
        status, items = self.call("GET", "/api/r/repo/list?label=area:ui&limit=0")
        self.assertEqual((status, [i["id"] for i in items]), (200, [bead]))
        status, shown = self.call("GET", f"/api/r/repo/show?id={bead}&include_dependents=1")
        self.assertEqual(shown[0]["title"], "A task")
        self.assertEqual(self.call("GET", f"/api/r/repo/deps?id={bead}&direction=up"), (200, []))

    def test_second_parent_is_a_400_that_leaves_the_board_writable(self):
        child, first, second = self.make("Child"), self.make("First"), self.make("Second")
        edge = {"actor": "Claude", "op": "add", "issue": child, "type": "parent-child"}
        self.assertEqual(self.call("POST", "/api/r/repo/dep", {**edge, "depends_on": first})[0], 200)
        status, body = self.call("POST", "/api/r/repo/dep", {**edge, "depends_on": second})
        # A 409 would mean read only to the board, so this refusal is a 400.
        self.assertEqual((status, body["error"]), (400, f"{child} already has parent {first}: remove it first"))

    def test_show_missing_carries_bd_json_and_stderr(self):
        status, body = self.call("GET", "/api/r/repo/show?id=gx-zzz")
        self.assertEqual(status, 404)
        self.assertEqual(body["json"]["error"], "no issues found matching the provided IDs")
        self.assertEqual(body["stderr"], ["Issue gx-zzz not found", "Hint: this ID may have never existed, or may reference a deleted/purged record with no trace left in the live database — try 'bd history gx-zzz'"])

    def test_update_partial_failure_is_an_error_with_the_successes(self):
        bead = self.make()
        status, body = self.call("POST", "/api/r/repo/update", {"actor": "Claude", "ids": [bead, "gx-zzz"], "set": {"priority": 1}})
        self.assertEqual(status, 400)
        self.assertEqual(body["exit"], 1)
        self.assertEqual(body["json"]["updated"][0]["id"], bead)
        self.assertEqual(body["stderr"][1], "Error: 1 of 2 issues failed to update")

    def test_bad_json_body_is_400(self):
        status, body = self.call("POST", "/api/r/repo/create", b"{not json")
        self.assertEqual(status, 400)
        self.assertIn("bad request", body["error"])

    def test_a_missing_field_names_the_field(self):
        status, body = self.call("POST", "/api/r/repo/create", {"issues": [{"title": "t"}]})
        self.assertEqual((status, body["error"]), (400, "bad request: missing field: actor"))

    def test_bad_request_logs_a_traceback_at_warning(self):
        with self.assertLogs("bd_lite.server", level=logging.WARNING) as logged:
            status, _ = self.call("POST", "/api/r/repo/create", b"{not json")
        self.assertEqual(status, 400)
        self.assertIn("bad request: POST /api/r/repo/create", logged.records[0].getMessage())
        self.assertIsNotNone(logged.records[0].exc_info)

    def test_wrong_body_shape_is_400(self):
        status, _ = self.call("POST", "/api/r/repo/create", {"actor": "x", "issues": "x"})
        self.assertEqual(status, 400)

    def test_create_labels_and_deps_must_be_lists_of_strings(self):
        for field in ("labels", "deps"):
            for bad in ("area:ui", [1], {"a": "b"}):
                status, body = self.call("POST", "/api/r/repo/create", {"actor": "x", "issues": [{"title": "t", field: bad}]})
                self.assertEqual(status, 400, (field, bad))
                self.assertIn(field, body["error"])
        self.assertEqual(self.call("GET", "/api/r/repo/list")[1], [])

    def test_undefer_opens_a_deferred_issue(self):
        bead = self.make()
        body = {"actor": "Claude", "ids": [bead]}
        self.assertEqual(self.call("POST", "/api/r/repo/defer",
                                   {**body, "until": "2099-01-01T00:00:00Z"})[0], 200)
        self.assertEqual(self.call("POST", "/api/r/repo/undefer", body),
                         (200, {"undeferred": [{"id": bead, "title": "A task"}]}))
        status, shown = self.call("GET", f"/api/r/repo/show?id={bead}")
        self.assertEqual((status, shown[0]["status"], shown[0].get("defer_until", "")), (200, "open", ""))

    def test_defer_until_must_be_a_utc_timestamp(self):
        bead = self.make()
        for bad in ("2030-01-01", "2030-01-01T00:00:00", "2030-01-01 00:00:00Z", "tomorrow"):
            status, body = self.call("POST", "/api/r/repo/defer", {"actor": "x", "ids": [bead], "until": bad})
            self.assertEqual(status, 400, bad)
            self.assertIn("until", body["error"])
        status, _ = self.call("POST", "/api/r/repo/defer", {"actor": "x", "ids": [bead], "until": "2030-01-01T00:00:00Z"})
        self.assertEqual(status, 200)
        status, _ = self.call("POST", "/api/r/repo/defer", {"actor": "x", "ids": [bead]})
        self.assertEqual(status, 200)

    def test_export_is_jsonl_text_and_import_reads_it(self):
        description = "one\u2028two\u2029three"
        bead = self.make(description=description)
        self.make("Another bead")
        status, text = self.call("GET", "/api/r/repo/export?all=1")
        self.assertEqual(status, 200)
        self.assertIn(description, text)
        records = [json.loads(line) for line in text.split("\n") if line]
        self.assertEqual([r["_type"] for r in records], ["issue", "issue"])
        for newline in ("\n", "\r\n"):
            with self.subTest(newline=newline):
                status, result = self.call("POST", "/api/r/repo/update",
                                           {"actor": "Claude", "ids": [bead], "set": {"description": ""}})
                self.assertEqual(status, 200, result)
                status, counts = self.call("POST", "/api/r/repo/import", text.replace("\n", newline).encode("utf-8"))
                self.assertEqual((status, counts), (200, {"issues": 2, "memories": 0}))
                _, shown = self.call("GET", f"/api/r/repo/show?id={bead}")
                self.assertEqual(shown[0]["description"], description)
        status, _ = self.call("POST", "/api/r/repo/import", (text + '{"id":\n').encode("utf-8"))
        self.assertEqual(status, 400)

    def test_events_and_changes(self):
        bead = self.make()
        status, journal = self.call("GET", "/api/r/repo/events?since=0")
        self.assertEqual([e["op"] for e in journal], ["create"])
        status, changed = self.call("GET", "/api/changes?since=0")
        self.assertEqual([i["id"] for i in changed["issues"]], [bead])

    def test_changes_leave_out_signals_unless_asked(self):
        work = self.make()
        signal = self.make("A signal", issue_type="signal", ephemeral=True)
        _, plain = self.call("GET", "/api/changes?since=0")
        _, asked = self.call("GET", "/api/changes?since=0&include_ephemeral=1")
        self.assertEqual([i["id"] for i in plain["issues"]], [work])
        self.assertEqual(sorted(i["id"] for i in asked["issues"]), sorted([work, signal]))

    def test_events_filter_by_issue(self):
        first, second = self.make("One"), self.make("Two")
        _, only = self.call("GET", f"/api/r/repo/events?since=0&issue={first}")
        _, everything = self.call("GET", "/api/r/repo/events?since=0")
        self.assertEqual([e["issue_id"] for e in only], [first])
        self.assertEqual(sorted(e["issue_id"] for e in everything), sorted([first, second]))

    def test_admin_add_repo_and_replace(self):
        status, body = self.call("POST", "/api/admin/repos", {"name": "other", "prefix": "ot"})
        self.assertEqual((status, body), (200, {"name": "other", "prefix": "ot"}))
        self.call("POST", "/api/admin/writable", {"writable": False})
        line = json.dumps({"_type": "issue", "id": "ot-abc", "title": "T", "status": "open", "priority": 2,
                           "issue_type": "task", "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z"})
        status, counts = self.call("POST", "/api/admin/replace-repo", {"name": "other", "prefix": "ot",
                                                                       "issues_jsonl": line, "events_jsonl": ""})
        self.assertEqual((status, counts), (200, {"issues": 1, "memories": 0, "events": 0}))

    def test_re_registering_a_repo_cannot_change_its_prefix(self):
        bead = self.make()
        mapping = {"name": "repo", "prefix": "gx"}
        self.assertEqual(self.call("POST", "/api/admin/repos", mapping), (200, mapping))
        status, _ = self.call("POST", "/api/admin/repos", {**mapping, "prefix": "other"})
        self.assertEqual(status, 409)

        self.assertEqual(self.call("GET", "/api/repos"), (200, [mapping]))
        for endpoint in ("list?all=1", f"show?id={bead}"):
            status, issues = self.call("GET", f"/api/r/repo/{endpoint}")
            assert isinstance(issues, list)
            self.assertEqual((status, [issue["id"] for issue in issues]), (200, [bead]))
        status, text = self.call("GET", "/api/r/repo/export?all=1")
        assert isinstance(text, str)
        self.assertEqual((status, [json.loads(line)["id"] for line in text.splitlines()]), (200, [bead]))

    def test_replace_repo_while_writable_is_409(self):
        status, body = self.call("POST", "/api/admin/replace-repo", {"name": "repo", "prefix": "gx", "issues_jsonl": "",
                                                                     "events_jsonl": ""})
        self.assertEqual((status, body["error"]), (409, "replace-repo needs writes off: run bd-lite writable off first"))

    def replace_repos_body(self, second_issues):
        line = json.dumps({"_type": "issue", "id": "ot-abc", "title": "T", "status": "open", "priority": 2,
                           "issue_type": "task", "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z"})
        return {"repos": [{"name": "other", "prefix": "ot", "issues_jsonl": line, "events_jsonl": ""},
                          {"name": "third", "prefix": "th", "issues_jsonl": second_issues, "events_jsonl": ""}]}

    def test_replace_repos_lands_every_repo(self):
        self.call("POST", "/api/admin/writable", {"writable": False})
        status, body = self.call("POST", "/api/admin/replace-repos", self.replace_repos_body(""))
        self.assertEqual(status, 200)
        self.assertEqual({"other": {"issues": 1, "memories": 0, "events": 0}, "third": {"issues": 0, "memories": 0, "events": 0}},
                         body["repos"])

    def test_replace_preserves_unicode_separators_in_issues_and_events(self):
        description = "one\u2028two\u2029three"
        self.call("POST", "/api/admin/writable", {"writable": False})
        for bulk, name, prefix in ((False, "single", "si"), (True, "bulk", "bu")):
            with self.subTest(repo=name):
                bead = f"{prefix}-one"
                issue = {"id": bead, "title": "Unicode", "description": description}
                event = {"seq": 1, "op": "create", "issue_id": bead, "issue": issue}
                repo = {"name": name, "prefix": prefix, "issues_jsonl": json.dumps(issue, ensure_ascii=False) + "\r\n",
                        "events_jsonl": json.dumps(event, ensure_ascii=False) + "\r\n"}
                route = "replace-repos" if bulk else "replace-repo"
                status, body = self.call("POST", f"/api/admin/{route}", {"repos": [repo]} if bulk else repo)
                self.assertEqual(status, 200, body)
                _, shown = self.call("GET", f"/api/r/{name}/show?id={bead}")
                _, journal = self.call("GET", f"/api/r/{name}/events")
                self.assertEqual(shown[0]["description"], description)
                self.assertEqual(journal[0]["issue"]["description"], description)

    def test_replace_repos_with_a_bad_line_in_the_second_repo_changes_nothing(self):
        self.call("POST", "/api/admin/writable", {"writable": False})
        status, _ = self.call("POST", "/api/admin/replace-repos", self.replace_repos_body("not json"))
        self.assertGreaterEqual(status, 400)
        _, repos = self.call("GET", "/api/repos")
        self.assertEqual(["repo"], [r["name"] for r in repos])

    def test_replace_repos_while_writable_is_409(self):
        status, body = self.call("POST", "/api/admin/replace-repos", self.replace_repos_body(""))
        self.assertEqual((status, body["error"]), (409, "replace-repos needs writes off: run bd-lite writable off first"))

    def test_unknown_host_is_403_and_known_hosts_pass(self):
        api = self.server.api
        self.assertEqual(api.handle("GET", "/api/health", {}, {"Host": "evil.example:8790"}, b"").status, 403)
        self.assertEqual(api.handle("GET", "/api/health", {}, {"Host": "[::1]:8790"}, b"").status, 200)
        with mock.patch.dict(os.environ, {"BD_LITE_ALLOWED_HOSTS": "box.tail1.ts.net"}):
            self.assertEqual(api.handle("GET", "/api/health", {}, {"Host": "box.tail1.ts.net:2443"}, b"").status, 200)

    def test_claim_race_over_http(self):
        bead = self.make()
        results: list[tuple[int, object]] = []
        lock = threading.Lock()

        def claim(actor):
            outcome = self.call("POST", "/api/r/repo/update", {"actor": actor, "ids": [bead], "claim": True})
            with lock:
                results.append(outcome)

        threads = [threading.Thread(target=claim, args=(f"agent-{n}",)) for n in range(10)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(status for status, _ in results), [200] + [400] * 9)
        losers = [body for status, body in results if status == 400]
        self.assertTrue(all(b["exit"] == 1 and "already claimed by" in b["stderr"][0] for b in losers))
        self.assertFalse(any("locked" in json.dumps(b) for _, b in results))
