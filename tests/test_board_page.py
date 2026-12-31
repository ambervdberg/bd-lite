"""Page script tests of the board: what the page draws and what it sends, run in jsdom (tests/page_script.py)."""

import re

from bd_lite.server import board
from page_script import PageScriptCase, run_page

ORIGIN = "http://127.0.0.1:8765"


def page() -> str:
    # jsdom has no window scrolling, so tests can replace this stub to observe calls.
    return board.render([ORIGIN]).replace("<script>", "<script>window.scrollTo = () => {};</script><script>", 1)


def issue(bead_id: str, title: str, status: str = "open", priority: int = 2, **extra) -> dict:
    item = {"id": bead_id, "title": title, "status": status, "priority": priority, "issue_type": "task",
            "created_at": "2026-10-10T09:00:00Z", "updated_at": "2026-10-10T09:00:00Z"}
    item.update(extra)
    return item


# The harness clock is 2026-10-14 12:00 UTC, so dm-c3 closed within the last 7 days and dm-d4 did not.
ISSUES = [
    issue("dm-a1", "Open task", labels=["ui"], description="Body text"),
    issue("dm-b2", "Working", status="in_progress", priority=1, assignee="Claude"),
    issue("dm-c3", "Fresh close", status="closed", closed_at="2026-10-13T08:00:00Z"),
    issue("dm-d4", "Old close", status="closed", closed_at="2026-09-01T08:00:00Z"),
    issue("dm-e5", "A signal", issue_type="signal", ephemeral=True),
    issue("dm-f6", "Parked", status="deferred", labels=["idea"]),
]


def routes(issues: list | None = None, writable: bool = True, seq: int = 7) -> dict:
    return {
        "/api/repos": {"body": [{"name": "demo", "prefix": "dm"}]},
        "/api/settings": {"body": {"writable": writable, "board_actor": "board", "seq": seq}},
        "/api/r/demo/list": {"body": ISSUES if issues is None else issues},
        "/api/r/demo/ready": {"body": []},
        "/api/r/demo/closed-search": {"body": {"items": [], "total": 0}},
        "/api/changes": {"body": {"seq": seq, "issues": []}},
    }


COLUMNS = r"""
const columns = {};
for (const column of document.querySelectorAll('.col')) {
  columns[column.dataset.status] = [...column.querySelectorAll('.card')].map(card => card.dataset.id);
}
"""

CARD = r"""
const card = id => [...document.querySelectorAll('.card')].find(element => element.dataset.id === id);
"""


class BoardUpgradeTest(PageScriptCase):
    def upgrade_routes(self):
        answers = routes()
        answers["/api/settings"]["body"].update(new_version="1.1.0", version="1.0.0")
        answers["/api/admin/upgrade"] = {"body": {"started": True, "log": "~/.bd-lite/server/logs/upgrade.log"}}
        answers["/api/upgrade"] = {"body": {"running": True, "version": "1.0.0", "log": ""}}
        return answers

    def test_click_posts_and_busy_state_survives_poll(self):
        result = run_page(page(), """
          click($('upgrade'));
          await settle();
          const look = () => ({text: $('new-version').textContent, label: $('new-version').getAttribute('aria-label'),
            busy: $('new-version').classList.contains('busy'), button: $('upgrade').textContent,
            disabled: $('upgrade').disabled, ariaBusy: $('upgrade').getAttribute('aria-busy'),
            progress: $('upgrade-progress').textContent, visible: !$('upgrade-progress').hidden,
            title: document.querySelector('#new-version-note .vn-head').textContent});
          const before = look();
          click($('upgrade'));
          routes['/api/settings'].body.new_version = null;
          await clock.tick(60000);
          return {before, after: look(), posts: requests.filter(r => r.method === 'POST'),
                  checks: requests.filter(r => r.url === '/api/upgrade').length};
        """, self.upgrade_routes())
        busy = {"text": "Upgrading", "label": "Upgrading bd-lite", "busy": True,
                "button": "Upgrading", "disabled": True, "ariaBusy": "true", "visible": True,
                "progress": "Upgrading to 1.1.0. The board comes back by itself.", "title": "bd-lite 1.1.0 is out"}
        self.assertEqual(result, {"before": busy, "after": busy, "checks": 30, "posts": [
            {"method": "POST", "url": "/api/admin/upgrade", "body": {"actor": "board"},
             "headers": {"Content-Type": "application/json", "X-BD-Lite": "1"}}]})

    def test_new_server_version_reloads(self):
        answers = self.upgrade_routes()
        answers["/api/upgrade"]["body"]["version"] = "1.1.0"
        result = run_page(page().replace("location.reload()", "window.upgradeReload()"), """
          let reloads = 0;
          window.upgradeReload = () => { reloads += 1; };
          click($('upgrade'));
          await settle();
          await clock.tick(1999);
          const before = reloads;
          await clock.tick(1);
          await clock.tick(10000);
          return {before, reloads, checks: requests.filter(r => r.url === '/api/upgrade').length};
        """, answers)
        self.assertEqual(result, {"before": 0, "reloads": 1, "checks": 1})

    def test_same_version_after_downtime_or_exit_shows_log(self):
        for downtime in (True, False):
            with self.subTest(downtime=downtime):
                answers = self.upgrade_routes()
                answers["/api/upgrade"]["body"].update(running=downtime, log="Step upgrade failed: <broken>\n")
                result = run_page(page(), """
                  const fetch = window.fetch;
                  let failOnce = data;
                  window.fetch = (url, options) => {
                    if (url === '/api/upgrade' && failOnce) {
                      failOnce = false;
                      return Promise.reject(new Error('server down'));
                    }
                    return fetch(url, options);
                  };
                  click($('upgrade'));
                  await settle();
                  await clock.tick(data ? 4000 : 2000);
                  const checks = requests.filter(r => r.url === '/api/upgrade').length;
                  await clock.tick(6000);
                  return {pill: $('new-version').textContent, label: $('new-version').getAttribute('aria-label'),
                    busy: $('new-version').classList.contains('busy'), button: $('upgrade').textContent,
                    disabled: $('upgrade').disabled, ariaBusy: $('upgrade').getAttribute('aria-busy'),
                    progressHidden: $('upgrade-progress').hidden, failure: $('upgrade-failure').textContent,
                    failureHidden: $('upgrade-failure').hidden, log: $('upgrade-log').textContent,
                    logHidden: $('upgrade-log').hidden, logElements: $('upgrade-log').children.length,
                    stopped: checks === requests.filter(r => r.url === '/api/upgrade').length};
                """, answers, downtime)
                self.assertEqual(result, {"pill": "1.1.0 out", "label": "1.1.0 out, new bd-lite version",
                    "busy": False, "button": "Upgrade", "disabled": False, "ariaBusy": None,
                    "progressHidden": True, "failure": "The upgrade stopped. You still have 1.0.0. The end of its log:",
                    "failureHidden": False, "log": "Step upgrade failed: <broken>\n", "logHidden": False,
                    "logElements": 0, "stopped": True})

    def test_refused_post_shows_server_error(self):
        answers = self.upgrade_routes()
        answers["/api/admin/upgrade"] = {"status": 409, "body": {"error": "an upgrade is already running"}}
        result = run_page(page(), """
          click($('upgrade'));
          await settle();
          await clock.tick(2000);
          return {failure: $('upgrade-failure').textContent, hidden: $('upgrade-failure').hidden,
                  button: $('upgrade').textContent, disabled: $('upgrade').disabled,
                  ariaBusy: $('upgrade').getAttribute('aria-busy'), pill: $('new-version').textContent,
                  busy: $('new-version').classList.contains('busy'), writable: page('state.writable'),
                  checks: requests.filter(r => r.url === '/api/upgrade').length};
        """, answers)
        self.assertEqual(result, {"failure": "The upgrade did not start: an upgrade is already running",
                                  "hidden": False, "button": "Upgrade", "disabled": False, "ariaBusy": None,
                                  "pill": "1.1.0 out", "busy": False, "writable": True, "checks": 0})

    def test_ten_minutes_without_an_answer_shows_timeout_and_last_log(self):
        for previous_log in ("", "upgrade: still working\n"):
            with self.subTest(previous_log=previous_log):
                answers = self.upgrade_routes()
                answers["/api/upgrade"]["body"]["log"] = previous_log
                result = run_page(page(), """
                  click($('upgrade'));
                  await settle();
                  if (data) await clock.tick(2000);
                  routes['/api/upgrade'] = null;
                  await clock.tick(data ? 597999 : 599999);
                  const before = $('upgrade-failure').hidden;
                  await clock.tick(1);
                  return {before, failure: $('upgrade-failure').textContent, hidden: $('upgrade-failure').hidden,
                          log: $('upgrade-log').textContent, logHidden: $('upgrade-log').hidden,
                          button: $('upgrade').textContent, busy: $('new-version').classList.contains('busy')};
                """, answers, previous_log)
                self.assertEqual(result, {"before": True,
                    "failure": "The board did not come back after 10 minutes. On the computer that runs bd-lite, run bd-lite start, then read the log at ~/.bd-lite/server/logs/upgrade.log.",
                    "hidden": False, "log": previous_log, "logHidden": not bool(previous_log),
                    "button": "Upgrade", "busy": False})


class BoardLoadTest(PageScriptCase):
    def test_new_version_notice_on_load(self):
        for version in (None, "1.1.0"):
            data = routes()
            data["/api/settings"]["body"].update(new_version=version, version="1.0.0")
            with self.subTest(version=version):
                result = run_page(page(), """
                  const notice = $('new-version')
                  const note = $('new-version-note')
                  return {hidden: notice.hidden, display: window.getComputedStyle(notice).display,
                          text: notice.textContent, label: notice.getAttribute('aria-label'),
                          target: notice.getAttribute('popovertarget'), popover: note.hasAttribute('popover'),
                          note: note.textContent, buttons: note.querySelectorAll('button').length,
                          oldNotice: document.querySelector('.note#new-version')}
                """, data)
                self.assertEqual(result, {"hidden": version is None, "display": "none" if version is None else "flex",
                                          "text": f"{version or ''} out", "label": f"{version or ''} out, new bd-lite version",
                                          "target": "new-version-note", "popover": True,
                                          "note": f"bd-lite {version or ''} is outYou have 1.0.0. The board and bd stop for about a minute while it upgrades.Upgrade",
                                          "buttons": 1, "oldNotice": None})

    def test_poll_updates_and_hides_new_version_notice(self):
        data = routes()
        data["/api/settings"]["body"]["version"] = "1.0.0"
        result = run_page(page(), """
          const notice = $('new-version')
          const note = $('new-version-note')
          const initiallyHidden = notice.hidden
          routes['/api/settings'].body.new_version = '1.1.0'
          await clock.tick(60000)
          const shown = {hidden: notice.hidden, text: notice.textContent,
                         label: notice.getAttribute('aria-label'), note: note.textContent}
          let closed = false
          note.matches = selector => selector === ':popover-open'
          note.hidePopover = () => { closed = true }
          routes['/api/settings'].body.new_version = null
          await clock.tick(60000)
          return {initiallyHidden, shown, finallyHidden: notice.hidden, closed}
        """, data)
        self.assertEqual(result, {"initiallyHidden": True, "shown": {"hidden": False, "text": "1.1.0 out",
                                  "label": "1.1.0 out, new bd-lite version",
                                  "note": "bd-lite 1.1.0 is outYou have 1.0.0. The board and bd stop for about a minute while it upgrades.Upgrade"},
                                  "finallyHidden": True, "closed": True})

    def test_cards_land_in_their_columns(self):
        result = run_page(page(), COLUMNS + "return columns;", routes())
        self.assertEqual(result, {"open": ["dm-a1"], "ready": [], "in_progress": ["dm-b2"], "blocked": [],
                                  "deferred": ["dm-f6"], "closed": ["dm-c3"]})

    def test_load_asks_for_live_beads_and_recent_closed_without_a_limit(self):
        result = run_page(page(), "return requests.map(r => r.url).filter(url => url.includes('/list'));", routes())
        # The harness clock is 2026-10-14 12:00 UTC, so closed_after is 7 days earlier.
        self.assertEqual(result, [
            "/api/r/demo/list?status=open,in_progress,blocked,deferred&limit=0",
            "/api/r/demo/list?all=1&closed_after=2026-10-07T12%3A00%3A00Z&limit=0"])

    def test_lanes_run_deferred_first_and_open_tab_is_active(self):
        script = r"""
        const statuses = selector => [...document.querySelectorAll(selector)].map(element => element.dataset.status);
        const pressed = [...document.querySelectorAll('#colnav button')]
          .filter(button => button.getAttribute('aria-pressed') === 'true').map(button => button.dataset.status);
        return {columns: statuses('.board .col'), tabs: statuses('#colnav button'), pressed};
        """
        order = ["deferred", "open", "ready", "in_progress", "blocked", "closed"]
        result = run_page(page(), script, routes())
        self.assertEqual(result, {"columns": order, "tabs": order, "pressed": ["open"]})

    def test_cards_sort_like_bd(self):
        issues = [issue("dm-a1", "Older P2"), issue("dm-g7", "Newer P2", created_at="2026-10-12T09:00:00Z"),
                  issue("dm-h8", "Old P0", priority=0, created_at="2026-10-01T09:00:00Z")]
        result = run_page(page(), COLUMNS + "return columns.open;", routes(issues))
        self.assertEqual(result, ["dm-h8", "dm-g7", "dm-a1"])

    def test_counts_show_per_column(self):
        result = run_page(page(), "return [$('count-open').textContent, $('nav-closed').textContent];", routes())
        self.assertEqual(result, ["1", "1"])

    def test_html_in_a_title_shows_as_text(self):
        evil = '<img src=x onerror="window.hacked=1">'
        result = run_page(page(), CARD + r"""
          return {text: card('dm-x1').querySelector('.title').textContent,
                  images: document.querySelectorAll('.card img').length, hacked: window.hacked || 0};
        """, routes([issue("dm-x1", evil, labels=[evil])]))
        self.assertEqual(result, {"text": evil, "images": 0, "hacked": 0})

    def test_card_shows_open_blockers(self):
        deps = [{"issue_id": "dm-a1", "depends_on_id": target, "type": kind}
                for target, kind in [("dm-b2", "blocks"), ("dm-c3", "blocks"), ("dm-f6", "related"), ("dm-old", "blocks")]]
        issues = [dict(ISSUES[0], dependencies=deps), *ISSUES[1:]]
        result = run_page(page(), CARD + "return [...card('dm-a1').querySelectorAll('.chip')].map(c => c.textContent);",
                          routes(issues))
        # dm-c3 is closed, dm-f6 is only related and dm-old is not loaded (closed long ago), so only dm-b2 holds dm-a1.
        self.assertEqual(result, ["ui", "waits on 1"])

    def test_a_deferred_card_shows_its_date_and_others_do_not(self):
        issues = [issue("dm-f6", "Parked", status="deferred", defer_until="2026-11-03T00:00:00Z", labels=["ui", "idea"]),
                  issue("dm-g7", "Parked without a date", status="deferred"),
                  issue("dm-a1", "Open task", defer_until="2026-11-03T00:00:00Z")]
        script = CARD + "return ['dm-f6', 'dm-g7', 'dm-a1'].map(id => [...card(id).querySelectorAll('.chip')].map(c => c.className + ':' + c.textContent));"
        result = run_page(page(), script, routes(issues))
        # The date comes before the labels and carries its own class.
        self.assertEqual(result, [["chip until-tag:until 2026-11-03", "chip:ui", "chip:idea"], [], []])

    def test_filters_narrow_the_cards(self):
        result = run_page(page(), r"""
          const ids = () => [...document.querySelectorAll('.card')].map(card => card.dataset.id);
          type($('f-label'), 'ide');
          const byLabel = ids();
          type($('f-label'), '');
          type($('f-text'), 'work');
          const byText = ids();
          type($('f-text'), '');
          type($('f-priority'), '1');
          return {byLabel, byText, byPriority: ids()};
        """, routes())
        self.assertEqual(result, {"byLabel": ["dm-f6"], "byText": ["dm-b2"], "byPriority": ["dm-b2"]})

    def test_no_match_note_tracks_filters(self):
        result = run_page(page(), r"""
          const look = () => ({hidden: $('no-match').hidden, body: document.body.classList.contains('no-match'),
                              cards: document.querySelectorAll('.card').length});
          type($('f-text'), 'zzz');
          await clock.tick(250);
          const empty = look();
          type($('f-text'), 'work');
          return {empty, matching: look()};
        """, routes())
        self.assertEqual(result, {"empty": {"hidden": False, "body": True, "cards": 0},
                                  "matching": {"hidden": True, "body": False, "cards": 1}})

    def test_empty_repo_without_filters_hides_no_match_note(self):
        result = run_page(page(), r"""
          return {hidden: $('no-match').hidden, body: document.body.classList.contains('no-match')};
        """, routes([]))
        self.assertEqual(result, {"hidden": True, "body": False})

    def test_clear_filters_restores_cards_and_focuses_search(self):
        result = run_page(page(), r"""
          const ids = () => [...document.querySelectorAll('.card')].map(card => card.dataset.id).sort();
          const before = ids();
          type($('f-text'), 'zzz');
          type($('f-label'), 'missing');
          type($('f-type'), 'bug');
          type($('f-priority'), '0');
          await clock.tick(250);
          const shown = !$('no-match').hidden;
          click($('clear-filters'));
          return {before, shown, values: ['f-text', 'f-label', 'f-type', 'f-priority'].map(id => $(id).value),
                  hidden: $('no-match').hidden, body: document.body.classList.contains('no-match'),
                  after: ids(), focus: document.activeElement.id};
        """, routes())
        self.assertEqual(result, {"before": ["dm-a1", "dm-b2", "dm-c3", "dm-f6"], "shown": True,
                                  "values": ["", "", "", ""], "hidden": True, "body": False,
                                  "after": ["dm-a1", "dm-b2", "dm-c3", "dm-f6"], "focus": "f-text"})

    def test_view_toggle_alone_hides_no_match_note(self):
        result = run_page(page(), r"""
          click($('needs-you'));
          return {hidden: $('no-match').hidden, cards: document.querySelectorAll('.card').length};
        """, routes([issue("dm-a1", "Open task", labels=["human"])]))
        self.assertEqual(result, {"hidden": True, "cards": 1})

    def test_all_repos_then_one_repo(self):
        two = routes([issue("dm-a1", "Demo bead")])
        two["/api/repos"] = {"body": [{"name": "demo", "prefix": "dm"}, {"name": "other", "prefix": "ot"}]}
        two["/api/r/other/list"] = {"body": [issue("ot-z9", "Other bead")]}
        two["/api/r/other/ready"] = {"body": []}
        result = run_page(page(), r"""
          const ids = () => [...document.querySelectorAll('.card')].map(card => card.dataset.id).sort();
          const all = ids();
          $('repo').value = 'other';
          $('repo').dispatchEvent(new window.Event('change', {bubbles: true}));
          await settle();
          return {all, one: ids(), stored: window.localStorage.getItem('bd-lite-board-repo')};
        """, two)
        self.assertEqual(result, {"all": ["dm-a1", "ot-z9"], "one": ["ot-z9"], "stored": "other"})

    def two_repos(self) -> dict:
        two = routes([issue("dm-a1", "Demo bead")])
        two["/api/repos"] = {"body": [{"name": "demo", "prefix": "dm"}, {"name": "other", "prefix": "ot"}]}
        two["/api/r/other/list"] = {"body": [issue("ot-z9", "Other bead")]}
        two["/api/r/other/ready"] = {"body": []}
        return two

    def test_repo_choice_goes_into_the_address(self):
        result = run_page(page(), r"""
          const pick = async name => {
            $('repo').value = name;
            $('repo').dispatchEvent(new window.Event('change', {bubbles: true}));
            await settle();
            return window.location.pathname + window.location.search + window.location.hash;
          };
          return {one: await pick('other'), all: await pick('')};
        """, self.two_repos(), url="http://127.0.0.1:8790/board?theme=dark#x")
        self.assertEqual(result, {"one": "/board?theme=dark&repo=other#x", "all": "/board?theme=dark&repo=#x"})

    def test_unknown_repo_in_the_address_shows_a_note_and_all_repos(self):
        result = run_page(page(), r"""
          const note = $('repo-note');
          const before = {hidden: note.hidden, text: note.textContent, cards: document.querySelectorAll('.card').length};
          $('repo').value = 'demo';
          $('repo').dispatchEvent(new window.Event('change', {bubbles: true}));
          await settle();
          return {before, after: note.hidden, select: $('repo').value};
        """, self.two_repos(), url="http://127.0.0.1:8790/board?repo=gone")
        self.assertEqual(result["before"], {"hidden": False, "cards": 2,
                                            "text": "No repo named gone here, so the board shows all repos."})
        self.assertEqual((result["after"], result["select"]), (True, "demo"))

    def test_empty_repo_in_the_address_beats_the_stored_repo(self):
        # A script ahead of the board's stores a repo choice, as an earlier visit would have.
        stored = page().replace("<script>", "<script>localStorage.setItem('bd-lite-board-repo', 'other');</script><script>", 1)
        result = run_page(stored, r"""
          return {select: $('repo').value, cards: document.querySelectorAll('.card').length,
                  note: $('repo-note').hidden};
        """, self.two_repos(), url="http://127.0.0.1:8790/board?repo=")
        self.assertEqual(result, {"select": "", "cards": 2, "note": True})

    def test_theme_message_only_from_the_dashboard(self):
        result = run_page(page(), r"""
          const send = origin => window.dispatchEvent(new window.MessageEvent('message',
            {data: {type: 'bd-lite-theme', theme: 'dark'}, origin}));
          send('https://evil.example');
          const before = document.documentElement.dataset.theme || null;
          send('http://127.0.0.1:8765');
          return [before, document.documentElement.dataset.theme];
        """, routes())
        self.assertEqual(result, [None, "dark"])

    def test_phone_column_switcher_shows_one_column(self):
        result = run_page(page(), r"""
          click(document.querySelector('#colnav button[data-status="closed"]'));
          return {shown: [...document.querySelectorAll('.col.shown')].map(column => column.dataset.status),
                  pressed: document.querySelector('#colnav button[data-status="closed"]').getAttribute('aria-pressed')};
        """, routes())
        self.assertEqual(result, {"shown": ["closed"], "pressed": "true"})

    def test_phone_column_moves_when_a_view_turns_on(self):
        for view in ("needs-you",):
            with self.subTest(view=view):
                result = run_page(page(), r"""
                  click($(data));
                  await settle();
                  return {shown: document.querySelector('.col.shown').dataset.status,
                          pressed: document.querySelector('#colnav button[data-status="in_progress"]').getAttribute('aria-pressed')};
                """, routes([
                    issue("dm-b1", "Later lane", status="blocked", labels=["human"]),
                    issue("dm-w1", "Waiting", status="in_progress", labels=["human"]),
                    issue("dm-s1", "Signal", status="in_progress", ephemeral=True),
                    issue("dm-s2", "Later signal", status="blocked", ephemeral=True),
                ]), view)
                self.assertEqual(result, {"shown": "in_progress", "pressed": "true"})

    def test_phone_column_move_scrolls_its_tab_into_view(self):
        result = run_page(page(), r"""
          const seen = [];
          window.HTMLElement.prototype.scrollIntoView = function () { seen.push(this.dataset.status); };
          click($('needs-you'));
          await settle();
          return seen;
        """, routes([issue("dm-w1", "Waiting", status="blocked", labels=["human"])]))
        self.assertEqual(result, ["blocked"])

    def test_phone_column_stays_when_the_view_is_empty_or_the_column_has_cards(self):
        for view in ("needs-you",):
            with self.subTest(view=view):
                result = run_page(page(), r"""
                  click(document.querySelector('#colnav button[data-status="blocked"]'));
                  click($(data));
                  await settle();
                  const populated = document.querySelector('.col.shown').dataset.status;
                  click($(data));
                  await settle();
                  type($('f-text'), 'no such card');
                  click($(data));
                  await settle();
                  return [populated, document.querySelector('.col.shown').dataset.status];
                """, routes([
                    issue("dm-w1", "Waiting", status="blocked", labels=["human"]),
                    issue("dm-s1", "Signal", status="blocked", ephemeral=True),
                    issue("dm-w2", "Earlier", labels=["human"]),
                    issue("dm-s2", "Earlier signal", ephemeral=True),
                ]), view)
                self.assertEqual(result, ["blocked", "blocked"])

    def test_phone_column_stays_on_tab_click_turning_off_and_poll(self):
        for view in ("needs-you",):
            with self.subTest(view=view):
                result = run_page(page(), r"""
                  click($(data));
                  await settle();
                  click(document.querySelector('#colnav button[data-status="closed"]'));
                  const tapped = document.querySelector('.col.shown').dataset.status;
                  await clock.tick(5000);
                  const polled = document.querySelector('.col.shown').dataset.status;
                  click($(data));
                  await settle();
                  return [tapped, polled, document.querySelector('.col.shown').dataset.status];
                """, routes([
                    issue("dm-w1", "Waiting", status="blocked", labels=["human"]),
                    issue("dm-s1", "Signal", status="blocked", ephemeral=True),
                ]), view)
                self.assertEqual(result, ["closed", "closed", "closed"])

    def test_an_empty_proxy_answer_shows_its_http_status(self):
        # tailscale serve answers a refused backend connection with an empty 502, which is no JSON.
        empty = {**routes(), "/api/r/demo/list": {"status": 502, "raw": ""}}
        text = run_page(page(), "return $('error').textContent;", empty)
        self.assertEqual(text, "Could not load the board: HTTP 502")

class BoardPollTest(PageScriptCase):
    def test_stream_changes_poll_immediately_and_live_stream_skips_ticks(self):
        result = run_page(page(), r"""
          const changes = () => requests.filter(r => r.url.startsWith('/api/changes')).length;
          sources[0].open();
          await clock.tick(5000);
          const afterTick = changes();
          sources[0].change('{"seq":8}');
          await settle();
          return {url: sources[0].url, afterTick, afterChange: changes()};
        """, routes())
        self.assertEqual(result, {"url": "/api/stream", "afterTick": 0, "afterChange": 1})

    def test_stream_error_restores_polling_and_reconnect_stops_it(self):
        result = run_page(page(), r"""
          const changes = () => requests.filter(r => r.url.startsWith('/api/changes')).length;
          sources[0].open();
          sources[0].error();
          await settle();
          const afterError = changes();
          await clock.tick(1999);
          const beforeRetry = sources.length;
          await clock.tick(1);
          const afterRetry = sources.length;
          await clock.tick(3000);
          const afterTick = changes();
          sources[1].open();
          await clock.tick(5000);
          return {closed: sources[0].readyState, afterError, beforeRetry, afterRetry,
                  afterTick, afterOpenTick: changes()};
        """, routes())
        self.assertEqual(result, {"closed": 2, "afterError": 1, "beforeRetry": 1, "afterRetry": 2,
                                  "afterTick": 2, "afterOpenTick": 2})

    def test_stream_retries_back_off_and_open_resets_the_delay(self):
        result = run_page(page(), r"""
          const delays = [];
          for (let i = 0; i < 7; i++) {
            sources.at(-1).error();
            await settle();
            const delay = Math.min(2000 * 2 ** i, 60000);
            await clock.tick(delay - 1);
            delays.push(sources.length);
            await clock.tick(1);
          }
          sources.at(-1).open();
          sources.at(-1).error();
          await clock.tick(2000);
          return {delays, count: sources.length};
        """, routes())
        self.assertEqual(result, {"delays": list(range(1, 8)), "count": 9})

    def test_change_seen_while_hidden_is_read_when_the_tab_shows(self):
        result = run_page(page(), r"""
          const changes = () => requests.filter(r => r.url.startsWith('/api/changes')).length;
          sources[0].open();
          Object.defineProperty(document, 'hidden', {configurable: true, get: () => true});
          sources[0].change('{"seq":8}');
          await settle();
          const hidden = changes();
          Object.defineProperty(document, 'hidden', {configurable: true, get: () => false});
          document.dispatchEvent(new window.Event('visibilitychange'));
          await settle();
          return {hidden, shown: changes()};
        """, routes())
        self.assertEqual(result, {"hidden": 0, "shown": 1})

    def test_no_event_source_keeps_polling(self):
        html = page().replace("connectStream();", "window.EventSource = undefined; connectStream();")
        result = run_page(html, r"""
          await clock.tick(5000);
          return {sources: sources.length, changes: requests.filter(r => r.url.startsWith('/api/changes')).length};
        """, routes())
        self.assertEqual(result, {"sources": 0, "changes": 1})

    def test_poll_redraws_only_changed_cards(self):
        closed = dict(issue("dm-b2", "Working", status="closed", priority=1, closed_at="2026-10-14T11:59:00Z"),
                      repo="demo")
        result = run_page(page(), CARD + r"""
          card('dm-a1').marked = true;
          routes['/api/changes'].body = data;
          await clock.tick(5000);
          routes['/api/changes'].body = {seq: 9, issues: []};
          await clock.tick(5000);
        """ + COLUMNS + r"""
          return {columns, same: card('dm-a1').marked === true,
                  since: requests.filter(r => r.url.startsWith('/api/changes')).map(r => r.url)};
        """, routes(), {"seq": 9, "issues": [closed]})
        self.assertTrue(result["same"])
        self.assertEqual(result["columns"]["in_progress"], [])
        self.assertEqual(result["columns"]["closed"], ["dm-b2", "dm-c3"])
        self.assertEqual(result["since"], ["/api/changes?since=7", "/api/changes?since=9"])

    def test_poll_skips_signals(self):
        signal = dict(issue("dm-s1", "New signal", issue_type="signal", ephemeral=True), repo="demo")
        result = run_page(page(), r"""
          routes['/api/changes'].body = data;
          await clock.tick(5000);
          return {cards: document.querySelectorAll('.card').length,
                  asked: requests.map(r => r.url).filter(url => url.startsWith('/api/changes'))};
        """, routes(), {"seq": 8, "issues": [signal]})
        self.assertEqual(result, {"cards": 4, "asked": ["/api/changes?since=7"]})

    def test_only_p0_and_p1_get_a_priority_badge(self):
        issues = [issue(f"dm-p{priority}", "Priority", priority=priority) for priority in range(5)]
        result = run_page(page(), r"""
          return [...document.querySelectorAll('.card .meta')].map(meta => meta.firstElementChild.className);
        """, routes(issues))
        self.assertEqual(result, ["prio-slot prio prio0", "prio-slot prio prio1", "prio-slot", "prio-slot", "prio-slot"])

    def test_card_meta_shows_priority_then_type_then_id(self):
        issues = [issue(f"dm-p{priority}", "Priority", priority=priority, issue_type=kind)
                  for priority, kind in enumerate(["task", "bug", "feature", "epic", "chore"])]
        result = run_page(page(), r"""
          return [...document.querySelectorAll('.card .meta')].map(meta =>
            [...meta.children].map(child => child.textContent));
        """, routes(issues))
        self.assertEqual(result, [["P0", "task", "dm-p0"], ["P1", "bug", "dm-p1"],
                                  ["P2", "feature", "dm-p2"], ["P3", "epic", "dm-p3"],
                                  ["P4", "chore", "dm-p4"]])

    def test_read_only_banner_copy(self):
        result = run_page(page(), r"""return $('banner').textContent;""", routes())
        self.assertEqual(result, "Read only. Editing is off while the tracker switches or runs on beads.")

    def test_poll_shows_read_only_banner(self):
        result = run_page(page(), r"""
          const before = {banner: $('banner').hidden, readonly: document.body.classList.contains('readonly')};
          routes['/api/settings'].body = {writable: false, board_actor: 'board', seq: 7};
          await clock.tick(5000);
          return {before, banner: $('banner').hidden, readonly: document.body.classList.contains('readonly'),
                  titleDisabled: $('d-title').disabled};
        """, routes())
        self.assertEqual(result, {"before": {"banner": True, "readonly": False}, "banner": False, "readonly": True,
                                  "titleDisabled": True})

    def test_read_only_hides_remove_buttons_and_disables_every_panel_field(self):
        result = run_page(page(), OPEN + r"""
          const remove = $('d-deps').querySelector('button.link-remove');
          const before = window.getComputedStyle(remove).display;
          routes['/api/settings'].body = {writable: false, board_actor: 'board', seq: 7};
          await clock.tick(5000);
          const fields = [...document.querySelectorAll('.edit-ctl')];
          return {before, after: window.getComputedStyle(remove).display, fields: fields.length,
                  enabled: fields.filter(field => !field.disabled).map(field => field.id)};
        """, detail_routes())
        self.assertNotEqual(result["before"], "none")
        self.assertEqual(result["after"], "none")
        self.assertGreater(result["fields"], 0)
        self.assertEqual(result["enabled"], [])

    def test_lost_server_keeps_cards_and_recovers(self):
        result = run_page(page(), r"""
          routes['/api/settings'] = {status: 500, body: {error: 'down'}};
          await clock.tick(5000);
          const lost = {shown: !$('offline').hidden, text: $('offline').textContent,
                        cards: document.querySelectorAll('.card').length};
          routes['/api/settings'] = {body: {writable: true, board_actor: 'board', seq: 7}};
          await clock.tick(5000);
          return {lost, back: !$('offline').hidden};
        """, routes())
        self.assertEqual(result["lost"]["shown"], True)
        self.assertIn("down", result["lost"]["text"])
        self.assertEqual(result["lost"]["cards"], 4)
        self.assertFalse(result["back"])

    def test_slow_server_gets_one_poll_at_a_time(self):
        result = run_page(page(), r"""
          routes['/api/settings'] = null;
          await clock.tick(5000);
          await clock.tick(5000);
          return requests.filter(r => r.url === '/api/settings').length;
        """, routes())
        # One read at load, one by the first tick, none by the second while the first still waits.
        self.assertEqual(result, 2)

    def test_a_poll_asked_during_a_poll_runs_once_right_after(self):
        result = run_page(page(), r"""
          const real = window.fetch;
          let hold = true;
          const held = [];
          window.fetch = (url, options) => {
            const answer = real(url, options);
            return hold && url === '/api/settings' ? new Promise(done => held.push(() => done(answer))) : answer;
          };
          const reads = () => requests.filter(r => r.url === '/api/settings').length;
          const first = page('poll()');
          const second = page('poll()');
          const third = page('poll()');
          await settle();
          const during = reads();
          hold = false;
          held.forEach(release => release());
          await Promise.all([first, second, third]);
          await settle();
          return {during, after: reads()};
        """, routes())
        # One read at load. The poll in flight reads once, and the calls during it collapse into one more.
        self.assertEqual(result, {"during": 2, "after": 3})

    def test_failed_first_load_recovers_on_the_next_tick(self):
        failing = routes()
        failing["/api/repos"] = {"status": 500, "body": {"error": "down"}}
        result = run_page(page(), r"""
          const before = {error: $('error').hidden, cards: document.querySelectorAll('.card').length};
          routes['/api/repos'] = {body: [{name: 'demo', prefix: 'dm'}]};
          await clock.tick(5000);
          return {before, error: $('error').hidden, cards: document.querySelectorAll('.card').length,
                  options: $('repo').options.length};
        """, failing)
        self.assertEqual(result, {"before": {"error": False, "cards": 0}, "error": True, "cards": 4, "options": 2})

    def test_slow_first_load_is_not_started_twice(self):
        slow = routes()
        slow["/api/repos"] = None
        result = run_page(page(), r"""
          await clock.tick(5000);
          return requests.filter(r => r.url === '/api/repos').length;
        """, slow)
        # The load at start still waits, so the poll joins it and does not ask again.
        self.assertEqual(result, 1)

    def test_waits_chip_goes_when_the_blocker_closes(self):
        waiting = issue("dm-a1", "Open task",
                        dependencies=[{"issue_id": "dm-a1", "depends_on_id": "dm-b2", "type": "blocks"}])
        closed = dict(issue("dm-b2", "Working", status="closed", priority=1, closed_at="2026-10-14T11:59:00Z"),
                      repo="demo")
        result = run_page(page(), CARD + r"""
          const chips = () => [...card('dm-a1').querySelectorAll('.chip')].map(chip => chip.textContent);
          const before = chips();
          routes['/api/changes'].body = data;
          await clock.tick(5000);
          return [before, chips()];
        """, routes([waiting, issue("dm-b2", "Working", status="in_progress", priority=1)]),
            {"seq": 9, "issues": [closed]})
        self.assertEqual(result, [["waits on 1"], []])


def write_routes(**overrides) -> dict:
    answer = routes()
    for route in ("update", "reorder", "close", "reopen", "defer", "undefer", "dep", "comment", "create"):
        answer[f"/api/r/demo/{route}"] = {"body": {}}
    answer.update(overrides)
    return answer


HEADERS = {"Content-Type": "application/json", "X-BD-Lite": "1"}

DRAG = r"""
const Pointer = window.PointerEvent || window.MouseEvent;
const fire = (target, kind, x) => target.dispatchEvent(new Pointer(kind, {bubbles: true, clientX: x, clientY: 10,
  pointerId: 1}));
const dragged = [...document.querySelectorAll('.card')].find(card => card.dataset.id === data.id);
document.elementFromPoint = () => (data.at ? document.querySelector(data.at) : $('col-' + data.to));
fire(dragged.querySelector('.handle'), 'pointerdown', 10);
fire(document, 'pointermove', 60);
fire(document, 'pointerup', 120);
await settle();
const posts = requests.filter(r => r.method === 'POST').map(r => ({url: r.url, body: r.body, headers: r.headers}));
"""


class BoardDragTest(PageScriptCase):
    def test_drag_to_in_progress_updates_status_then_ranks_at_the_drop_spot(self):
        posts = run_page(page(), DRAG + "return posts;", write_routes(), {"id": "dm-a1", "to": "in_progress"})
        # The drop lands under dm-b2, a P1, so the moved P2 takes P1.
        self.assertEqual(posts, [{"url": "/api/r/demo/update", "headers": HEADERS, "body": {
            "actor": "board", "ids": ["dm-a1"], "claim": False, "if_assignee": None, "if_status": None,
            "set": {"status": "in_progress"}, "add_labels": [], "remove_labels": []}},
            {"url": "/api/r/demo/reorder", "headers": HEADERS, "body": {
                "actor": "board", "ids": ["dm-b2", "dm-a1"], "moved": "dm-a1", "priority": 1}}])

    def test_drag_to_closed_closes_with_force(self):
        posts = run_page(page(), DRAG + "return posts.map(p => p.body);", write_routes(), {"id": "dm-a1", "to": "closed"})
        self.assertEqual(posts, [{"actor": "board", "ids": ["dm-a1"], "reason": "Closed", "force": True}])

    def test_drag_to_deferred_defers_without_date(self):
        posts = run_page(page(), DRAG + "return posts.map(p => p.url + ' ' + JSON.stringify(p.body));", write_routes(),
                         {"id": "dm-a1", "to": "deferred"})
        self.assertEqual(posts, ['/api/r/demo/defer {"actor":"board","ids":["dm-a1"],"until":null}'])

    def test_drag_from_closed_reopens(self):
        to_open = run_page(page(), DRAG + "return posts.map(p => p.url);", write_routes(), {"id": "dm-c3", "to": "open"})
        to_work = run_page(page(), DRAG + "return posts.map(p => p.url);", write_routes(),
                           {"id": "dm-c3", "to": "in_progress"})
        self.assertEqual(to_open, ["/api/r/demo/reopen", "/api/r/demo/reorder"])
        self.assertEqual(to_work, ["/api/r/demo/reopen", "/api/r/demo/update", "/api/r/demo/reorder"])

    def test_drag_from_deferred_reopens(self):
        # reopen clears defer_until, which a plain status update would leave set.
        to_open = run_page(page(), DRAG + "return posts.map(p => p.url);", write_routes(), {"id": "dm-f6", "to": "open"})
        to_work = run_page(page(), DRAG + "return posts.map(p => p.url);", write_routes(),
                           {"id": "dm-f6", "to": "in_progress"})
        self.assertEqual(to_open, ["/api/r/demo/reopen", "/api/r/demo/reorder"])
        self.assertEqual(to_work, ["/api/r/demo/reopen", "/api/r/demo/update", "/api/r/demo/reorder"])

    def test_drag_from_closed_to_deferred_reopens_then_defers(self):
        posts = run_page(page(), DRAG + "return posts.map(p => p.url);", write_routes(), {"id": "dm-c3", "to": "deferred"})
        self.assertEqual(posts, ["/api/r/demo/reopen", "/api/r/demo/defer"])

    def test_drag_to_blocked_updates_status(self):
        posts = run_page(page(), DRAG + "return posts.map(p => p.url + ' ' + JSON.stringify(p.body.set || p.body.ids));",
                         write_routes(), {"id": "dm-a1", "to": "blocked"})
        self.assertEqual(posts, ['/api/r/demo/update {"status":"blocked"}', '/api/r/demo/reorder ["dm-a1"]'])

    def test_drop_on_a_phone_column_button_moves_the_card(self):
        # At phone width only one column shows, so the column buttons above it are the drop targets.
        posts = run_page(page(), DRAG + "return posts.map(p => p.url + ' ' + JSON.stringify(p.body.set));",
                         write_routes(), {"id": "dm-a1", "at": "#nav-in_progress"})
        self.assertEqual(posts, ['/api/r/demo/update {"status":"in_progress"}'])

    def test_drag_moves_a_ghost_on_the_body(self):
        result = run_page(page(), CARD + r"""
          const fire = (target, kind, x) => target.dispatchEvent(new window.PointerEvent(kind, {bubbles: true,
            clientX: x, clientY: 10, pointerId: 1}));
          document.elementFromPoint = () => $('col-open');
          fire(card('dm-a1').querySelector('.handle'), 'pointerdown', 10);
          fire(document, 'pointermove', 60);
          const ghost = document.querySelector('.ghost');
          const during = {onBody: !!ghost && ghost.parentElement === document.body,
                          id: ghost ? ghost.getAttribute('data-id') : 'no ghost',
                          dragging: card('dm-a1').classList.contains('dragging')};
          fire(document, 'pointerup', 60);
          return {during, ghosts: document.querySelectorAll('.ghost').length,
                  dragging: card('dm-a1').classList.contains('dragging')};
        """, write_routes())
        self.assertEqual(result, {"during": {"onBody": True, "id": None, "dragging": True}, "ghosts": 0,
                                  "dragging": False})

    def test_a_poll_that_replaces_the_dragged_card_keeps_it_dimmed(self):
        changed = dict(issue("dm-a1", "Renamed task", labels=["ui"]), repo="demo")
        result = run_page(page(), CARD + r"""
          const fire = (target, kind, x) => target.dispatchEvent(new window.PointerEvent(kind, {bubbles: true,
            clientX: x, clientY: 10, pointerId: 1}));
          document.elementFromPoint = () => $('col-open');
          const old = card('dm-a1');
          fire(old.querySelector('.handle'), 'pointerdown', 10);
          fire(document, 'pointermove', 60);
          routes['/api/changes'].body = data;
          await clock.tick(5000);
          const during = {replaced: card('dm-a1') !== old, title: card('dm-a1').querySelector('.title').textContent,
                          dragging: card('dm-a1').classList.contains('dragging')};
          fire(document, 'pointerup', 60);
          return {during, after: card('dm-a1').classList.contains('dragging')};
        """, write_routes(), {"seq": 8, "issues": [changed]})
        self.assertEqual(result, {"during": {"replaced": True, "title": "Renamed task", "dragging": True},
                                  "after": False})

    def test_mouse_released_outside_ends_the_drag(self):
        result = run_page(page(), CARD + r"""
          const fire = (target, kind, x, buttons) => target.dispatchEvent(new window.PointerEvent(kind, {bubbles: true,
            clientX: x, clientY: 10, pointerId: 1, pointerType: 'mouse', buttons}));
          document.elementFromPoint = () => $('col-blocked');
          fire(card('dm-a1'), 'pointerdown', 10, 1);
          fire(document, 'pointermove', 60, 1);
          // The button came up outside the frame, so the next move arrives with no button held.
          fire(document, 'pointermove', 80, 0);
          const released = document.querySelectorAll('.ghost').length;
          fire(document, 'pointerup', 120, 0);
          fire(card('dm-a1'), 'pointerdown', 10, 1);
          fire(document, 'pointermove', 60, 1);
          window.dispatchEvent(new window.Event('blur'));
          const blurred = document.querySelectorAll('.ghost').length;
          fire(document, 'pointerup', 120, 0);
          await settle();
          return {released, blurred, posts: requests.filter(r => r.method === 'POST').length};
        """, write_routes())
        self.assertEqual(result, {"released": 0, "blurred": 0, "posts": 0})

    def test_drop_in_the_same_column_sends_nothing(self):
        posts = run_page(page(), DRAG + "return posts;", write_routes(), {"id": "dm-a1", "to": "open"})
        self.assertEqual(posts, [])

    def test_read_only_board_does_not_drag(self):
        read_only = write_routes()
        read_only["/api/settings"] = {"body": {"writable": False, "board_actor": "board", "seq": 7}}
        posts = run_page(page(), DRAG + "return posts;", read_only, {"id": "dm-a1", "to": "in_progress"})
        self.assertEqual(posts, [])

    def test_refused_move_shows_the_server_error(self):
        refused = write_routes(**{"/api/r/demo/update": {"status": 409, "body": {
            "error": "tracker is read-only (switching or in beads mode), retry later", "exit": 1, "stderr": [],
            "json": None}}})
        text = run_page(page(), DRAG + "return $('error').textContent;", refused, {"id": "dm-a1", "to": "blocked"})
        self.assertEqual(text, "tracker is read-only (switching or in beads mode), retry later")


SHOW = [{**issue("dm-a1", "Open task", labels=["ui"], description="Body text"),
         "dependencies": [{"id": "dm-b2", "title": "Working", "status": "in_progress", "priority": 1,
                           "issue_type": "task", "created_at": "0001-01-01T00:00:00Z",
                           "updated_at": "0001-01-01T00:00:00Z", "dependency_type": "blocks"}],
         "dependent_count": 0, "dependency_count": 1, "comment_count": 1, "comments_omitted": True}]
COMMENTS = [{"id": "c1", "issue_id": "dm-a1", "author": "Claude", "text": "First note",
             "created_at": "2026-10-11T10:00:00Z"}]
EVENTS = [
    {"seq": 1, "ts": "2026-10-10T09:00:00Z", "op": "create", "issue_id": "dm-a1", "actor": "Claude", "issue": {}},
    {"seq": 2, "ts": "2026-10-10T09:05:00Z", "op": "create", "issue_id": "dm-b2", "actor": "Claude", "issue": {}},
    {"seq": 3, "ts": "2026-10-11T10:00:00Z", "op": "comment", "issue_id": "dm-a1", "actor": "Claude", "issue": {},
     "comment": {"id": "c1", "author": "Claude", "text": "First note\nmore", "created_at": "2026-10-11T10:00:00Z",
                 "source": "structured"}},
]


def detail_routes(**overrides) -> dict:
    answer = write_routes(**overrides)
    answer["/api/r/demo/show"] = {"body": SHOW}
    answer["/api/r/demo/comments"] = {"body": COMMENTS}
    answer["/api/r/demo/events"] = {"body": EVENTS}
    return answer


OPEN = CARD + r"""
click(card('dm-a1'));
await settle();
const posts = () => requests.filter(r => r.method === 'POST').map(r => ({url: r.url, body: r.body}));
"""


class BoardDetailTest(PageScriptCase):
    def test_card_click_opens_the_detail(self):
        result = run_page(page(), OPEN + r"""
          return {hidden: $('detail').hidden, title: $('d-title').value, labels: $('d-labels').value,
                  status: $('d-status').value, description: $('d-description').value,
                  deps: [...$('d-deps').querySelectorAll('.link-title')].map(s => s.textContent),
                  comments: [...$('d-comments').querySelectorAll('.md')].map(t => t.textContent)};
        """, detail_routes())
        self.assertEqual(result, {"hidden": False, "title": "Open task", "labels": "ui", "status": "open",
                                  "description": "Body text", "deps": ["Working"],
                                  "comments": ["First note"]})

    def test_card_attachment_counts_and_bug_chip(self):
        answers = detail_routes()
        answers["/api/r/demo/list"]["body"] = [
            dict(ISSUES[0], attachment_count=1, issue_type="bug"),
            dict(ISSUES[1], attachment_count=3),
            ISSUES[2],
        ]
        result = run_page(page(), CARD + r"""
          const one = card('dm-a1'), three = card('dm-b2'), none = card('dm-c3');
          const files = item => {
            const count = item.querySelector('.files');
            return [count.title, count.textContent, item.getAttribute('aria-label')];
          };
          const clip = one.querySelector('.files svg[aria-hidden="true"]');
          clip.dispatchEvent(new window.MouseEvent('click', {bubbles: true}));
          await settle();
          return {one: files(one), three: files(three), noRow: !none.querySelector('.who'),
                  avatarLast: three.querySelector('.who').lastElementChild.classList.contains('avatar'),
                  bug: !!one.querySelector('.meta .type-chip.bug-chip'), task: !!three.querySelector('.meta .type-chip'),
                  opened: !$('detail').hidden};
        """, answers)
        self.assertEqual(result, {"one": ["1 attachment", "1", "dm-a1 Open task, 1 attachment"],
                                  "three": ["3 attachments", "3", "dm-b2 Working, 3 attachments"],
                                  "noRow": True, "avatarLast": True, "bug": True, "task": False, "opened": True})

    def test_detail_shows_the_defer_date_only_for_a_deferred_bead(self):
        parked = issue("dm-a1", "Parked", status="deferred", defer_until="2026-11-03T00:00:00Z")
        script = CARD + r"""
          const line = () => [$('d-defer').hidden, $('d-defer').textContent];
          click(card('dm-a1'));
          await settle();
          return line();
        """
        for shown, expected in [
                (parked, [False, "Deferred until 2026-11-03"]),
                (issue("dm-a1", "No date", status="deferred"), [True, ""]),
                (issue("dm-a1", "Open", defer_until="2026-11-03T00:00:00Z"), [True, ""])]:
            routes_ = detail_routes()
            routes_["/api/r/demo/list"] = {"body": [shown]}
            routes_["/api/r/demo/show"] = {"body": [{**SHOW[0], **shown}]}
            self.assertEqual(run_page(page(), script, routes_), expected, shown["title"])

    def test_enter_on_a_card_opens_it_and_escape_closes(self):
        result = run_page(page(), CARD + r"""
          card('dm-a1').dispatchEvent(new window.KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
          await settle();
          const opened = !$('detail').hidden;
          document.dispatchEvent(new window.KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
          return [opened, $('detail').hidden];
        """, detail_routes())
        self.assertEqual(result, [True, True])

    def test_a_key_from_inside_a_card_does_not_open_it(self):
        result = run_page(page(), CARD + r"""
          card('dm-a1').querySelector('.handle').dispatchEvent(new window.KeyboardEvent('keydown',
            {key: 'Enter', bubbles: true}));
          await settle();
          return $('detail').hidden;
        """, detail_routes())
        self.assertTrue(result)

    def test_save_bar_is_hidden_until_a_field_changes_and_hidden_again_after_a_save(self):
        result = run_page(page(), OPEN + r"""
          const save = $('d-save');
          const bar = save.closest('.save-bar');
          const opened = bar.hidden;
          type($('d-title'), 'New title');
          const typed = bar.hidden;
          type($('d-title'), 'Open task');
          const typedBack = [bar.hidden, document.activeElement.id];
          $('d-priority').value = '1';
          $('d-priority').dispatchEvent(new window.Event('change', {bubbles: true}));
          const picked = bar.hidden;
          save.focus();
          routes['/api/r/demo/update'] = {status: 400, body: {error: 'disk full'}};
          click(save);
          await settle();
          const refused = [bar.hidden, document.activeElement.id, $('d-error').textContent];
          const heading = $('d-heading');
          const focus = heading.focus.bind(heading);
          let focusOptions;
          heading.focus = options => { focusOptions = options; focus(options); };
          routes['/api/r/demo/update'] = {body: {}};
          click(save);
          await settle();
          return {opened, typed, typedBack, picked, refused, saved: [bar.hidden, document.activeElement.id, focusOptions]};
        """, detail_routes())
        self.assertEqual(result, {"opened": True, "typed": False, "typedBack": [True, "d-title"], "picked": False,
                                  "refused": [False, "d-save", "disk full"],
                                  "saved": [True, "d-heading", {"preventScroll": True}]})

    def test_discard_restores_every_field_closes_editors_and_hides_the_save_bar(self):
        result = run_page(page(), OPEN + r"""
          const fields = page('DETAIL_INPUTS');
          for (const [field, id] of Object.entries(fields)) {
            if (id === 'd-type') type($(id), 'bug');
            else if (id === 'd-priority') type($(id), '1');
            else type($(id), 'Changed ' + field);
          }
          click($('d-description-edit'));
          click($('d-acceptance-edit'));
          const bar = $('d-save').closest('.save-bar');
          const dirty = [bar.hidden, $('d-save').disabled, $('d-cancel-edit').textContent];
          click($('d-cancel-edit'));
          return {dirty, hidden: bar.hidden, fields: page('inputValues()'),
                  editors: ['d-description', 'd-acceptance'].map(id => [$(id).hidden, $(id + '-view').hidden]),
                  posts: posts()};
        """, detail_routes())
        self.assertEqual(result, {"dirty": [False, False, "Discard"], "hidden": True,
                                  "fields": {"title": "Open task", "description": "Body text", "acceptance_criteria": "",
                                             "assignee": "", "priority": "2", "issue_type": "task", "labels": "ui"},
                                  "editors": [[True, False], [True, False]], "posts": []})

    def test_unchanged_markdown_editors_close_on_blur_and_changed_ones_stay_open(self):
        result = run_page(page(), OPEN + r"""
          const unchanged = ['d-description', 'd-acceptance'].map(id => {
            click($(id + '-edit'));
            const opened = !$(id).hidden;
            $(id).blur();
            return [opened, $(id).hidden, $(id + '-view').hidden, $('d-save').closest('.save-bar').hidden];
          });
          click($('d-description-edit'));
          type($('d-description'), 'Changed');
          $('d-description').blur();
          return {unchanged, changed: [$('d-description').hidden, $('d-save').closest('.save-bar').hidden]};
        """, detail_routes())
        self.assertEqual(result, {"unchanged": [[True, True, False, True]] * 2, "changed": [False, False]})

    def test_add_buttons_toggle_forms_focus_inputs_and_reset_when_another_bead_opens(self):
        result = run_page(page(), OPEN + r"""
          const forms = ['parent', 'child', 'dep'];
          const look = name => [$(name + '-form').hidden,
            document.querySelector('[aria-controls="' + name + '-form"]').getAttribute('aria-expanded')];
          const toggles = forms.map(name => {
            const button = document.querySelector('[aria-controls="' + name + '-form"]');
            const before = look(name);
            click(button);
            const opened = [...look(name), document.activeElement === $(name + '-form').querySelector('input')];
            click(button);
            const closed = look(name);
            click(button);
            return {before, opened, closed};
          });
          click(card('dm-b2'));
          await settle();
          return {toggles, reset: forms.map(look)};
        """, detail_routes())
        self.assertEqual(result, {"toggles": [{"before": [True, "false"], "opened": [False, "true", True],
                                              "closed": [True, "false"]}] * 3,
                                  "reset": [[True, "false"]] * 3})

    def test_title_is_a_growing_single_line_editor_and_save_trims_it(self):
        result = run_page(page(), CARD + r"""
          let height = 60;
          Object.defineProperty($('d-title'), 'scrollHeight', {get: () => height});
          click(card('dm-a1'));
          await settle();
          const title = $('d-title');
          const opened = title.style.height;
          height = 120;
          type(title, '  A longer title  ');
          const enter = new window.KeyboardEvent('keydown', {key: 'Enter', bubbles: true, cancelable: true});
          title.dispatchEvent(enter);
          const typed = title.style.height;
          click($('d-save'));
          await settle();
          return {tag: title.tagName, rows: title.rows, opened, typed, prevented: enter.defaultPrevented,
                  saved: requests.filter(r => r.method === 'POST').map(r => r.body.set)};
        """, detail_routes())
        self.assertEqual(result, {"tag": "TEXTAREA", "rows": 1, "opened": "60px", "typed": "120px",
                                  "prevented": True, "saved": [{"title": "A longer title"}]})

    def test_header_has_the_id_and_repo_and_comments_have_author_avatars(self):
        result = run_page(page(), OPEN + r"""
          const head = $('d-comments').querySelector('.sub');
          return {id: $('d-id').textContent, repo: $('d-repo').textContent,
                  back: $('d-close-panel').getAttribute('aria-label'),
                  author: [...head.children].map(el => [el.tagName, el.textContent]),
                  avatar: head.querySelector('.avatar').title};
        """, detail_routes())
        self.assertEqual(result, {"id": "dm-a1", "repo": "in demo", "back": "Back to board",
                                  "author": [["SPAN", "CL"], ["B", "Claude"], ["SPAN", "2026-10-11 10:00"]],
                                  "avatar": "Claude"})

    def test_save_sends_only_what_changed(self):
        result = run_page(page(), OPEN + r"""
          type($('d-title'), 'New title');
          type($('d-labels'), 'ui, docs');
          click($('d-save'));
          await settle();
          return posts();
        """, detail_routes())
        self.assertEqual(result, [{"url": "/api/r/demo/update", "body": {
            "actor": "board", "ids": ["dm-a1"], "claim": False, "if_assignee": None, "if_status": None,
            "set": {"title": "New title"}, "add_labels": ["docs"], "remove_labels": []}}])

    def test_type_select_shows_the_type_and_save_sends_the_change(self):
        result = run_page(page(), OPEN + r"""
          const options = [...$('d-type').options].map(option => option.value);
          const shown = $('d-type').value;
          $('d-type').value = 'bug';
          $('d-type').dispatchEvent(new window.Event('change', {bubbles: true}));
          const enabled = !$('d-save').closest('.save-bar').hidden;
          click($('d-save'));
          await settle();
          return {options, shown, enabled, sets: posts().map(p => p.body.set)};
        """, detail_routes())
        self.assertEqual(result, {"options": ["task", "bug", "feature", "chore", "epic", "signal"],
                                  "shown": "task", "enabled": True, "sets": [{"issue_type": "bug"}]})

    def test_type_select_keeps_a_type_it_does_not_list(self):
        imported = [issue("dm-a1", "Open task", issue_type="message", labels=["ui"], description="Body text")]
        result = run_page(page(), CARD + r"""
          click(card('dm-a1'));
          await settle();
          const shown = $('d-type').value;
          const enabled = !$('d-save').closest('.save-bar').hidden;
          return {shown, enabled};
        """, detail_routes(**{"/api/r/demo/list": {"body": imported}}))
        self.assertEqual(result, {"shown": "message", "enabled": False})

    def test_type_select_drops_the_extra_type_for_the_next_bead(self):
        imported = [issue("dm-a1", "Old decision", issue_type="decision"), issue("dm-b2", "Plain")]
        result = run_page(page(), CARD + r"""
          click(card('dm-a1'));
          await settle();
          const shown = $('d-type').value;
          click(card('dm-b2'));
          await settle();
          return {shown, options: [...$('d-type').options].map(option => option.value)};
        """, detail_routes(**{"/api/r/demo/list": {"body": imported}}))
        self.assertEqual(result, {"shown": "decision", "options": ["task", "bug", "feature", "chore", "epic", "signal"]})

    def test_save_refuses_empty_title(self):
        result = run_page(page(), OPEN + r"""
          type($('d-title'), '   ');
          click($('d-save'));
          await settle();
          return {posts: posts(), error: $('error').textContent};
        """, detail_routes())
        self.assertEqual(result, {"posts": [], "error": "A bead needs a title."})

    def test_save_keeps_a_claim_that_came_in_while_open(self):
        claimed = dict(issue("dm-a1", "Open task", status="in_progress", labels=["ui"], description="Body text",
                             assignee="Claude"), repo="demo")
        result = run_page(page(), OPEN + r"""
          routes['/api/changes'].body = data;
          await clock.tick(5000);
          const shown = $('d-assignee').value;
          type($('d-title'), 'New title');
          click($('d-save'));
          await settle();
          return {shown, sets: posts().map(p => p.body.set)};
        """, detail_routes(), {"seq": 8, "issues": [claimed]})
        self.assertEqual(result, {"shown": "Claude", "sets": [{"title": "New title"}]})

    def test_save_refuses_a_field_changed_elsewhere(self):
        theirs = dict(issue("dm-a1", "Open task", labels=["ui"], description="Theirs"), repo="demo")
        result = run_page(page(), OPEN + r"""
          type($('d-description'), 'Mine');
          routes['/api/changes'].body = data;
          await clock.tick(5000);
          const kept = $('d-description').value;
          click($('d-save'));
          await settle();
          const error = $('d-error').hidden ? null : $('d-error').textContent;
          click($('d-cancel-edit'));
          return {kept, posts: posts(), error, discarded: $('d-error').hidden, shown: $('d-description').value};
        """, detail_routes(), {"seq": 8, "issues": [theirs]})
        self.assertEqual(result, {"kept": "Mine", "posts": [],
                                  "error": "Changed elsewhere while you edited: description. Reopen the bead.",
                                  "discarded": True, "shown": theirs["description"]})

    def test_detail_note_follows_the_read_only_state(self):
        result = run_page(page(), r"""
          const writable = $('d-readonly-note').hidden;
          routes['/api/settings'].body = {writable: false, board_actor: 'board', seq: 7};
          await clock.tick(5000);
          return [writable, $('d-readonly-note').hidden, $('d-readonly-note').textContent];
        """, routes())
        self.assertEqual(result, [True, False, "Read only. Editing is off right now."])

    def test_panels_are_modal_dialogs(self):
        result = run_page(page(), r"""
          return ['detail', 'create'].map(id => [$(id).getAttribute('role'), $(id).getAttribute('aria-modal'),
                                                 $(id).getAttribute('aria-labelledby')]);
        """, routes())
        self.assertEqual(result, [["dialog", "true", "d-heading"], ["dialog", "true", "c-heading"]])

    def test_opening_the_detail_focuses_the_heading_not_the_title(self):
        result = run_page(page(), OPEN + r"""
          return document.activeElement.id;
        """, detail_routes())
        self.assertEqual(result, "d-heading")

    def test_backdrop_also_closes_the_create_panel(self):
        result = run_page(page(), r"""
          click($('new'));
          const shown = !$('backdrop').hidden;
          click($('backdrop'));
          return [shown, $('create').hidden, $('backdrop').hidden];
        """, write_routes())
        self.assertEqual(result, [True, True, True])

    def test_repo_change_closes_the_panel(self):
        result = run_page(page(), OPEN + r"""
          $('repo').value = 'demo';
          $('repo').dispatchEvent(new window.Event('change', {bubbles: true}));
          await settle();
          return $('detail').hidden;
        """, detail_routes())
        self.assertTrue(result)

    def test_click_after_a_drag_does_not_open_the_panel(self):
        result = run_page(page(), CARD + r"""
          const fire = (target, kind, x) => target.dispatchEvent(new window.PointerEvent(kind, {bubbles: true,
            clientX: x, clientY: 10, pointerId: 1}));
          document.elementFromPoint = () => $('col-open');
          const handle = card('dm-a1').querySelector('.handle');
          fire(handle, 'pointerdown', 10);
          fire(document, 'pointermove', 60);
          fire(document, 'pointerup', 60);
          click(handle);
          await settle();
          const afterDrag = $('detail').hidden;
          click(card('dm-a1'));
          await settle();
          return [afterDrag, $('detail').hidden];
        """, detail_routes())
        self.assertEqual(result, [True, False])

    def test_needed_by_dep_is_removed_in_the_dependents_repo(self):
        brief = {"status": "open", "priority": 2, "issue_type": "task", "created_at": "0001-01-01T00:00:00Z",
                 "updated_at": "0001-01-01T00:00:00Z", "dependency_type": "blocks"}
        two = detail_routes()
        two["/api/repos"] = {"body": [{"name": "demo", "prefix": "dm"}, {"name": "other", "prefix": "ot"}]}
        two["/api/r/other/list"] = {"body": []}
        two["/api/r/other/ready"] = {"body": []}
        two["/api/r/other/dep"] = {"body": {}}
        two["/api/r/demo/show"] = {"body": [{**SHOW[0], "dependencies": [], "dependents": [
            {"id": "ot-z9", "title": "Other bead", **brief}, {"id": "zz-1", "title": "No known repo", **brief}]}]}
        result = run_page(page(), OPEN + r"""
          const rows = [...$('d-deps').children];
          const buttons = rows.map(row => row.querySelectorAll('button.link-remove').length);
          click(rows[0].querySelector('button.link-remove'));
          await settle();
          return {buttons, posts: posts()};
        """, two)
        self.assertEqual(result, {"buttons": [1, 0], "posts": [{"url": "/api/r/other/dep", "body": {
            "actor": "board", "op": "remove", "issue": "ot-z9", "depends_on": "dm-a1", "type": "blocks"}}]})

    def test_add_comment(self):
        result = run_page(page(), OPEN + r"""
          type($('d-comment'), 'Looks good');
          click($('d-comment-add'));
          await settle();
          return {posts: posts(), left: $('d-comment').value};
        """, detail_routes())
        self.assertEqual(result, {"posts": [{"url": "/api/r/demo/comment",
                                             "body": {"actor": "board", "id": "dm-a1", "text": "Looks good"}}],
                                  "left": ""})

    def test_add_and_remove_deps(self):
        result = run_page(page(), OPEN + r"""
          click($('d-deps').querySelector('button.link-remove'));
          await settle();
          type($('d-dep-id'), 'dm-f6');
          $('d-dep-type').value = 'discovered-from';
          click($('d-dep-add'));
          await settle();
          return posts().map(p => p.body);
        """, detail_routes())
        self.assertEqual(result, [
            {"actor": "board", "op": "remove", "issue": "dm-a1", "depends_on": "dm-b2", "type": "blocks"},
            {"actor": "board", "op": "add", "issue": "dm-a1", "depends_on": "dm-f6", "type": "discovered-from"},
        ])

    def test_dep_field_clears_after_an_add_and_stays_after_a_refusal(self):
        script = OPEN + r"""
          type($('d-dep-id'), 'dm-f6');
          click($('d-dep-add'));
          await settle();
          return $('d-dep-id').value;
        """
        added = run_page(page(), script, detail_routes())
        refused = run_page(page(), script, detail_routes(**{"/api/r/demo/dep": {"status": 400, "body": {"error": "no"}}}))
        self.assertEqual([added, refused], ["", "dm-f6"])

    def test_close_with_reason(self):
        result = run_page(page(), OPEN + r"""
          type($('d-reason'), 'Done');
          click($('d-close'));
          await settle();
          return posts();
        """, detail_routes())
        self.assertEqual(result, [{"url": "/api/r/demo/close",
                                   "body": {"actor": "board", "ids": ["dm-a1"], "reason": "Done", "force": True}}])

    def test_status_select_moves_the_card(self):
        result = run_page(page(), OPEN + r"""
          $('d-status').value = 'blocked';
          $('d-status').dispatchEvent(new window.Event('change', {bubbles: true}));
          await settle();
          return posts().map(p => p.body.set);
        """, detail_routes())
        self.assertEqual(result, [{"status": "blocked"}])

    def test_history_lists_this_beads_events_newest_first(self):
        result = run_page(page(), OPEN + r"""
          click($('d-history'));
          await settle();
          return {rows: [...$('d-events').children].map(row => row.textContent),
                  asked: requests.map(r => r.url).filter(url => url.includes('/events'))};
        """, detail_routes())
        self.assertEqual(result, {"rows": ["2026-10-11 10:00 comment by Claude: First note",
                                           "2026-10-10 09:00 create by Claude"],
                                  "asked": ["/api/r/demo/events?since=0&issue=dm-a1"]})


class BoardCreateTest(PageScriptCase):
    def test_create_sends_a_full_spec(self):
        result = run_page(page(), r"""
          click($('new'));
          const opened = {hidden: $('create').hidden, repo: $('c-repo').value, priority: $('c-priority').value};
          $('c-repo').value = 'demo';
          type($('c-title'), 'Brand new');
          type($('c-labels'), 'a, b, a');
          $('c-type').value = 'bug';
          click($('c-submit'));
          await settle();
          return {opened, closed: $('create').hidden,
                  posts: requests.filter(r => r.method === 'POST').map(r => ({url: r.url, body: r.body}))};
        """, write_routes(**{"/api/r/demo/create": {"body": [issue("dm-new", "Brand new")]}}))
        self.assertEqual(result["opened"], {"hidden": False, "repo": "", "priority": "2"})
        self.assertTrue(result["closed"])
        self.assertEqual(result["posts"], [{"url": "/api/r/demo/create", "body": {
            "actor": "board", "owner": "", "issues": [{
                "title": "Brand new", "description": "", "acceptance_criteria": "", "design": "", "notes": "",
                "priority": 2, "issue_type": "bug", "labels": ["a", "b"], "assignee": "", "parent": "",
                "ephemeral": False, "deps": [], "external_ref": ""}]}}])

    def test_create_on_all_repos_asks_for_a_repo(self):
        result = run_page(page(), r"""
          click($('new'));
          const options = [...$('c-repo').options].map(option => option.textContent);
          type($('c-title'), 'Brand new');
          click($('c-submit'));
          await settle();
          const error = $('error').textContent;
          const failed = {invalid: $('c-repo').getAttribute('aria-invalid'), focus: document.activeElement.id};
          $('c-error-dismiss').focus();
          click($('c-error-dismiss'));
          const dismissed = {hidden: $('c-error').hidden, focus: document.activeElement.id,
                             invalid: $('c-repo').getAttribute('aria-invalid')};
          $('c-repo').value = 'demo';
          $('c-repo').dispatchEvent(new window.Event('change', {bubbles: true}));
          return {options, posts: requests.filter(r => r.method === 'POST').length, error,
                  open: !$('create').hidden, failed, dismissed, changed: $('c-repo').hasAttribute('aria-invalid')};
        """, write_routes())
        self.assertEqual(result, {"options": ["Choose a repo", "demo"], "posts": 0,
                                  "error": "Pick a repo for the new bead.", "open": True,
                                  "failed": {"invalid": "true", "focus": "c-repo"},
                                  "dismissed": {"hidden": True, "focus": "c-repo", "invalid": "true"},
                                  "changed": False})

    def test_reopening_create_clears_the_invalid_repo(self):
        result = run_page(page(), r"""
          click($('new'));
          type($('c-title'), 'Small part');
          click($('c-submit'));
          const failed = $('c-repo').getAttribute('aria-invalid');
          click($('c-cancel'));
          click($('new'));
          return [failed, $('c-repo').hasAttribute('aria-invalid')];
        """, write_routes())
        self.assertEqual(result, ["true", False])

    def test_create_on_one_repo_preselects_it(self):
        result = run_page(page(), r"""
          $('repo').value = 'demo';
          $('repo').dispatchEvent(new window.Event('change', {bubbles: true}));
          await settle();
          click($('new'));
          return $('c-repo').value;
        """, write_routes())
        self.assertEqual(result, "demo")

    def test_create_refuses_empty_title(self):
        result = run_page(page(), r"""
          click($('new'));
          type($('c-title'), '   ');
          click($('c-submit'));
          await settle();
          const failed = {posts: requests.filter(r => r.method === 'POST').length, error: $('error').textContent,
                          open: !$('create').hidden, invalid: $('c-title').getAttribute('aria-invalid'),
                          focus: document.activeElement.id};
          type($('c-title'), 'A title');
          const typed = $('c-title').hasAttribute('aria-invalid');
          type($('c-title'), '');
          click($('c-submit'));
          click($('c-cancel'));
          click($('new'));
          return {failed, typed, reopened: $('c-title').hasAttribute('aria-invalid')};
        """, write_routes())
        self.assertEqual(result, {"failed": {"posts": 0, "error": "A bead needs a title.", "open": True,
                                             "invalid": "true", "focus": "c-title"},
                                  "typed": False, "reopened": False})

    def test_failed_create_keeps_the_panel_and_shows_the_error(self):
        refused = write_routes(**{"/api/r/demo/create": {"status": 400, "body": {
            "error": "bd refused the bead", "exit": 1, "stderr": [],
            "json": None}}})
        result = run_page(page(), r"""
          click($('new'));
          $('c-repo').value = 'demo';
          type($('c-title'), 'Brand new');
          click($('c-submit'));
          await settle();
          return {open: !$('create').hidden, error: $('error').textContent, title: $('c-title').value};
        """, refused)
        self.assertEqual(result, {"open": True, "title": "Brand new",
                                  "error": "bd refused the bead"})

    def test_read_only_board_does_not_open_the_create_panel(self):
        read_only = write_routes()
        read_only["/api/settings"] = {"body": {"writable": False, "board_actor": "board", "seq": 7}}
        result = run_page(page(), r"""
          click($('new'));
          await settle();
          return {hidden: $('create').hidden, posts: requests.filter(r => r.method === 'POST').length};
        """, read_only)
        self.assertEqual(result, {"hidden": True, "posts": 0})

    def test_poll_that_turns_read_only_closes_the_create_panel(self):
        result = run_page(page(), r"""
          click($('new'));
          const before = !$('create').hidden;
          routes['/api/settings'].body = {writable: false, board_actor: 'board', seq: 7};
          await clock.tick(5000);
          return {before, hidden: $('create').hidden};
        """, write_routes())
        self.assertEqual(result, {"before": True, "hidden": True})

    def test_create_sends_the_parent_field(self):
        result = run_page(page(), r"""
          click($('new'));
          $('c-repo').value = 'demo';
          type($('c-title'), 'Small part');
          type($('c-parent'), ' dm-a1 ');
          click($('c-submit'));
          await settle();
          const sent = requests.find(r => r.method === 'POST').body.issues[0].parent;
          click($('new'));
          return {sent, reset: $('c-parent').value};
        """, write_routes())
        self.assertEqual(result, {"sent": "dm-a1", "reset": ""})

    def test_a_refused_create_shows_its_error_inside_the_create_panel(self):
        refused = write_routes(**{"/api/r/demo/create": {"status": 404, "body": {"error": 'no issue found matching "dm-zz"'}}})
        result = run_page(page(), r"""
          click($('new'));
          $('c-repo').value = 'demo';
          type($('c-title'), 'Small part');
          type($('c-parent'), 'dm-zz');
          click($('c-submit'));
          await settle();
          return {shown: !$('c-error').hidden, text: $('c-error').textContent, page: !$('error').hidden};
        """, refused)
        self.assertEqual(result, {"shown": True, "text": 'Parent id: dm-zz does not exist.', "page": False})

    def test_correcting_a_create_field_clears_its_error_without_moving_focus(self):
        refused = write_routes(**{"/api/r/demo/create": {
            "status": 404, "body": {"error": 'no issue found matching "dm-zz"'}}})
        for field, text in (
            ("c-title", "A bead needs a title."),
            ("c-repo", "Pick a repo for the new bead."),
            ("c-deps", "Dependencies: dm-zz does not exist."),
            ("c-parent", "Parent id: dm-zz does not exist."),
        ):
            with self.subTest(field=field):
                result = run_page(page(), r"""
                  click($('new'));
                  const field = $(data);
                  if (data !== 'c-title') type($('c-title'), 'Small part');
                  if (data !== 'c-repo') $('c-repo').value = 'demo';
                  if (data === 'c-deps' || data === 'c-parent') type(field, 'dm-zz');
                  click($('c-submit'));
                  await settle();
                  const error = $('c-error');
                  const status = () => [error.hidden ? null : error.textContent, field.hasAttribute('aria-invalid')];
                  const failed = status();
                  type($('c-assignee'), 'Claude');
                  const other = status();
                  field.focus();
                  field.value = data === 'c-repo' ? 'demo' : data === 'c-title' ? 'Small part' : 'dm-a1';
                  if (data !== 'c-repo') field.setSelectionRange(1, 2);
                  field.dispatchEvent(new window.Event(data === 'c-repo' ? 'change' : 'input', {bubbles: true}));
                  return {failed, other, fixed: status(), focus: document.activeElement.id,
                          caret: [field.selectionStart, field.selectionEnd]};
                """, refused, field)
                self.assertEqual(result["failed"], [text, True])
                self.assertEqual(result["other"], [text, True])
                self.assertEqual(result["fixed"], [None, False])
                self.assertEqual(result["focus"], field)
                self.assertEqual(result["caret"], [None, None] if field == "c-repo" else [1, 2])


def brief(bead_id: str, title: str, dep_type: str, issue_type: str = "task") -> dict:
    return {"id": bead_id, "title": title, "status": "open", "priority": 2, "issue_type": issue_type,
            "created_at": "0001-01-01T00:00:00Z", "updated_at": "0001-01-01T00:00:00Z", "dependency_type": dep_type}


# dm-a1 is a child of dm-p1, the parent of dm-a1.1, and it waits on dm-b2.
FAMILY = [{**SHOW[0], "dependencies": [*SHOW[0]["dependencies"], brief("dm-p1", "Epic", "parent-child", "epic")],
           "dependents": [brief("dm-a1.1", "Small part", "parent-child", "bug")]}]

ROWS = r"""
const rows = id => [...$(id).querySelectorAll('.link-title')].map(s => s.textContent);
"""


def family_routes(**overrides) -> dict:
    answer = detail_routes(**overrides)
    answer["/api/r/demo/show"] = {"body": FAMILY}
    return answer


def dep(op: str, child: str, parent: str, dep_type: str = "parent-child") -> dict:
    return {"url": "/api/r/demo/dep", "body": {"actor": "board", "op": op, "issue": child, "depends_on": parent,
                                               "type": dep_type}}


class BoardFamilyTest(PageScriptCase):
    def test_removing_a_link_focuses_within_its_list_after_rebuilds(self):
        for list_id, field, kind, form in (
            ("d-parent", "dependencies", "parent", "parent-form"),
            ("d-children", "dependents", "child", "child-form"),
            ("d-deps", "dependencies", "dependency", "dep-form"),
        ):
            for scenario, index, count, expected in (
                ("next", 1, 3, f"Remove {kind} dm-r2"),
                ("last", 2, 3, f"Remove {kind} dm-r1"),
                ("empty", 0, 1, form),
                ("failed", 1, 3, f"Remove {kind} dm-r1"),
            ):
                with self.subTest(list=list_id, scenario=scenario):
                    links = [brief(f"dm-r{i}", f"Row {i}", "blocks" if kind == "dependency" else "parent-child")
                             for i in range(count)]
                    shown = {**SHOW[0], "dependencies": [], "dependents": [], field: links}
                    answers = family_routes()
                    answers["/api/r/demo/show"] = {"body": [shown]}
                    answers["/api/r/demo/dep"] = {
                        "status": 400 if scenario == "failed" else 200,
                        "body": {"error": "Removal refused"} if scenario == "failed" else {},
                    }
                    result = run_page(page(), OPEN + r"""
                      const list = $(data.list);
                      const pressed = list.children[data.index].querySelector('.link-remove');
                      pressed.focus();
                      const fetch = window.fetch;
                      window.fetch = (url, options = {}) => {
                        if (url === '/api/r/demo/dep' && options.method === 'POST') {
                          const shown = routes['/api/r/demo/show'].body[0];
                          if (data.scenario !== 'failed') shown[data.field].splice(data.index, 1);
                          page('renderDeps(' + JSON.stringify(shown) + ', "demo")');
                          routes['/api/changes'].body = {seq: 8, issues: [{...shown, repo: 'demo'}]};
                        }
                        return fetch(url, options);
                      };
                      click(pressed);
                      await settle();
                      const focused = document.activeElement;
                      return {target: focused.getAttribute('aria-label') || focused.getAttribute('aria-controls'),
                        sameList: list.contains(focused) || focused.closest('.links') === list.closest('.links'),
                        error: $('d-error').hidden ? '' : $('d-error').querySelector('.msg').textContent};
                    """, answers, {"list": list_id, "field": field, "index": index, "scenario": scenario})
                    self.assertEqual(result, {"target": expected, "sameList": True,
                                              "error": "Removal refused" if scenario == "failed" else ""})

    def test_removal_skips_rows_without_a_remove_button(self):
        shown = {**SHOW[0], "dependencies": [],
                 "dependents": [brief("dm-r0", "Known", "parent-child"),
                                brief("unknown-r1", "Unknown", "parent-child")]}
        answers = family_routes()
        answers["/api/r/demo/show"] = {"body": [shown]}
        result = run_page(page(), OPEN + r"""
          const pressed = $('d-children').querySelector('.link-remove');
          pressed.focus();
          routes['/api/r/demo/show'].body[0].dependents.shift();
          click(pressed);
          await settle();
          return document.activeElement.getAttribute('aria-controls');
        """, answers)
        self.assertEqual(result, "child-form")

    def test_removal_does_not_focus_a_different_open_item(self):
        result = run_page(page(), OPEN + r"""
          const fetch = window.fetch;
          let finish;
          window.fetch = (url, options = {}) => url === '/api/r/demo/dep'
            ? new Promise(resolve => { finish = () => resolve(fetch(url, options)); })
            : fetch(url, options);
          const pressed = $('d-deps').querySelector('.link-remove');
          pressed.focus();
          click(pressed);
          await page('openDetail("dm-b2")');
          finish();
          await settle();
          return {id: $('d-id').textContent, focus: document.activeElement.id};
        """, family_routes())
        self.assertEqual(result, {"id": "dm-b2", "focus": "d-heading"})

    def test_parent_and_children_have_their_own_lists(self):
        result = run_page(page(), OPEN + ROWS + r"""
          return {parent: rows('d-parent'), children: rows('d-children'), deps: rows('d-deps'),
                  button: $('d-parent-set').textContent,
                  labels: [...document.querySelectorAll('#d-parent button.link-remove, #d-children button.link-remove')]
                    .map(b => b.getAttribute('aria-label')),
                  dep: $('d-deps').querySelector('button.link-remove').getAttribute('aria-label'),
                  chips: [...document.querySelectorAll('#d-parent .id-link, #d-children .id-link')]
                    .map(b => [b.tagName, b.className, b.textContent])};
        """, family_routes())
        self.assertEqual(result, {"parent": ["Epic"], "children": ["Small part"],
                                  "deps": ["Working"], "button": "Change",
                                  "labels": ["Remove parent dm-p1", "Remove child dm-a1.1"],
                                  "dep": "Remove dependency dm-b2",
                                  "chips": [["BUTTON", "chip id-link", "dm-p1"], ["BUTTON", "chip id-link", "dm-a1.1"]]})

    def test_set_a_parent(self):
        result = run_page(page(), OPEN + r"""
          const button = $('d-parent-set').textContent;
          type($('d-parent-id'), 'dm-f6');
          click($('d-parent-set'));
          await settle();
          return {button, posts: posts(), left: $('d-parent-id').value};
        """, detail_routes())
        self.assertEqual(result, {"button": "Set", "posts": [dep("add", "dm-a1", "dm-f6")], "left": ""})

    def test_change_removes_the_old_parent_then_adds_the_new_one(self):
        result = run_page(page(), OPEN + r"""
          type($('d-parent-id'), 'dm-f6');
          click($('d-parent-set'));
          await settle();
          return posts();
        """, family_routes())
        self.assertEqual(result, [dep("remove", "dm-a1", "dm-p1"), dep("add", "dm-a1", "dm-f6")])

    def test_a_refused_new_parent_puts_the_old_one_back_and_shows_why(self):
        result = run_page(page(), OPEN + r"""
          const answer = window.fetch;
          let deps = 0;
          const refusal = {ok: false, status: 400, text: () => Promise.resolve('{"error": "adding dependency would create a cycle"}')};
          window.fetch = (url, options) => {
            const reply = answer(url, options);
            return url.endsWith('/dep') && ++deps === 2 ? reply.then(() => refusal) : reply;
          };
          type($('d-parent-id'), 'dm-a1.1');
          click($('d-parent-set'));
          await settle();
          return {posts: posts(), error: $('d-error').textContent, shown: !$('d-error').hidden,
                  left: $('d-parent-id').value};
        """, family_routes())
        self.assertEqual(result, {"posts": [dep("remove", "dm-a1", "dm-p1"), dep("add", "dm-a1", "dm-a1.1"),
                                            dep("add", "dm-a1", "dm-p1")],
                                  "error": "Cannot set this parent. It would make a loop.", "shown": True,
                                  "left": "dm-a1.1"})

    def test_remove_the_parent(self):
        result = run_page(page(), OPEN + r"""
          click($('d-parent').querySelector('button.link-remove'));
          await settle();
          return posts();
        """, family_routes())
        self.assertEqual(result, [dep("remove", "dm-a1", "dm-p1")])

    def test_add_a_child(self):
        result = run_page(page(), OPEN + r"""
          type($('d-child-id'), 'dm-f6');
          click($('d-child-add'));
          await settle();
          return {posts: posts(), left: $('d-child-id').value};
        """, detail_routes())
        self.assertEqual(result, {"posts": [dep("add", "dm-f6", "dm-a1")], "left": ""})

    def test_remove_a_child(self):
        result = run_page(page(), OPEN + r"""
          click($('d-children').querySelector('button.link-remove'));
          await settle();
          return posts();
        """, family_routes())
        self.assertEqual(result, [dep("remove", "dm-a1.1", "dm-a1")])

    def test_a_second_parent_error_shows_in_the_panel(self):
        message = "dm-a1 already has parent dm-p1: remove it first"
        refused = detail_routes(**{"/api/r/demo/dep": {"status": 400, "body": {"error": message}}})
        result = run_page(page(), OPEN + r"""
          type($('d-parent-id'), 'dm-f6');
          click($('d-parent-set'));
          await settle();
          const inside = {shown: !$('d-error').hidden, text: $('d-error').textContent, page: !$('error').hidden,
                          left: $('d-parent-id').value};
          click($('d-close-panel'));
          return {inside, after: {panel: $('d-error').hidden, page: !$('error').hidden}};
        """, refused)
        self.assertEqual(result, {"inside": {"shown": True, "text": "dm-a1 already has a parent. Remove it first.",
                                             "page": False, "left": "dm-f6"},
                                  "after": {"panel": True, "page": False}})


REFUSE_DEP = {"/api/r/demo/dep": {"status": 400, "body": {"error": "adding dependency would create a cycle"}}}
NO_ERROR = {"page": False, "panel": False, "text": "", "pageText": ""}
FAIL_PARENT = OPEN + r"""
click(document.querySelector('[aria-controls="parent-form"]'));
type($('d-parent-id'), 'dm-f6');
click($('d-parent-set'));
await settle();
const visible = () => ({page: !$('error').hidden, panel: !$('d-error').hidden, text: $('d-error').textContent,
  pageText: $('error').textContent});
const escape = () => document.dispatchEvent(new window.KeyboardEvent('keydown', {key: 'Escape'}));
"""


class BoardErrorBarTest(PageScriptCase):
    def test_board_error_dismiss_focus_and_message_exclude_button_text(self):
        for writable, field, focus in ((True, "", "new"), (False, "", "f-text"),
                                       (True, "f-label", "f-label")):
            with self.subTest(writable=writable, field=field):
                result = run_page(page(), r"""
                  page('setWritable(' + data[0] + ')');
                  page('showError("disk full", ' + JSON.stringify(data[1]) + ')');
                  const button = $('error-dismiss');
                  const label = button?.getAttribute('aria-label');
                  if (!button) return {label};
                  button.textContent = 'Dismiss error';
                  page('syncError()');
                  const text = page('state.errorText');
                  const message = $('error').querySelector('.msg').textContent;
                  click(button);
                  return {label, text, message, hidden:$('error').hidden, focus:document.activeElement.id};
                """, write_routes(), [writable, field])
                self.assertEqual(result, {"label": "Dismiss error", "text": "disk full", "message": "disk full",
                                          "hidden": True, "focus": focus})

    def test_closing_panels_without_create_open_does_not_steal_focus(self):
        result = run_page(page(), r"""
          $('f-label').focus();
          page('closePanels()');
          return document.activeElement.id;
        """, write_routes())
        self.assertEqual(result, "f-label")

    def test_a_failed_action_error_goes_when_another_bead_opens(self):
        result = run_page(page(), FAIL_PARENT + r"""
          const failed = visible();
          click(card('dm-b2'));
          await settle();
          return [failed, visible()];
        """, detail_routes(**REFUSE_DEP))
        self.assertEqual(result[0]["panel"], True)
        self.assertEqual(result[1], NO_ERROR)

    def test_a_failed_action_error_goes_when_the_panel_closes(self):
        result = run_page(page(), FAIL_PARENT + "escape(); return visible();", detail_routes(**REFUSE_DEP))
        self.assertEqual(result, NO_ERROR)

    def test_a_failed_action_error_goes_when_the_create_panel_opens(self):
        result = run_page(page(), FAIL_PARENT + "click($('new')); return [visible(), $('c-error').hidden];",
                          detail_routes(**REFUSE_DEP))
        self.assertEqual(result, [NO_ERROR, True])

    def test_a_failed_action_error_goes_when_a_linked_bead_opens(self):
        result = run_page(page(), FAIL_PARENT + r"""
          const failed = !$('d-error').hidden;
          routes['/api/r/demo/show'].body = [{...routes['/api/r/demo/show'].body[0], id: 'dm-p1', title: 'Epic'}];
          click($('d-parent').querySelector('.id-link'));
          await settle();
          return [failed, $('d-error').hidden, $('d-id').textContent];
        """, family_routes(**REFUSE_DEP))
        self.assertEqual(result, [True, True, "dm-p1"])

    def test_the_next_successful_action_clears_the_error(self):
        result = run_page(page(), FAIL_PARENT + r"""
          routes['/api/r/demo/dep'] = {body: {}};
          click($('d-parent-set'));
          await settle();
          return visible();
        """, detail_routes(**REFUSE_DEP))
        self.assertEqual(result, NO_ERROR)

    def test_dismiss_hides_the_error_and_focuses_the_failed_field_with_its_text(self):
        result = run_page(page(), FAIL_PARENT + r"""
          $('d-reason').focus();
          const label = $('d-error-dismiss').getAttribute('aria-label');
          click($('d-error-dismiss'));
          return [label, visible(), document.activeElement.id, $('d-parent-id').value];
        """, detail_routes(**REFUSE_DEP))
        self.assertEqual(result, ["Dismiss error", NO_ERROR, "d-parent-id", "dm-f6"])

    def test_dismissing_a_detail_error_without_a_field_focuses_the_heading(self):
        result = run_page(page(), OPEN + r"""
          routes['/api/repos'] = {status: 500, body: {error: 'disk full'}};
          await page('initOnce()');
          const shown = !$('d-error').hidden;
          $('d-error-dismiss').focus();
          click($('d-error-dismiss'));
          return [shown, $('d-error').hidden, document.activeElement.id];
        """, detail_routes())
        self.assertEqual(result, [True, True, "d-heading"])

    def test_empty_detail_title_marks_and_focuses_the_field_until_input(self):
        result = run_page(page(), OPEN + r"""
          const title = $('d-title');
          type(title, '   ');
          click($('d-save'));
          const failed = {text: $('d-error').querySelector('.msg').textContent,
                          invalid: title.getAttribute('aria-invalid'), focus: document.activeElement.id};
          title.value = 'Fixed';
          title.setSelectionRange(1, 2);
          title.dispatchEvent(new window.Event('input', {bubbles: true}));
          const fixed = [$('d-error').hidden, title.hasAttribute('aria-invalid'), document.activeElement.id,
                         title.selectionStart, title.selectionEnd];
          type(title, '   ');
          click($('d-save'));
          $('d-error-dismiss').focus();
          click($('d-error-dismiss'));
          const dismissed = {hidden: $('d-error').hidden, focus: document.activeElement.id,
                             invalid: title.getAttribute('aria-invalid')};
          type(title, 'Fixed');
          return {failed, fixed, dismissed, changed: title.hasAttribute('aria-invalid'), posts: posts()};
        """, detail_routes())
        self.assertEqual(result, {"failed": {"text": "A bead needs a title.", "invalid": "true", "focus": "d-title"},
                                  "fixed": [True, False, "d-title", 1, 2],
                                  "dismissed": {"hidden": True, "focus": "d-title", "invalid": "true"},
                                  "changed": False, "posts": []})

    def test_discard_and_another_opened_item_clear_the_invalid_title(self):
        other_errors = [
            ["disk full", ""],
            ["The item was created, but 1 file was not added.", ""],
            ["Cannot set this parent. It would make a loop.", "d-parent-id"],
            ["bd refused the bead", ""],
        ]
        result = run_page(page(), OPEN + r"""
          const discard = $('d-cancel-edit');
          const error = $('d-error');
          const line = () => error.hidden ? null : error.textContent;
          type($('d-title'), '');
          click($('d-save'));
          const failed = $('d-title').getAttribute('aria-invalid');
          discard.focus();
          click(discard);
          const discarded = {title: $('d-title').value, invalid: $('d-title').hasAttribute('aria-invalid'),
                             error: line(), focus: document.activeElement.id};
          const preserved = data.map(args => {
            type($('d-title'), '');
            click($('d-save'));
            page('showError(...' + JSON.stringify(args) + ')');
            type($('d-title'), 'Fixed');
            const edited = line();
            click(discard);
            return [edited, line()];
          });
          type($('d-title'), '');
          click($('d-save'));
          const failedAgain = $('d-title').getAttribute('aria-invalid');
          click(card('dm-b2'));
          await settle();
          return {failed, discarded, preserved, failedAgain,
                  opened: {id: $('d-id').textContent, invalid: $('d-title').hasAttribute('aria-invalid')}};
        """, detail_routes(), other_errors)
        self.assertEqual(result, {"failed": "true", "discarded": {"title": "Open task", "invalid": False,
                                                                  "error": None, "focus": "d-heading"},
                                  "preserved": [[text, text] for text, _ in other_errors],
                                  "failedAgain": "true", "opened": {"id": "dm-b2", "invalid": False}})

    def test_a_failed_action_focuses_the_field_that_failed(self):
        result = run_page(page(), OPEN + r"""
          const focused = async (field, button) => {
            const form = $(field).closest('.add-form');
            click(document.querySelector('[aria-controls="' + form.id + '"]'));
            type($(field), 'dm-f6');
            $(button).focus();
            click($(button));
            await settle();
            return document.activeElement.id;
          };
          return [await focused('d-parent-id', 'd-parent-set'), await focused('d-child-id', 'd-child-add'),
                  await focused('d-dep-id', 'd-dep-add')];
        """, detail_routes(**REFUSE_DEP))
        self.assertEqual(result, ["d-parent-id", "d-child-id", "d-dep-id"])

    def test_dismissing_a_create_error_focuses_the_failed_field(self):
        result = run_page(page(), r"""
          click($('new'));
          click($('c-submit'));
          const shown = !$('c-error').hidden;
          $('c-error-dismiss').focus();
          click($('c-error-dismiss'));
          return [shown, $('c-error').hidden, document.activeElement.id];
        """, write_routes())
        self.assertEqual(result, [True, True, "c-title"])

    def test_dismissing_a_create_error_without_a_field_focuses_the_heading(self):
        result = run_page(page(), r"""
          click($('new'));
          routes['/api/repos'] = {status: 500, body: {error: 'disk full'}};
          await page('initOnce()');
          const shown = !$('c-error').hidden;
          $('c-error-dismiss').focus();
          click($('c-error-dismiss'));
          return [shown, $('c-error').hidden, document.activeElement.id];
        """, write_routes())
        self.assertEqual(result, [True, True, "c-heading"])


class BoardFamilyErrorWordsTest(PageScriptCase):
    def refused(self, error: str, field: str, button: str, value: str = "nope-123") -> str:
        refusal = {"/api/r/demo/dep": {"status": 400, "body": {"error": error}}}
        return run_page(page(), OPEN + f"""
          type($('{field}'), '{value}');
          click($('{button}'));
          await settle();
          return $('d-error').textContent;
        """, detail_routes(**refusal))

    def test_a_loop_reads_plainly_for_a_parent_and_for_a_child(self):
        error = "adding dependency would create a cycle"
        self.assertEqual(self.refused(error, "d-parent-id", "d-parent-set"),
                         "Cannot set this parent. It would make a loop.")
        self.assertEqual(self.refused(error, "d-child-id", "d-child-add"),
                         "Cannot add this child. It would make a loop.")

    def test_an_unknown_id_names_the_id(self):
        error = 'no issue found matching "nope-123"'
        self.assertEqual(self.refused(error, "d-parent-id", "d-parent-set"), "No bead found with id nope-123.")
        self.assertEqual(self.refused(error, "d-child-id", "d-child-add"), "No bead found with id nope-123.")
        self.assertEqual(self.refused(error, "d-dep-id", "d-dep-add", "typed-id"), "No bead found with id typed-id.")

    def test_a_second_parent_names_the_child(self):
        error = "dm-f6 already has parent dm-p1: remove it first"
        self.assertEqual(self.refused(error, "d-child-id", "d-child-add", "dm-f6"),
                         "dm-f6 already has a parent. Remove it first.")

    def test_any_other_server_text_shows_as_it_is(self):
        self.assertEqual(self.refused("disk full", "d-parent-id", "d-parent-set"), "disk full")

    def test_a_dependency_error_keeps_the_server_text(self):
        for error in ("adding dependency would create a cycle", "an issue cannot depend on itself"):
            self.assertEqual(self.refused(error, "d-dep-id", "d-dep-add"), error)


class BoardLinkFieldErrorTest(PageScriptCase):
    FIELDS = (("d-dep-id", "d-dep-add"), ("d-parent-id", "d-parent-set"), ("d-child-id", "d-child-add"))
    ATTEMPT = r"""
      const [id, button] = data;
      const field = $(id);
      click(document.querySelector('[aria-controls="' + field.closest('.add-form').id + '"]'));
      type(field, 'nope-123');
      click($(button));
      await settle();
      const status = () => [field.getAttribute('aria-invalid'), !$('d-error').hidden];
    """

    def test_id_refusals_mark_and_focus_each_field(self):
        errors = ('no issue found matching "nope-123"', "adding dependency would create a cycle",
                  "an issue cannot depend on itself", "nope-123 already has parent dm-p1")
        for field, button in self.FIELDS:
            for error in errors:
                with self.subTest(field=field, error=error):
                    refused = {"/api/r/demo/dep": {"status": 400, "body": {"error": error}}}
                    result = run_page(page(), OPEN + self.ATTEMPT + r"""
                      return [field.getAttribute('aria-invalid'), document.activeElement.id];
                    """, detail_routes(**refused), [field, button])
                    marked = error != errors[-1] or field == "d-child-id"
                    self.assertEqual(result, ["true" if marked else None, field])

    def test_enter_on_a_refused_id_scrolls_the_field_into_view(self):
        for field, _ in self.FIELDS:
            with self.subTest(field=field):
                result = run_page(page(), OPEN + r"""
                  const field = $(data);
                  click(document.querySelector('[aria-controls="' + field.closest('.add-form').id + '"]'));
                  const scrolls = [];
                  field.scrollIntoView = options => scrolls.push(options.block);
                  type(field, 'nope-123');
                  field.dispatchEvent(new window.KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
                  await settle();
                  return scrolls;
                """, detail_routes(**REFUSE_DEP), field)
                self.assertEqual(result, ["nearest"])

    def test_a_retry_with_an_unrelated_error_or_failed_connection_drops_the_mark(self):
        for field, button in self.FIELDS:
            for connection in (False, True):
                with self.subTest(field=field, connection=connection):
                    result = run_page(page(), OPEN + self.ATTEMPT + r"""
                      const failed = status();
                      routes['/api/r/demo/dep'] = {status: 500, body: {error: 'disk full'}};
                      if (data[2]) {
                        const real = window.fetch;
                        window.fetch = (url, options) => url.endsWith('/dep')
                          ? Promise.reject(new Error('Failed to fetch')) : real(url, options);
                      }
                      click($(button));
                      await settle();
                      return [failed, status(), $('d-error').querySelector('.msg').textContent];
                    """, detail_routes(**REFUSE_DEP), [field, button, connection])
                    self.assertEqual(result, [["true", True], [None, True],
                                              "Failed to fetch" if connection else "disk full"])

    def test_typing_clears_only_its_own_error_and_preserves_focus_and_caret(self):
        for field, button in self.FIELDS:
            with self.subTest(field=field):
                result = run_page(page(), OPEN + self.ATTEMPT + r"""
                  const text = $('d-error').querySelector('.msg').textContent;
                  type($('d-title'), 'Changed title');
                  const other = [status(), $('d-error').querySelector('.msg').textContent === text];
                  field.focus();
                  field.value = 'Fixed';
                  field.setSelectionRange(1, 2);
                  field.dispatchEvent(new window.Event('input', {bubbles: true}));
                  return [other, status(), document.activeElement.id, field.selectionStart, field.selectionEnd];
                """, detail_routes(**REFUSE_DEP), [field, button])
                self.assertEqual(result, [[["true", True], True], [None, False], field, 1, 2])

    def test_typing_in_the_first_field_does_not_hide_a_replacement_error(self):
        result = run_page(page(), OPEN + self.ATTEMPT + r"""
          type($('d-child-id'), 'other-id');
          click($('d-child-add'));
          await settle();
          const text = $('d-error').querySelector('.msg').textContent;
          type(field, 'Fixed');
          return [status(), $('d-error').querySelector('.msg').textContent === text,
                  $('d-child-id').getAttribute('aria-invalid')];
        """, detail_routes(**REFUSE_DEP), ["d-dep-id", "d-dep-add"])
        self.assertEqual(result, [[None, True], True, "true"])

    def test_an_accepted_retry_or_reopening_clears_the_mark(self):
        for field, button in self.FIELDS:
            for action in ("retry", "dm-b2", "dm-a1"):
                with self.subTest(field=field, action=action):
                    result = run_page(page(), OPEN + self.ATTEMPT + r"""
                      const failed = status();
                      if (data[2] === 'retry') {
                        routes['/api/r/demo/dep'] = {body: {}};
                        click($(button));
                      } else {
                        click(card(data[2]));
                      }
                      await settle();
                      return [failed, status(), field.value];
                    """, detail_routes(**REFUSE_DEP), [field, button, action])
                    self.assertEqual(result, [["true", True], [None, False], ""])

    def test_discard_keeps_the_link_error_and_mark(self):
        for field, button in self.FIELDS:
            with self.subTest(field=field):
                result = run_page(page(), OPEN + self.ATTEMPT + r"""
                  const text = $('d-error').querySelector('.msg').textContent;
                  type($('d-title'), 'Changed title');
                  click($('d-cancel-edit'));
                  return [status(), $('d-error').querySelector('.msg').textContent === text, field.value];
                """, detail_routes(**REFUSE_DEP), [field, button])
                self.assertEqual(result, [["true", True], True, "nope-123"])

    def test_a_late_refusal_does_not_mark_a_changed_or_reopened_field(self):
        for field, button in self.FIELDS:
            for action in ("type", "dm-b2", "dm-a1"):
                with self.subTest(field=field, action=action):
                    result = run_page(page(), OPEN + BoardStaleAnswerTest.HOLD + r"""
                      const [id, button, action] = data;
                      const field = $(id);
                      click(document.querySelector('[aria-controls="' + field.closest('.add-form').id + '"]'));
                      holdUrl = '/api/r/demo/dep';
                      type(field, 'nope-123');
                      click($(button));
                      await settle();
                      if (action === 'type') type(field, 'Fixed');
                      else click(card(action));
                      await settle();
                      release();
                      await settle();
                      return field.hasAttribute('aria-invalid');
                    """, detail_routes(**REFUSE_DEP), [field, button, action])
                    self.assertFalse(result)


class BoardFamilyLinkTest(PageScriptCase):
    def test_a_loaded_parent_opens_from_its_chip_without_a_lookup(self):
        loaded = detail_routes()
        loaded["/api/r/demo/show"] = {"body": [{**SHOW[0], "dependencies": [brief("dm-f6", "Parked", "parent-child")]}]}
        result = run_page(page(), OPEN + r"""
          requests.length = 0;
          click($('d-parent').querySelector('.id-link'));
          await settle();
          return {id: $('d-id').textContent, title: $('d-title').value,
                  shows: requests.filter(r => r.url.includes('/show')).map(r => r.url)};
        """, loaded)
        self.assertEqual(result, {"id": "dm-f6", "title": "Parked",
                                  "shows": ["/api/r/demo/show?id=dm-f6&include_dependents=1"]})

    def test_a_bead_the_board_did_not_load_is_read_then_opened(self):
        result = run_page(page(), OPEN + r"""
          requests.length = 0;
          routes['/api/r/demo/show'].body = [{...data, dependencies: [], dependents: []}];
          click($('d-children').querySelector('.id-link'));
          await settle();
          return {id: $('d-id').textContent, heading: $('d-heading').textContent,
                  shows: requests.filter(r => r.url.includes('/show')).map(r => r.url)};
        """, family_routes(), issue("dm-a1.1", "Small part"))
        self.assertEqual(result, {"id": "dm-a1.1", "heading": "dm-a1.1in demo", "shows": [
            "/api/r/demo/show?id=dm-a1.1", "/api/r/demo/show?id=dm-a1.1&include_dependents=1"]})

    def test_a_child_in_another_repo_is_read_from_that_repo(self):
        two = family_routes()
        two["/api/repos"] = {"body": [{"name": "demo", "prefix": "dm"}, {"name": "other", "prefix": "ot"}]}
        two["/api/r/other/list"] = {"body": []}
        two["/api/r/other/ready"] = {"body": []}
        two["/api/r/other/show"] = {"body": [{**SHOW[0], "id": "ot-z9", "title": "Other bead"}]}
        two["/api/r/other/comments"] = {"body": []}
        two["/api/r/demo/show"] = {"body": [{**FAMILY[0], "dependents": [brief("ot-z9", "Other bead", "parent-child")]}]}
        result = run_page(page(), OPEN + r"""
          click($('d-children').querySelector('.id-link'));
          await settle();
          return $('d-id').textContent;
        """, two)
        self.assertEqual(result, "ot-z9")

    def test_parent_and_child_rows_show_the_type_and_dependency_rows_do_not(self):
        result = run_page(page(), OPEN + r"""
          const types = id => [...$(id).querySelectorAll('.rel-type')].map(part => part.textContent.trim());
          return {parent: types('d-parent'), children: types('d-children'), deps: types('d-deps')};
        """, family_routes())
        self.assertEqual(result, {"parent": ["epic"], "children": ["bug"], "deps": []})

    def test_link_rows_keep_metadata_above_the_full_title_and_remove_still_posts(self):
        titles = ["Trial a full report export on the server and check every page",
                  "Exact colour pinning for printed reports (after the proof)"]
        shown = {**FAMILY[0], "dependencies": [dict(SHOW[0]["dependencies"][0], title=titles[0])],
                 "dependents": [brief("dm-a1.1", titles[1], "parent-child", "bug")]}
        result = run_page(page(), OPEN + r"""
          const rows = ['d-deps', 'd-children'].map(id => {
            const row = $(id).firstElementChild;
            return {className: row.className, children: [...row.children].map(el => el.className),
              meta: [...row.firstElementChild.children].map(el => [el.className, el.textContent]),
              title: row.querySelector('.link-title').textContent,
              label: row.querySelector('.link-remove').getAttribute('aria-label'),
              tooltip: row.querySelector('.link-remove').title};
          });
          click($('d-deps').querySelector('.link-remove'));
          await settle();
          return {rows, posts: posts()};
        """, {**family_routes(), "/api/r/demo/show": {"body": [shown]}})
        self.assertEqual(result["rows"], [
            {"className": "link-row", "children": ["link-meta", "link-title"],
             "meta": [["rel-word", "Waits on"], ["chip id-link", "dm-b2"],
                      ["state state-in_progress", "in progress"], ["edit link-remove", "✕"]],
             "title": titles[0], "label": "Remove dependency dm-b2", "tooltip": "Remove"},
            {"className": "link-row", "children": ["link-meta", "link-title"],
             "meta": [["chip id-link", "dm-a1.1"], ["rel-type", "bug"],
                      ["state state-open", "open"], ["edit link-remove", "✕"]],
             "title": titles[1], "label": "Remove child dm-a1.1", "tooltip": "Remove"}])
        self.assertEqual(result["posts"], [dep("remove", "dm-a1", "dm-b2", "blocks")])

    def test_dependency_chip_still_opens_the_bead(self):
        result = run_page(page(), OPEN + r"""
          click($('d-deps').querySelector('.id-link'));
          await settle();
          return $('d-id').textContent;
        """, family_routes())
        self.assertEqual(result, "dm-b2")

    def test_nonblocking_dependency_state_includes_its_type(self):
        shown = {**SHOW[0], "dependencies": [brief("dm-b2", "Related", "related")]}
        result = run_page(page(), OPEN + r"""
          return $('d-deps').querySelector('.state').textContent;
        """, {**detail_routes(), "/api/r/demo/show": {"body": [shown]}})
        self.assertEqual(result, "related, open")

    def test_a_needed_by_row_keeps_its_words_and_gets_a_chip(self):
        dependent = {**FAMILY[0], "dependents": [brief("dm-n5", "Waiting", "blocks")]}
        result = run_page(page(), OPEN + ROWS + r"""
          return [rows('d-deps'), $('d-deps').querySelectorAll('.id-link')[1].textContent,
                  [...$('d-deps').querySelectorAll('.rel-word')].map(el => el.textContent)];
        """, {**family_routes(), "/api/r/demo/show": {"body": [dependent]}})
        self.assertEqual(result, [["Working", "Waiting"],
                                  "dm-n5", ["Waits on", "Needed by"]])

    def test_link_titles_wrap_below_metadata_on_whole_words(self):
        css = page().split("</style>", 1)[0]
        rule = re.search(r"\.link-title\{([^}]*)\}", css).group(1)
        self.assertIn("overflow-wrap:break-word", rule)
        self.assertIn("word-break:normal", rule)
        self.assertNotIn("anywhere", rule)
        self.assertRegex(css, r"#detail ul\.plain li\.link-row\{display:block")
        self.assertNotRegex(css, r"ul\.plain li(?:>span)?\{")
        self.assertNotRegex(css, r"\.rel(?:-title)?\{")

    def test_link_metadata_wraps_and_reserves_space_for_remove(self):
        css = page().split("</style>", 1)[0]
        rules = {
            r"\.link-meta": ("flex-wrap:wrap", "position:relative", "gap:var(--space-1) var(--space-2)",
                            "min-height:28px", "padding-right:calc(28px + var(--space-1))"),
            r"\.link-meta \.rel-word": ("line-height:28px",),
            r"#detail \.link-meta \.id-link": ("min-width:0", "max-width:100%", "white-space:normal",
                                               "text-align:left", "overflow-wrap:anywhere", "line-height:1.3",
                                               "padding-block:var(--space-1)"),
            r"#detail \.link-meta \.link-remove": ("position:absolute", "top:0", "right:0",
                                                   "height:28px", "min-height:28px"),
        }
        for selector, declarations in rules.items():
            rule = re.search(selector + r"\{([^}]*)\}", css).group(1)
            for declaration in declarations:
                self.assertIn(declaration, rule)
        remove = re.search(r"\.link-remove\{([^}]*)\}", css).group(1)
        self.assertNotIn("margin-left", remove)
        self.assertNotIn("margin-right", remove)

    def test_an_unknown_bead_shows_why_it_did_not_open(self):
        result = run_page(page(), OPEN + r"""
          routes['/api/r/demo/show'].body = [];
          click($('d-parent').querySelector('.id-link'));
          await settle();
          return [$('d-error').textContent, $('d-id').textContent];
        """, family_routes())
        self.assertEqual(result, ["No bead found with id dm-p1.", "dm-a1"])


class BoardEnterKeyTest(PageScriptCase):
    def test_enter_in_each_id_field_runs_its_action(self):
        result = run_page(page(), OPEN + r"""
          const enter = field => field.dispatchEvent(new window.KeyboardEvent('keydown', {key: 'Enter', bubbles: true,
            cancelable: true}));
          type($('d-parent-id'), 'dm-f6');
          enter($('d-parent-id'));
          await settle();
          type($('d-child-id'), 'dm-b2');
          enter($('d-child-id'));
          await settle();
          type($('d-dep-id'), 'dm-c3');
          enter($('d-dep-id'));
          await settle();
          return posts().map(p => p.body);
        """, detail_routes())
        self.assertEqual([(body["op"], body["issue"], body["depends_on"], body["type"]) for body in result], [
            ("add", "dm-a1", "dm-f6", "parent-child"), ("add", "dm-b2", "dm-a1", "parent-child"),
            ("add", "dm-a1", "dm-c3", "blocks")])

    def test_another_key_in_an_id_field_sends_nothing(self):
        result = run_page(page(), OPEN + r"""
          type($('d-parent-id'), 'dm-f6');
          $('d-parent-id').dispatchEvent(new window.KeyboardEvent('keydown', {key: 'a', bubbles: true}));
          await settle();
          return posts();
        """, detail_routes())
        self.assertEqual(result, [])


class BoardStaleAnswerTest(PageScriptCase):
    # Wraps fetch so the answers to urls starting with `holdUrl` wait until `release()` runs. The request goes out at once.
    HOLD = r"""
    const real = window.fetch;
    let holdUrl = null;
    const held = [];
    window.fetch = (url, options) => {
      const answer = real(url, options);
      return holdUrl && url.startsWith(holdUrl) ? new Promise(done => held.push(() => done(answer))) : answer;
    };
    const release = () => { holdUrl = null; held.splice(0).forEach(run => run()); };
    const switchRepo = name => {
      $('repo').value = name;
      $('repo').dispatchEvent(new window.Event('change', {bubbles: true}));
    };
    """

    def two_repos(self) -> dict:
        two = routes([issue("dm-a1", "Demo bead")])
        two["/api/repos"] = {"body": [{"name": "demo", "prefix": "dm"}, {"name": "other", "prefix": "ot"}]}
        two["/api/r/other/list"] = {"body": [issue("ot-z9", "Other bead")]}
        two["/api/r/other/ready"] = {"body": []}
        return two

    def test_a_slow_load_of_the_old_repo_is_ignored_after_a_switch(self):
        result = run_page(page(), self.HOLD + r"""
          holdUrl = '/api/r/demo/list';
          switchRepo('demo');
          await settle();
          switchRepo('other');
          await settle();
          release();
          await settle();
          return [...document.querySelectorAll('.card')].map(card => card.dataset.id);
        """, self.two_repos())
        self.assertEqual(result, ["ot-z9"])

    def test_a_poll_answer_of_the_old_repo_does_not_move_the_seq(self):
        result = run_page(page(), self.HOLD + r"""
          holdUrl = '/api/changes';
          await clock.tick(5000);
          switchRepo('demo');
          await settle();
          routes['/api/changes'].body = {seq: 50, issues: []};
          release();
          await settle();
          routes['/api/changes'].body = {seq: 7, issues: []};
          await clock.tick(5000);
          return requests.map(r => r.url).filter(url => url.startsWith('/api/changes'));
        """, self.two_repos())
        # The held poll asked for since=7 on all repos. The next one asks on demo and still from the loaded seq.
        self.assertEqual(result, ["/api/changes?since=7", "/api/changes?since=7&repo=demo"])

    def test_a_slow_old_load_does_not_erase_the_error_of_the_new_repo(self):
        result = run_page(page(), self.HOLD + r"""
          holdUrl = '/api/r/demo/list';
          switchRepo('demo');
          await settle();
          routes['/api/r/other/list'] = {status: 500, body: {error: 'other is down'}};
          switchRepo('other');
          await settle();
          release();
          await settle();
          return {hidden: $('error').hidden, text: $('error').textContent};
        """, self.two_repos())
        self.assertEqual(result, {"hidden": False, "text": "other is down"})

    def test_a_slow_old_load_that_fails_shows_no_error_after_a_switch(self):
        result = run_page(page(), self.HOLD + r"""
          routes['/api/r/demo/list'] = {status: 500, body: {error: 'demo is down'}};
          holdUrl = '/api/r/demo/list';
          switchRepo('demo');
          await settle();
          switchRepo('other');
          await settle();
          release();
          await settle();
          return {hidden: $('error').hidden, cards: [...document.querySelectorAll('.card')].map(card => card.dataset.id)};
        """, self.two_repos())
        self.assertEqual(result, {"hidden": True, "cards": ["ot-z9"]})


class BoardDetailLayoutTest(PageScriptCase):
    def test_sections_and_save_bar_follow_the_layout_order(self):
        result = run_page(page(), r"""
          const inside = (col, id) => $(col).contains($(id));
          return {top: inside('d-top', 'd-title'),
                  side: ['d-status', 'd-type', 'd-priority', 'd-assignee', 'd-labels',
                         'd-parent', 'd-children', 'd-deps', 'd-close'].map(id => inside('d-side', id)),
                  main: ['d-description', 'd-acceptance', 'd-comments', 'd-comment', 'd-events']
                    .map(id => inside('d-main', id)),
                  head: ['d-top', 'd-side', 'd-main', 'd-body'].every(id => !inside(id, 'd-heading')),
                  save: $('d-save').parentElement.parentElement === $('detail') && !inside('d-body', 'd-save'),
                  children: [...$('detail').children].map(el => el.id || el.className),
                  columns: [...document.querySelector('.d-cols').children].map(el => el.id)};
        """, routes())
        self.assertEqual(result, {"top": True, "side": [True] * 9, "main": [True] * 5,
                                  "head": True, "save": True,
                                  "children": ["panel-head", "d-body", "save-bar edit"],
                                  "columns": ["d-top", "d-side", "d-main"]})

    def test_opening_a_bead_scrolls_the_window_to_the_top(self):
        result = run_page(page(), CARD + r"""
          const calls = [];
          window.scrollTo = (...args) => calls.push(args);
          click(card('dm-a1'));
          await settle();
          click(card('dm-b2'));
          await settle();
          return calls;
        """, detail_routes())
        self.assertEqual(result, [[0, 0], [0, 0]])

    def test_description_grows_with_its_text_on_open_and_on_input(self):
        result = run_page(page(), CARD + r"""
          let height = 300;
          Object.defineProperty($('d-description'), 'scrollHeight', {get: () => height});
          click(card('dm-a1'));
          await settle();
          const opened = $('d-description').style.height;
          height = 520;
          $('d-description').dispatchEvent(new window.Event('input', {bubbles: true}));
          return [opened, $('d-description').style.height];
        """, detail_routes())
        self.assertEqual(result, ["300px", "520px"])

    def test_description_resizes_when_another_bead_opens(self):
        result = run_page(page(), CARD + r"""
          let height = 200;
          Object.defineProperty($('d-description'), 'scrollHeight', {get: () => height});
          click(card('dm-a1'));
          await settle();
          click($('d-close-panel'));
          await settle();
          height = 410;
          click(card('dm-a1'));
          await settle();
          return $('d-description').style.height;
        """, detail_routes())
        self.assertEqual(result, "410px")


    def test_description_grows_again_when_the_window_is_resized(self):
        result = run_page(page(), CARD + r"""
          window.requestAnimationFrame = fn => { fn(); return 1; };
          window.cancelAnimationFrame = () => {};
          let height = 300;
          Object.defineProperty($('d-description'), 'scrollHeight', {get: () => height});
          click(card('dm-a1'));
          await settle();
          height = 640;
          window.dispatchEvent(new window.Event('resize'));
          return $('d-description').style.height;
        """, detail_routes())
        self.assertEqual(result, "640px")

    def test_detail_save_bar_floats_at_the_bottom_of_the_window(self):
        rule = re.search(r"#detail \.save-bar\{([^}]*)\}", page()).group(1)
        for part in ("position:sticky", "bottom:var(--space-4)", "width:fit-content",
                     "margin:0 auto var(--space-4)", "background:var(--surface-raised)"):
            self.assertIn(part, rule)

    def test_phone_detail_buttons_keep_44px_touch_targets(self):
        phone = re.findall(r"@media\(max-width:720px\)\{\n(.*?)\n\}", page(), re.S)[-1]
        self.assertIn("#detail .add-link,#detail .head-back{min-height:44px}", phone)
        touch = re.findall(r"@media\(max-width:720px\),\(pointer:coarse\)\{\n(.*?)\n\}", page(), re.S)[-1]
        self.assertIn(".link-meta{min-height:32px;padding-right:44px}", touch)
        self.assertIn(".link-meta .rel-word{line-height:32px}", touch)
        self.assertIn("#detail .link-meta .link-remove{top:-6px;width:44px;height:44px;min-height:44px;"
                      "outline-offset:-2px}", touch)

    def test_detail_small_buttons_have_touch_target_extensions(self):
        self.assertIn(
            '@media(max-width:720px),(pointer:coarse){.add-link,.md-head .edit{position:relative}'
            '.add-link::after,.md-head .edit::after{content:"";position:absolute;inset:auto auto -6px 50%;'
            'width:max(100%,44px);height:44px;transform:translateX(-50%)}}',
            page(),
        )

    def test_create_sticky_bar_children_have_no_scroll_margin(self):
        self.assertIn("#create :is(.panel-head,#c-error,.save-bar) *{scroll-margin-block:0}", page())

    def test_invalid_detail_title_keeps_its_danger_border_on_hover_and_focus(self):
        css = page()
        rule = css.index('#d-title[aria-invalid="true"]{border-color:var(--danger)}')
        # Same weight as the hover and focus rules, so it wins only by coming after them.
        self.assertGreater(rule, css.index("#d-title:focus{"))

    def test_detail_scroll_padding_tracks_the_real_sticky_header_height(self):
        html = page()
        self.assertIn("scroll-padding-top:calc(var(--detail-head-height,0px) + var(--detail-error-height,0px) + var(--space-1))", html)
        self.assertRegex(html, r"html:has\(#detail:not\(\[hidden\]\)\)\{[^}]*scroll-padding-bottom:var\(--space-1\)")
        self.assertIn("#detail :is(.panel-head,#d-error) *{scroll-margin-top:calc((var(--detail-head-height,0px) + var(--detail-error-height,0px) + var(--space-1)) * -1)}", html)
        self.assertIn("#detail #d-error{top:var(--detail-head-height,0px)}", html)
        stub = """
          window.ResizeObserver = class {
            constructor(callback) { window.resizeDetailHead = callback }
            observe(element) { (window.observedBars ||= []).push(element.id || element.className) }
          }
        """
        html = html.replace("<script>", "<script>" + stub + "</script><script>", 1)
        result = run_page(html, OPEN + r"""
          const head = document.querySelector('#detail .panel-head');
          let height = 64;
          head.getBoundingClientRect = () => ({height});
          $('d-error').getBoundingClientRect = () => ({height: 70});
          const heights = [];
          for (const width of [390, 1440]) {
            window.innerWidth = width;
            window.resizeDetailHead();
            heights.push(document.documentElement.style.getPropertyValue('--detail-head-height'));
            height += 48;
            $('d-id').textContent = 'dm-' + 'long-id'.repeat(30);
            window.resizeDetailHead();
            heights.push(document.documentElement.style.getPropertyValue('--detail-head-height'));
          }
          return {heights, observed: window.observedBars,
                  error: document.documentElement.style.getPropertyValue('--detail-error-height')};
        """, detail_routes())
        self.assertEqual(result, {"heights": ["64px", "112px", "112px", "160px"],
                                  "observed": ["panel-head", "d-error"], "error": "70px"})

    def test_tab_brings_a_control_out_from_under_the_top_bar(self):
        result = run_page(page(), OPEN + r"""
          document.querySelector('#detail .panel-head').getBoundingClientRect = () => ({bottom: 80});
          const title = $('d-title');
          let scrolls = 0;
          title.scrollIntoView = () => scrolls++;
          const counts = [];
          for (const [top, key] of [[34, 'Tab'], [34, 'a'], [120, 'Tab']]) {
            title.getBoundingClientRect = () => ({top, bottom: 200});
            title.dispatchEvent(new window.KeyboardEvent('keyup', {key, bubbles: true}));
            counts.push(scrolls);
          }
          // Clear of the top bar but under the error bar.
          $('d-error').getBoundingClientRect = () => ({bottom: 150});
          title.dispatchEvent(new window.KeyboardEvent('keyup', {key: 'Tab', bubbles: true}));
          counts.push(scrolls);
          return counts;
        """, detail_routes())
        self.assertEqual(result, [1, 1, 1, 2])

    def test_tab_brings_a_control_away_from_the_window_bottom(self):
        result = run_page(page(), OPEN + r"""
          document.querySelector('#detail .panel-head').getBoundingClientRect = () => ({bottom: 80});
          const title = $('d-title');
          const scrolls = [];
          title.scrollIntoView = options => scrolls.push(options);
          const counts = [];
          for (const [bottom, key] of [[-5, 'Tab'], [-4, 'Tab'], [0, 'Tab'], [20, 'Tab'], [0, 'a']]) {
            title.getBoundingClientRect = () => ({top: 120, bottom: window.innerHeight + bottom});
            title.dispatchEvent(new window.KeyboardEvent('keyup', {key, bubbles: true}));
            counts.push(scrolls.length);
          }
          return {counts, scrolls};
        """, detail_routes())
        self.assertEqual(result, {"counts": [0, 0, 1, 2, 2], "scrolls": [{"block": "nearest"}] * 2})

    def test_tab_brings_a_control_out_from_under_the_save_bar(self):
        result = run_page(page(), OPEN + r"""
          document.querySelector('#detail .panel-head').getBoundingClientRect = () => ({bottom: 80});
          const save = document.querySelector('#detail .save-bar');
          save.getBoundingClientRect = () => ({top: 300, left: 100, right: 400});
          const title = $('d-title');
          const scrolls = [];
          window.scrollBy = (x, y) => scrolls.push(y);
          for (const [hidden, top, bottom, left, right] of [
              [false, 200, 296, 90, 200], [false, 200, 310, 90, 200], [false, 200, 310, 500, 600],
              [false, 200, 310, 0, 96], [false, 90, 500, 90, 200], [true, 200, 310, 90, 200]]) {
            save.hidden = hidden;
            title.getBoundingClientRect = () => ({top, bottom, left, right});
            title.dispatchEvent(new window.KeyboardEvent('keyup', {key: 'Tab', bubbles: true}));
          }
          return scrolls;
        """, detail_routes())
        self.assertEqual(result, [14, 6])

    def test_description_has_no_height_cap(self):
        self.assertNotRegex(page(), r"#d-description[^{]*\{[^}]*max-height")

BOARD_URL = "http://127.0.0.1:8790/board"

LOOK = r"""
const look = () => ({hidden: $('detail').hidden, id: $('d-id').textContent,
  hash: window.location.hash, backdrop: $('backdrop').hidden});
"""


class BoardFullScreenTest(PageScriptCase):
    def test_card_click_and_enter_open_full_screen_with_a_history_entry(self):
        for action in ["click(card('dm-a1'))", "card('dm-a1').dispatchEvent(new window.KeyboardEvent('keydown', "
                       "{key: 'Enter', bubbles: true}))"]:
            with self.subTest(action=action):
                result = run_page(page(), CARD + LOOK + r"""
                  const length = window.history.length;
                """ + action + r""";
                  await settle();
                  return {...look(), added: window.history.length - length, state: window.history.state,
                          focus: document.activeElement.id};
                """, detail_routes())
                self.assertEqual(result, {"hidden": False, "id": "dm-a1", "hash": "#bead=dm-a1",
                                          "backdrop": True, "added": 1, "state": {"boardFull": True},
                                          "focus": "d-heading"})

    def test_a_second_card_opened_behind_a_bead_reuses_its_history_entry(self):
        result = run_page(page(), OPEN + LOOK + r"""
          const length = window.history.length;
          click(card('dm-a1'));
          await settle();
          const added = window.history.length - length;
          click($('d-close-panel'));
          await settle();
          return {...look(), added};
        """, detail_routes())
        self.assertEqual(result, {"hidden": True, "id": "dm-a1", "hash": "", "backdrop": True, "added": 0})

    def test_close_escape_and_back_return_to_the_board_and_focus_the_card(self):
        for action in ["click($('d-close-panel'))", "document.dispatchEvent(new window.KeyboardEvent('keydown', "
                       "{key: 'Escape', bubbles: true}))", "window.history.back()"]:
            with self.subTest(action=action):
                result = run_page(page(), OPEN + LOOK + action + r""";
                  await settle();
                  return {...look(), focused: document.activeElement === card('dm-a1'), url: window.location.href};
                """, detail_routes())
                self.assertEqual(result, {"hidden": True, "id": "dm-a1", "hash": "", "backdrop": True,
                                          "focused": True, "url": BOARD_URL})

    def test_forward_after_back_shows_the_bead_full_screen_again(self):
        result = run_page(page(), OPEN + LOOK + r"""
          window.history.back();
          await settle();
          window.history.forward();
          await settle();
          return look();
        """, detail_routes())
        self.assertEqual(result, {"hidden": False, "id": "dm-a1", "hash": "#bead=dm-a1", "backdrop": True})

    def test_load_with_a_bead_hash_opens_it_and_close_replaces_the_url(self):
        result = run_page(page(), CARD + LOOK + r"""
          const loaded = {...look(), search: window.location.search};
          const length = window.history.length;
          click($('d-close-panel'));
          await settle();
          return {loaded, left: {...look(), url: window.location.href, added: window.history.length - length,
                                 focused: document.activeElement === card('dm-a1')}};
        """, detail_routes(), url=BOARD_URL + "?repo=demo#bead=dm-a1")
        self.assertEqual(result["loaded"], {"hidden": False, "id": "dm-a1", "hash": "#bead=dm-a1",
                                            "backdrop": True, "search": "?repo=demo"})
        self.assertEqual(result["left"], {"hidden": True, "id": "dm-a1", "hash": "", "backdrop": True,
                                          "url": BOARD_URL + "?repo=demo", "added": 0, "focused": True})

    def test_load_with_a_bead_the_board_did_not_load_reads_it_from_its_repo(self):
        # dm-z8 is not in the list answer, so only its repo knows it.
        elsewhere = {**SHOW[0], "id": "dm-z8", "title": "Elsewhere"}
        result = run_page(page(), LOOK + r"""
          return {...look(), shows: requests.filter(r => r.url.includes('/show')).map(r => r.url)};
        """, {**detail_routes(), "/api/r/demo/show": {"body": [elsewhere]}}, url=BOARD_URL + "#bead=dm-z8")
        self.assertEqual(result, {"hidden": False, "id": "dm-z8", "hash": "#bead=dm-z8", "backdrop": True,
                                  "shows": ["/api/r/demo/show?id=dm-z8", "/api/r/demo/show?id=dm-z8&include_dependents=1"]})

    def test_load_with_an_unknown_bead_shows_why_and_clears_the_hash(self):
        result = run_page(page(), LOOK + r"""
          return {...look(), error: $('error').textContent, shown: !$('error').hidden, url: window.location.href};
        """, {**detail_routes(), "/api/r/demo/show": {"body": []}}, url=BOARD_URL + "?repo=demo#bead=dm-zz9")
        self.assertEqual(result, {"hidden": True, "id": "", "hash": "", "backdrop": True,
                                  "error": "No bead found with id dm-zz9.", "shown": True,
                                  "url": BOARD_URL + "?repo=demo"})

    def test_a_linked_chip_replaces_the_hash_and_one_back_or_close_returns_to_the_original_card(self):
        for action in ["window.history.back()", "click($('d-close-panel'))"]:
            with self.subTest(action=action):
                result = run_page(page(), OPEN + LOOK + r"""
                  const length = window.history.length;
                  click($('d-deps').querySelector('.id-link'));
                  await settle();
                  const linked = {...look(), added: window.history.length - length, state: window.history.state};
                """ + action + r""";
                  await settle();
                  return {linked, closed: $('detail').hidden, hash: window.location.hash,
                          focused: document.activeElement === card('dm-a1')};
                """, family_routes())
                self.assertEqual(result, {"linked": {"hidden": False, "id": "dm-b2",
                                                     "hash": "#bead=dm-b2", "backdrop": True, "added": 0,
                                                     "state": {"boardFull": True}},
                                          "closed": True, "hash": "", "focused": True})

    def test_full_screen_uses_the_window_scrollbar_and_two_wide_columns(self):
        css = page().split("</style>", 1)[0]
        self.assertRegex(css, r"#detail\{position:static;[^}]*min-height:100vh")
        self.assertIn("body:has(#detail:not([hidden]))>:not(#detail,#viewer){display:none}", css)
        self.assertIn("body:has(#detail:not([hidden])){height:auto;display:block", css)
        self.assertIn("html:has(#detail:not([hidden])){height:auto;scroll-padding-top:", css)
        wide = re.search(r"@media\(min-width:901px\)\{(.*?)\n\}", css, re.S).group(1)
        for part in ('grid-template-columns:minmax(0,1fr) 340px',
                     'grid-template-areas:"top side" "main side"', 'grid-template-rows:auto 1fr',
                     'column-gap:var(--space-6)'):
            self.assertIn(part, wide)
        self.assertRegex(wide, r"#d-side\{position:static;[^}]*overflow:visible")
        for selector, rule in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
            if re.search(r"#(?:detail|d-body|d-side)(?![\w-])", selector):
                self.assertNotRegex(rule, r"overflow(?:-y)?:\s*(?:auto|scroll)|max-height")
        self.assertRegex(css, r"\.panel\{position:fixed;[^}]*overflow-y:auto")
        self.assertRegex(css, r"#detail \.panel-head\{position:sticky;top:0")

SIGNAL = issue("dm-s1", "Blocked on review", issue_type="signal", ephemeral=True,
               labels=["role:developer", "source:blocked"])
READS = "requests.map(r => r.url).filter(url => url.includes('/list') || url.startsWith('/api/changes'))"


class BoardSignalsTest(PageScriptCase):
    def test_header_has_no_signals_control(self):
        result = run_page(page(), """
          return ['f-signals', 'signals-info', 'signals-note'].map(id => !!document.getElementById(id));
        """, routes())
        self.assertEqual(result, [False, False, False])

    def test_info_icons_and_human_toggle_have_phone_and_coarse_touch_targets(self):
        css = page().split("</style>", 1)[0]
        media = re.search(r"@media\(max-width:720px\),\(pointer:coarse\)\{#detail \.human-toggle\{([^}]*)\}([^{}]+)\{([^}]*)\}\}", css)
        self.assertIsNotNone(media)
        self.assertIn("min-height:44px", media.group(1))
        self.assertEqual(media.group(2).split(","), ["#d-human-info", "#d-human-info:hover"])
        self.assertIn("width:44px", media.group(3))
        self.assertIn("height:44px", media.group(3))
        self.assertRegex(css, r"#d-human-info,#d-human-info:hover\{[^}]*width:28px;height:28px")

    def test_nothing_asks_for_ephemeral_items_and_a_saved_signals_toggle_is_ignored(self):
        for saved in ("1", "0"):
            with self.subTest(saved=saved):
                stored = page().replace("<script>", "<script>localStorage.setItem('bd-lite-board-signals', '" +
                                        saved + "');</script><script>", 1)
                result = run_page(stored, f"""
                  await clock.tick(5000);
                  return {{urls: {READS}, cards: document.querySelectorAll('.card').length,
                          pressed: $('needs-you').getAttribute('aria-pressed'), error: $('error').hidden}};
                """, routes([*ISSUES, SIGNAL]))
                self.assertEqual((result["cards"], result["pressed"], result["error"]), (4, "false", True))
                self.assertEqual(len(result["urls"]), 3)
                self.assertFalse(any("include_ephemeral" in url for url in result["urls"]))

    def test_the_poll_drops_an_ephemeral_signal(self):
        signal = dict(SIGNAL, repo="demo")
        result = run_page(page(), """
          routes['/api/changes'].body = data;
          await clock.tick(5000);
          return document.querySelectorAll('.card').length;
        """, routes(), {"seq": 8, "issues": [signal]})
        self.assertEqual(result, 4)

    def test_a_signal_that_is_not_ephemeral_still_shows_its_chips(self):
        plain = dict(SIGNAL, ephemeral=False)
        result = run_page(page(), """
          const card = [...document.querySelectorAll('.card')].find(element => element.dataset.id === 'dm-s1');
          return {chips: [...card.querySelectorAll('.chip')].map(chip => chip.textContent),
                  meta: [...card.querySelectorAll('.meta span')].map(item => item.textContent)};
        """, routes([*ISSUES, plain]))
        self.assertEqual(result, {"chips": ["signal", "developer", "blocked"], "meta": ["P2", "dm-s1"]})

    def test_a_link_to_a_signal_opens_it_from_its_repo(self):
        result = run_page(page(), LOOK + r"""
          return {...look(), cards: document.querySelectorAll('.card').length};
        """, {**detail_routes(), "/api/r/demo/show": {"body": [dict(SIGNAL, repo="demo")]}}, url=BOARD_URL + "#bead=dm-s1")
        self.assertEqual((result["hidden"], result["id"], result["hash"]), (False, "dm-s1", "#bead=dm-s1"))


def beads_repo_routes() -> dict:
    """Two repos, with `other` in beads mode on the server."""
    two = detail_routes()
    two["/api/repos"] = {"body": [{"name": "demo", "prefix": "dm"}, {"name": "other", "prefix": "ot"}]}
    two["/api/settings"] = {"body": {"writable": True, "board_actor": "board", "beads_repos": ["other"], "seq": 7}}
    two["/api/r/other/list"] = {"body": [issue("ot-z9", "Other bead")]}
    two["/api/r/other/ready"] = {"body": []}
    two["/api/r/other/show"] = {"body": [issue("ot-z9", "Other bead")]}
    two["/api/r/other/comments"] = {"body": []}
    two["/api/r/other/events"] = {"body": []}
    return two


class BeadsRepoTest(PageScriptCase):
    def test_a_beads_repo_reads_as_read_only_and_a_tracker_repo_does_not(self):
        result = run_page(page(), r"""
          const view = () => ({banner: $('banner').hidden, readonly: document.body.classList.contains('readonly')});
          const all = view();
          for (const name of ['other', 'demo']) {
            $('repo').value = name;
            $('repo').dispatchEvent(new window.Event('change', {bubbles: true}));
            await settle();
            all[name] = view();
          }
          return all;
        """, beads_repo_routes())
        self.assertEqual(result, {"banner": True, "readonly": False, "other": {"banner": False, "readonly": True},
                                  "demo": {"banner": True, "readonly": False}})

    def test_in_all_repos_the_open_bead_follows_its_own_repo(self):
        result = run_page(page(), CARD + r"""
          const panel = () => ({note: $('d-readonly-note').hidden, title: $('d-title').disabled,
                                readonly: document.body.classList.contains('readonly')});
          click(card('ot-z9'));
          await settle();
          const other = panel();
          click($('d-close-panel'));
          click(card('dm-a1'));
          await settle();
          return {other, demo: panel()};
        """, beads_repo_routes())
        self.assertEqual(result, {"other": {"note": False, "title": True, "readonly": True},
                                  "demo": {"note": True, "title": False, "readonly": False}})

    def test_the_create_panel_offers_only_writable_repos(self):
        result = run_page(page(), r"""
          click($('new'));
          return [...$('c-repo').options].map(option => option.value);
        """, beads_repo_routes())
        self.assertEqual(result, ["", "demo"])


class BoardReadyTest(PageScriptCase):
    def test_ready_uses_server_membership_and_sorts_oldest_first(self):
        beads = [issue("dm-a1", "Ready", created_at="2026-10-12T09:00:00Z"),
                 issue("dm-b2", "Open with blockers"),
                 issue("dm-f6", "Woken", status="deferred", defer_until="2026-10-01T00:00:00Z"),
                 issue("dm-p1", "Urgent", priority=1),
                 issue("dm-r1", "Ranked", rank=1), issue("dm-r2", "Ranked later", rank=2),
                 issue("dm-z9", "Same age")]
        answers = routes(beads)
        answers["/api/r/demo/ready"] = {"body": [bead for bead in beads if bead["id"] != "dm-b2"]}
        result = run_page(page(), COLUMNS + r"""
          return {columns, counts: [$('count-ready').textContent, $('nav-ready').textContent],
                  ready: requests.filter(r => r.url.includes('/ready')).map(r => r.url)};
        """, answers)
        self.assertEqual(result["columns"]["open"], ["dm-b2"])
        self.assertEqual(result["columns"]["deferred"], [])
        self.assertEqual(result["columns"]["ready"], ["dm-p1", "dm-r1", "dm-r2", "dm-f6", "dm-z9", "dm-a1"])
        self.assertEqual(result["counts"], ["6", "6"])
        self.assertEqual(result["ready"], ["/api/r/demo/ready?limit=0"])

    def test_poll_moves_cards_when_only_their_ready_membership_changes(self):
        answers = routes()
        answers["/api/r/demo/ready"] = {"body": [ISSUES[5]]}
        result = run_page(page(), CARD + r"""
          const lane = id => card(id).closest('.col').dataset.status;
          const before = [lane('dm-a1'), lane('dm-f6')];
          routes['/api/r/demo/ready'].body = [{id: 'dm-a1'}];
          routes['/api/changes'].body = {seq: 8, issues: [{...data, repo: 'demo'}]};
          sources[0].change('{"seq":8}');
          await settle();
          return {before, after: [lane('dm-a1'), lane('dm-f6')],
                  reads: requests.filter(r => r.url.includes('/ready')).length};
        """, answers, ISSUES[1])
        self.assertEqual(result, {"before": ["open", "ready"], "after": ["ready", "deferred"], "reads": 2})

    def test_ready_refetch_from_an_old_generation_is_ignored(self):
        result = run_page(page(), BoardStaleAnswerTest.HOLD + r"""
          routes['/api/changes'].body = {seq: 99, issues: [{...data, repo: 'demo'}]};
          routes['/api/r/demo/ready'].body = [{id: 'dm-a1'}];
          holdUrl = '/api/r/demo/ready';
          sources[0].change('{"seq":99}');
          await settle();
          switchRepo('other');
          await settle();
          release();
          await settle();
          return {ids: [...document.querySelectorAll('.card')].map(card => card.dataset.id),
                  ready: page('[...state.ready]'), seq: page('state.seq')};
        """, BoardStaleAnswerTest().two_repos(), ISSUES[0])
        self.assertEqual(result, {"ids": ["ot-z9"], "ready": [], "seq": 7})

    def test_ready_detail_keeps_the_real_status(self):
        answers = detail_routes(**{"/api/r/demo/ready": {"body": [ISSUES[0]]}})
        result = run_page(page(), OPEN + r"""
          const status = $('d-status').value;
          $('d-status').dispatchEvent(new window.Event('change', {bubbles: true}));
          await settle();
          return {status, options: [...$('d-status').options].map(option => option.value), posts: posts()};
        """, answers)
        self.assertEqual(result, {"status": "open", "options": ["deferred", "open", "in_progress", "blocked", "closed"],
                                  "posts": []})

    def test_drop_on_ready_opens_an_in_progress_bead(self):
        posts = run_page(page(), DRAG + "return posts.map(p => [p.url, p.body.set]);", write_routes(),
                         {"id": "dm-b2", "to": "ready"})
        self.assertEqual(posts[0], ["/api/r/demo/update", {"status": "open"}])

    def test_drop_between_open_and_ready_sends_no_write_for_an_open_bead(self):
        for ready, target in [([ISSUES[0]], "open"), ([], "ready")]:
            answers = write_routes(**{"/api/r/demo/ready": {"body": ready}})
            posts = run_page(page(), DRAG + "return posts;", answers, {"id": "dm-a1", "to": target})
            self.assertEqual(posts, [])

    def test_a_woken_deferred_bead_reopens_on_a_drop(self):
        for target in ["open", "ready"]:
            answers = write_routes(**{"/api/r/demo/ready": {"body": [ISSUES[5]]}})
            posts = run_page(page(), DRAG + "return posts.map(p => p.url);", answers, {"id": "dm-f6", "to": target})
            self.assertEqual(posts, ["/api/r/demo/reopen", "/api/r/demo/reorder"])

    def test_ready_can_be_reordered(self):
        answers = write_routes(**{"/api/r/demo/ready": {"body": [ISSUES[0], issue("dm-z9", "Other ready")]}})
        answers["/api/r/demo/list"]["body"] = [ISSUES[0], issue("dm-z9", "Other ready")]
        posts = run_page(page(), DRAG + "return posts.map(p => [p.url, p.body.ids]);", answers,
                         {"id": "dm-a1", "to": "ready"})
        self.assertEqual(posts, [["/api/r/demo/reorder", ["dm-z9", "dm-a1"]]])


class BoardAvatarTest(PageScriptCase):
    def test_avatars_show_initials_and_keep_the_full_name(self):
        names = ["Claude", "Tracker dev Ada", "A" * 60, "  @Tracker #dev Ada", "<img src=x>"]
        beads = [issue(f"dm-a{i}", "Assigned", assignee=name) for i, name in enumerate(names)]
        result = run_page(page(), CARD + r"""
          const avatars = data.map((name, i) => {
            const avatar = card('dm-a' + i).querySelector('.who .avatar');
            return [avatar.textContent, avatar.title, avatar.getAttribute('aria-label'), avatar.getAttribute('role')];
          });
          return {avatars, empty: card('dm-no').querySelectorAll('.avatar').length,
                  images: document.querySelectorAll('.card img').length};
        """, routes([*beads, issue("dm-no", "Unassigned")]), names)
        self.assertEqual(result["avatars"], [[initials, name, name, "img"]
                                            for initials, name in zip(["CL", "TD", "AA", "TD", "IS"], names)])
        self.assertEqual((result["empty"], result["images"]), (0, 0))

    def test_avatar_colours_are_stable_and_readable(self):
        result = run_page(page(), r"""
          return page("['Claude', 'Claude', 'Ada'].map(name => avatarFor(name).style.backgroundColor)");
        """, routes())
        self.assertEqual(result[0], result[1])
        self.assertNotEqual(result[0], result[2])
        self.assertRegex(page(), r"\.avatar\{[^}]*color:#FFFFFF\}")
        palette = ["AF3029", "BC5215", "66800B", "24837B", "205EA6", "5E409D"]

        def luminance(colour):
            channels = [int(colour[i:i + 2], 16) / 255 for i in (0, 2, 4)]
            linear = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in channels]
            return sum(value * weight for value, weight in zip(linear, [0.2126, 0.7152, 0.0722]))

        for colour in palette:
            self.assertGreaterEqual((luminance("FFFFFF") + 0.05) / (luminance(colour) + 0.05), 4.5)


def test_lane_arrows():
    html = page()
    assert "‹" not in html and "›" not in html
    arrow = r'<svg aria-hidden="true" width="20"[^>]*><path d="M(?:9 5l7 7-7 7|15 5l-7 7 7 7)"></path></svg>'
    assert len(re.findall(arrow, html)) == 4
    assert len(re.findall(r'<button[^>]* class="rail"[^>]*>' + arrow + '<span class="rail-name">', html)) == 2
    assert '<span class="lane-name" id="closed-name">Closed, 7 days</span>' in html
    assert ".rail:hover:not(:disabled){background:var(--soft)}" in html.split("</style>", 1)[0]


class BoardRailTest(PageScriptCase):
    def test_rails_start_folded_with_counts_and_toggle_focus(self):
        result = run_page(page(), r"""
          const look = status => {
            const section = $('col-' + status).closest('.col');
            return [section.classList.contains('folded'), section.querySelector('.rail').getAttribute('aria-expanded'),
                    $('rail-' + status).textContent];
          };
          const before = ['deferred', 'closed'].map(look);
          const rail = document.querySelector('.rail[data-fold="deferred"]');
          const fold = document.querySelector('.fold[data-fold="deferred"]');
          const scrolled = [];
          $('col-deferred').closest('.col').scrollIntoView = options => scrolled.push(options);
          click(rail);
          const opened = [look('deferred'), document.activeElement === fold, scrolled];
          const stored = window.localStorage.getItem('bd-lite-board-folds');
          click(fold);
          return {before, opened, folded: [look('deferred'), document.activeElement === rail], stored,
                  saved: window.localStorage.getItem('bd-lite-board-folds')};
        """, routes())
        self.assertEqual(result, {"before": [[True, "false", "1"], [True, "false", "1"]],
                                  "opened": [[False, "true", "1"], True, [{"block": "nearest", "inline": "nearest"}]], "folded": [[True, "false", "1"], True],
                                  "stored": '{"deferred":false,"closed":true}',
                                  "saved": '{"deferred":true,"closed":true}'})
        stored_page = page().replace("<script>", "<script>localStorage.setItem('bd-lite-board-folds', '" +
                                     result["stored"] + "');</script><script>", 1)
        loaded = run_page(stored_page, r"""
          return ['deferred', 'closed'].map(status => $('col-' + status).closest('.col').classList.contains('folded'));
        """, routes())
        self.assertEqual(loaded, [False, True])

    def test_invalid_or_blocked_storage_keeps_both_rails_folded(self):
        for setup in ["localStorage.setItem('bd-lite-board-folds', 'broken')",
                      "Object.defineProperty(window, 'localStorage', {get() { throw new Error('blocked'); }})"]:
            html = page().replace("<script>", "<script>" + setup + "</script><script>", 1)
            result = run_page(html, r"""
              click(document.querySelector('.rail[data-fold="deferred"]'));
              click(document.querySelector('.fold[data-fold="deferred"]'));
              return document.querySelectorAll('.col.folded').length;
            """, routes())
            self.assertEqual(result, 2)

    def test_drop_on_a_folded_rail_moves_without_ranking(self):
        posts = run_page(page(), DRAG + "return {posts, marker: $('drop-marker').hidden};", write_routes(),
                         {"id": "dm-a1", "at": '.rail[data-fold="deferred"]'})
        self.assertTrue(posts["marker"])
        self.assertEqual([post["url"] for post in posts["posts"]], ["/api/r/demo/defer"])

    def test_tablet_header_keeps_filters_on_a_full_width_second_row(self):
        tablet = page().split("@media(721px<=width<=1420px){", 1)[1].split("@media", 1)[0]
        self.assertRegex(tablet, r"#filters\{[^}]*order:1")
        self.assertRegex(tablet, r"#filters\{[^}]*flex-basis:100%")
        self.assertRegex(tablet, r"#f-text\{[^}]*flex:1")

    def test_phone_header_gives_the_repo_select_its_own_row(self):
        phone = page().split("@media(max-width:720px){", 1)[1].split("@media", 1)[0]
        # Rows: title and New bead, repo, search with Needs you, label with type and priority. No sideways scrolling.
        for rule in ("#repo{grid-area:2/1/3/-1;", "#filters{display:contents}", "#f-text{grid-area:3/1/4/4;",
                     "#needs-you{grid-area:3/4}", "#filters #f-label{grid-area:4/1/5/3;", "#f-type{grid-area:4/3}",
                     "#f-priority{grid-area:4/4}", "#new{grid-area:1/4;"):
            self.assertIn(rule, phone)
        self.assertNotIn("overflow-x:auto", phone.split("#colnav", 1)[0])

    def test_tablet_header_lets_the_repo_select_shrink_so_new_bead_stays_on_row_one(self):
        tablet = page().split("@media(721px<=width<=1420px){", 1)[1].split("\n}", 1)[0]
        # A flex line wraps by each item's basis, so the select needs a small basis, not only min-width:0.
        self.assertIn("#repo{flex:0 1 12rem;min-width:0}", tablet)
        self.assertIn("#f-text{flex:1 1 0;min-width:6rem}", tablet)

    def test_tablet_scrolls_lanes_and_phone_ignores_folds(self):
        css = page()
        self.assertIn("@media(max-width:720px){", css)
        self.assertNotIn("max-width:900px", css)
        self.assertRegex(css, r"\.board\{[^}]*display:flex;overflow-x:auto")
        self.assertRegex(css, r"\.col\{[^}]*flex:1 1 0;min-width:220px")
        self.assertRegex(css, r"\.col\.folded\{flex:none;min-width:0;width:calc\(var\(--space-6\) \+ var\(--space-2\)\)")
        phone = css.split("@media(max-width:720px){", 1)[1]
        self.assertIn(".col .rail,.col.folded .rail,.col .fold{display:none}", phone)
        self.assertIn(".col.folded .cards{display:flex}", phone)


HUMAN_ISSUES = [issue("dm-a1", "Asks the user", labels=["human", "ui"]), issue("dm-b2", "Agent work", labels=["ui"])]

# jsdom has no popover API, so the note gets a stand-in that keeps its open state and counts hides.
NOTE = r"""
const note = $('d-human-note');
let noteOpen = false;
let hides = 0;
note.matches = selector => selector === ':popover-open' ? noteOpen : window.Element.prototype.matches.call(note, selector);
note.hidePopover = () => { noteOpen = false; hides += 1; };
"""


class HumanBoxTest(PageScriptCase):
    def human_routes(self, **overrides) -> dict:
        return detail_routes(**{"/api/r/demo/list": {"body": HUMAN_ISSUES}, **overrides})

    def test_the_box_shows_the_label_and_the_labels_field_leaves_it_out(self):
        result = run_page(page(), CARD + r"""
          const seen = id => {
            click(card(id));
            return settle().then(() => ({box: $('d-human').checked, labels: $('d-labels').value}));
          };
          return [await seen('dm-a1'), await seen('dm-b2')];
        """, self.human_routes())
        self.assertEqual(result, [{"box": True, "labels": "ui"}, {"box": False, "labels": "ui"}])

    def test_the_row_sits_between_assignee_and_labels_and_the_icon_is_outside_the_label(self):
        result = run_page(page(), r"""
          const fields = [...$('d-side').querySelectorAll('.field')].map(field => field.querySelector('input, select')?.id);
          return {order: fields.slice(fields.indexOf('d-assignee'), fields.indexOf('d-labels') + 1),
                  text: $('d-human').closest('label').textContent.trim(),
                  iconInLabel: !!$('d-human-info').closest('label'),
                  target: $('d-human-info').getAttribute('popovertarget'),
                  note: $('d-human-note').hasAttribute('popover'), noteText: $('d-human-note').textContent};
        """, routes())
        self.assertEqual(result, {"order": ["d-assignee", "d-human", "d-labels"], "text": "For human",
                                  "iconInLabel": False, "target": "d-human-note", "note": True,
                                  "noteText": "A person must answer or act on this item. Agents leave it alone."})

    def test_saving_the_labels_field_keeps_human_as_it_was(self):
        result = run_page(page(), CARD + r"""
          const saves = [];
          for (const [id, text] of [['dm-a1', 'ui, docs'], ['dm-b2', 'ui, human']]) {
            click(card(id));
            await settle();
            type($('d-labels'), text);
            saves.push(!$('d-save').closest('.save-bar').hidden);
            click($('d-save'));
            await settle();
          }
          const sent = requests.filter(r => r.method === 'POST').map(r => [r.body.add_labels, r.body.remove_labels]);
          return {saves, sent};
        """, self.human_routes())
        # Typing human into the field is no change, so the second bead has nothing to save.
        self.assertEqual(result, {"saves": [True, False], "sent": [[["docs"], []]]})

    def test_ticking_and_unticking_send_the_label_and_the_box_follows_the_server(self):
        result = run_page(page(), CARD + r"""
          click(card('dm-b2'));
          await settle();
          const box = $('d-human');
          box.checked = true;
          routes['/api/changes'] = {body: {seq: 8, issues: [{...data, labels: ['human', 'ui']}]}};
          box.dispatchEvent(new window.Event('change', {bubbles: true}));
          const busy = box.disabled;
          await settle();
          const afterTick = box.checked;
          box.checked = false;
          routes['/api/changes'] = {body: {seq: 9, issues: [{...data, labels: ['ui']}]}};
          box.dispatchEvent(new window.Event('change', {bubbles: true}));
          await settle();
          const sent = requests.filter(r => r.method === 'POST').map(r => ({url: r.url, set: r.body.set,
            add: r.body.add_labels, remove: r.body.remove_labels, ids: r.body.ids}));
          return {busy, afterTick, afterUntick: box.checked, enabled: !box.disabled, sent,
                  labels: $('d-labels').value, saveBar: $('d-save').closest('.save-bar').hidden};
        """, self.human_routes(), dict(HUMAN_ISSUES[1], repo="demo"))
        self.assertEqual(result, {"busy": True, "afterTick": True, "afterUntick": False, "enabled": True,
                                  "labels": "ui", "saveBar": True, "sent": [
                                      {"url": "/api/r/demo/update", "set": {}, "add": ["human"], "remove": [],
                                       "ids": ["dm-b2"]},
                                      {"url": "/api/r/demo/update", "set": {}, "add": [], "remove": ["human"],
                                       "ids": ["dm-b2"]}]})

    def test_a_refused_tick_shows_the_error_and_puts_the_box_back(self):
        refused = self.human_routes(**{"/api/r/demo/update": {"status": 400, "body": {
            "error": "a human bead needs a step shape"}}})
        result = run_page(page(), CARD + r"""
          click(card('dm-b2'));
          await settle();
          const box = $('d-human');
          box.checked = true;
          box.dispatchEvent(new window.Event('change', {bubbles: true}));
          await settle();
          return {checked: box.checked, enabled: !box.disabled, error: $('d-error').textContent};
        """, refused)
        self.assertEqual(result, {"checked": False, "enabled": True, "error": "a human bead needs a step shape"})

    def test_a_poll_during_the_write_does_not_flick_the_box_back(self):
        result = run_page(page(), CARD + NOTE + r"""
          click(card('dm-b2'));
          await settle();
          const box = $('d-human');
          let release;
          const held = new Promise(done => { release = done; });
          const fetch = window.fetch;
          window.fetch = (url, options) => url.endsWith('/update') ? held.then(() => fetch(url, options)) : fetch(url, options);
          box.checked = true;
          box.dispatchEvent(new window.Event('change', {bubbles: true}));
          routes['/api/changes'] = {body: {seq: 8, issues: [{...data, title: 'Renamed'}]}};
          await clock.tick(60000);
          const during = box.checked;
          routes['/api/changes'] = {body: {seq: 9, issues: [{...data, title: 'Renamed', labels: ['human', 'ui']}]}};
          release();
          await settle();
          return {during, after: box.checked};
        """, self.human_routes(), dict(HUMAN_ISSUES[1], repo="demo"))
        self.assertEqual(result, {"during": True, "after": True})

    def test_the_box_is_off_on_a_read_only_tracker(self):
        result = run_page(page(), CARD + r"""
          click(card('dm-a1'));
          await settle();
          return $('d-human').disabled;
        """, detail_routes(**{"/api/r/demo/list": {"body": HUMAN_ISSUES},
                              "/api/settings": {"body": {"writable": False, "board_actor": "board", "seq": 7}}}))
        self.assertTrue(result)

    def test_escape_closes_only_the_open_note_and_keeps_the_item(self):
        result = run_page(page(), CARD + NOTE + r"""
          click(card('dm-a1'));
          await settle();
          const esc = () => document.dispatchEvent(new window.KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
          noteOpen = true;
          esc();
          const first = {item: !$('detail').hidden, note: noteOpen};
          esc();
          return {first, second: {item: !$('detail').hidden}, hides};
        """, self.human_routes())
        self.assertEqual(result, {"first": {"item": True, "note": False}, "second": {"item": False}, "hides": 1})

    def test_opening_another_item_or_closing_the_item_closes_the_note(self):
        result = run_page(page(), CARD + NOTE + r"""
          click(card('dm-a1'));
          await settle();
          noteOpen = true;
          click(card('dm-b2'));
          await settle();
          const other = noteOpen;
          noteOpen = true;
          click($('d-close-panel'));
          await settle();
          return {other, closed: noteOpen, hides};
        """, self.human_routes())
        self.assertEqual(result, {"other": False, "closed": False, "hides": 2})

    def test_a_scroll_anywhere_or_a_resize_closes_the_note(self):
        result = run_page(page(), CARD + NOTE + r"""
          click(card('dm-a1'));
          await settle();
          noteOpen = true;
          $('d-side').dispatchEvent(new window.Event('scroll'));
          const scrolled = noteOpen;
          noteOpen = true;
          window.dispatchEvent(new window.Event('resize'));
          return {scrolled, resized: noteOpen, item: !$('detail').hidden, hides};
        """, self.human_routes())
        self.assertEqual(result, {"scrolled": False, "resized": False, "item": True, "hides": 2})
