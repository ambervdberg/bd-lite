"""Search behaviour in the board page with a fake server and clock."""

from page_script import PageScriptCase, run_page
from test_board_order import DROP
from test_board_page import issue, page, routes, write_routes


def closed(bead_id, title="Needle", **extra):
    extra.setdefault("closed_at", "2000-01-01T00:00:00Z")
    return issue(bead_id, title, status="closed", **extra)


def answers(items=None, older=None, total=None):
    result = routes([] if items is None else items)
    result["/api/r/demo/closed-search"] = {"body": {"items": older or [], "total": len(older or []) if total is None else total}}
    return result


LOOK = r"""
const ids = status => [...$('col-' + status).children].map(card => card.dataset.id);
const folded = status => $('col-' + status).closest('.col').classList.contains('folded');
const rail = status => $('col-' + status).closest('.col').querySelector('.rail');
const fold = status => $('col-' + status).closest('.col').querySelector('.fold');
const calls = () => requests.filter(request => request.url.includes('/closed-search'));
const note = () => [$('no-match').hidden, $('no-match-text').textContent];
"""


class BoardSearchTest(PageScriptCase):
    def test_only_folded_match_opens_and_clear_restores_saved_folds_and_scroll(self):
        for status in ("deferred", "closed"):
            with self.subTest(status=status):
                result = run_page(page(), LOOK + r"""
                  click(rail(data));
                  click(fold(data));
                  const board = document.querySelector('.board');
                  board.scrollLeft = 312;
                  const saved = window.localStorage.getItem('bd-lite-board-folds');
                  type($('f-text'), 'needle');
                  await clock.tick(250);
                  const open = !folded(data);
                  board.scrollLeft = 450;
                  click($('clear-filters'));
                  return {open, folded: folded(data), left: board.scrollLeft,
                    unchanged: saved === window.localStorage.getItem('bd-lite-board-folds')};
                """, answers([issue("dm-d1", "Needle", status=status, closed_at="2026-10-13T00:00:00Z")]), status)
                self.assertEqual(result, {"open": True, "folded": True, "left": 312, "unchanged": True})

    def test_open_matches_leave_rails_folded_with_match_units(self):
        result = run_page(page(), LOOK + r"""
          type($('f-text'), 'needle');
          await clock.tick(250);
          return ['deferred', 'closed'].map(status => [folded(status),
            rail(status).classList.contains('has-matches'), $('rail-' + status).textContent,
            rail(status).querySelector('.rail-unit').textContent]);
        """, answers([issue("dm-o", "Needle"), issue("dm-d", "Needle", status="deferred")],
                     [closed("dm-c1"), closed("dm-c2")]))
        self.assertEqual(result, [[True, True, "1", "match"], [True, True, "2", "matches"]])

    def test_live_change_only_colours_and_manual_fold_is_for_current_text(self):
        result = run_page(page(), LOOK + r"""
          type($('f-label'), 'ui');
          page("applyChanges([{id:'dm-d', repo:'demo', title:'Needle', status:'deferred', labels:['ui'], priority:2}])");
          const live = [folded('deferred'), rail('deferred').classList.contains('has-matches')];
          type($('f-text'), 'need');
          const opened = !folded('deferred');
          click(fold('deferred'));
          await clock.tick(250);
          const stays = folded('deferred');
          type($('f-text'), 'needle');
          const next = !folded('deferred');
          return {live, opened, stays, next, saved: window.localStorage.getItem('bd-lite-board-folds')};
        """, answers())
        self.assertEqual(result, {"live": [True, True], "opened": True, "stays": True, "next": True, "saved": None})

    def test_manually_opened_lane_stays_until_clear(self):
        result = run_page(page(), LOOK + r"""
          type($('f-text'), 'needle');
          click(rail('deferred'));
          type($('f-text'), 'missing');
          await clock.tick(250);
          const stays = !folded('deferred');
          click($('clear-filters'));
          return [stays, folded('deferred'), window.localStorage.getItem('bd-lite-board-folds')];
        """, answers([issue("dm-o", "Needle"), issue("dm-d", "Needle", status="deferred")]))
        self.assertEqual(result, [True, True, None])

    def test_debounce_filters_and_no_text_requests(self):
        result = run_page(page(), LOOK + r"""
          type($('f-label'), 'ui');
          type($('f-type'), 'bug');
          type($('f-priority'), '0');
          await clock.tick(600);
          const withoutText = calls().length;
          type($('f-text'), 'n');
          await clock.tick(200);
          type($('f-text'), 'needle');
          await clock.tick(249);
          const before = calls().length;
          await clock.tick(1);
          const query = Object.fromEntries(new window.URL(calls()[0].url, window.location).searchParams);
          return {withoutText, before, query};
        """, answers())
        self.assertEqual(result, {"withoutText": 0, "before": 0,
                                 "query": {"q": "needle", "label": "ui", "type": "bug", "priority": "0", "limit": "20"}})

    def test_filters_without_text_keep_recent_closed_only(self):
        result = run_page(page(), LOOK + r"""
          type($('f-label'), 'ui');
          await clock.tick(600);
          return {closed: ids('closed'), name: $('closed-name').textContent, calls: calls().length};
        """, answers([closed("dm-old", labels=["ui"]),
                      closed("dm-new", labels=["ui"], closed_at="2026-10-13T00:00:00Z")]))
        self.assertEqual(result, {"closed": ["dm-new"], "name": "Closed, 7 days", "calls": 0})

    def test_slow_line_is_hidden_until_five_hundred_ms_and_clear_cancels_it(self):
        data = answers()
        data["/api/r/demo/closed-search"] = {"wait": 900, "body": {"items": [], "total": 0}}
        result = run_page(page(), LOOK + r"""
          type($('f-text'), 'needle');
          await clock.tick(499);
          const hidden = $('no-match').hidden;
          await clock.tick(1);
          const slow = note();
          click($('clear-filters'));
          await clock.tick(1000);
          return {hidden, slow, cleared: $('no-match').hidden, error: $('search-failed').hidden};
        """, data)
        self.assertEqual(result, {"hidden": True, "slow": [False, "Searching closed items..."],
                                 "cleared": True, "error": True})

    def test_late_answer_is_dropped_after_text_change_and_clear(self):
        result = run_page(page(), LOOK + r"""
          routes['/api/r/demo/closed-search'].wait = 700;
          type($('f-text'), 'needle');
          await clock.tick(250);
          routes['/api/r/demo/closed-search'] = {body: {items: [data], total: 1}};
          type($('f-text'), 'other');
          await clock.tick(250);
          const other = ids('closed');
          await clock.tick(450);
          const late = ids('closed');
          click($('clear-filters'));
          return {other, late, cleared: ids('closed')};
        """, answers(older=[closed("dm-old")]), closed("dm-new", "Other"))
        self.assertEqual(result, {"other": ["dm-new"], "late": ["dm-new"], "cleared": []})

    def test_all_repos_merge_newest_twenty_and_sum_total(self):
        older = [closed(f"dm-{i:02}", closed_at=f"2000-01-{i + 1:02}T00:00:00Z") for i in range(20)]
        other = [closed(f"ot-{i:02}", closed_at=f"2000-02-{i + 1:02}T00:00:00Z") for i in range(20)]
        data = answers(older=older, total=1000)
        data["/api/repos"]["body"].append({"name": "other", "prefix": "ot"})
        data["/api/r/other/list"] = {"body": []}
        data["/api/r/other/ready"] = {"body": []}
        data["/api/r/other/closed-search"] = {"body": {"items": other, "total": 203}}
        result = run_page(page(), LOOK + r"""
          type($('f-text'), 'needle');
          await clock.tick(250);
          return {ids: ids('closed'), count: $('count-closed').textContent,
            tab: $('nav-closed').textContent, rail: $('rail-closed').textContent,
            name: $('closed-name').textContent, calls: calls().length};
        """, data)
        self.assertEqual(result, {"ids": [f"ot-{i:02}" for i in reversed(range(20))], "count": "20 of 1203",
                                 "tab": "20 of 1203", "rail": "1203", "name": "Closed", "calls": 2})

    def test_approved_notes_pending_slow_and_no_matches(self):
        result = run_page(page(), LOOK + r"""
          type($('f-label'), 'missing');
          const filters = note();
          type($('f-text'), 'needle');
          const pending = note();
          routes['/api/r/demo/closed-search'].wait = 800;
          await clock.tick(499);
          const quick = note();
          await clock.tick(1);
          const slow = note();
          await clock.tick(550);
          return {filters, pending, quick, slow, answered: note(), empty: $('col-open').dataset.empty};
        """, answers())
        self.assertEqual(result, {"filters": [False, "No matches. Closed shows the last 7 days."],
            "pending": [False, "No matches. Closed shows the last 7 days."],
            "quick": [False, "No matches. Closed shows the last 7 days."],
            "slow": [False, "Searching closed items..."], "answered": [False, "No matches, open or closed."],
            "empty": "No matches here."})

    def test_failure_retry_focus_and_success(self):
        data = answers()
        data["/api/r/demo/closed-search"] = {"status": 500, "body": {"error": "failed"}}
        result = run_page(page(), LOOK + r"""
          type($('f-text'), 'needle');
          await clock.tick(250);
          const failure = [note(), $('search-failed').hidden,
            $('search-failed').querySelector('span').textContent, $('search-again').textContent];
          $('search-again').focus();
          click($('search-again'));
          const trying = [$('search-again').textContent, $('search-again').disabled, $('search-failed').hidden];
          await clock.tick(0);
          const failedFocus = document.activeElement.id;
          routes['/api/r/demo/closed-search'] = {body: {items: [], total: 0}};
          click($('search-again'));
          await clock.tick(0);
          return {failure, trying, failedFocus, successFocus: document.activeElement.id,
            successHidden: $('search-failed').hidden, success: note()};
        """, data)
        self.assertEqual(result, {"failure": [[False, "No matches. Closed shows the last 7 days."], False,
            "Could not search older closed items.", "Try again"], "trying": ["Trying...", False, False],
            "failedFocus": "search-again", "successFocus": "f-text", "successHidden": True,
            "success": [False, "No matches, open or closed."]})

    def test_needs_you_cancels_search_and_hides_closed_total(self):
        result = run_page(page(), LOOK + r"""
          type($('f-text'), 'needle');
          await clock.tick(250);
          click($('needs-you'));
          await clock.tick(600);
          return {note: note(), closed: ids('closed'), count: $('count-closed').textContent,
            failed: $('search-failed').hidden, calls: calls().length};
        """, answers([issue("dm-h", "Question", labels=["human"])], [closed("dm-c")], 1203))
        self.assertEqual(result, {"note": [False, "No matches that need you."], "closed": [], "count": "0",
                                 "failed": True, "calls": 1})

    def test_phone_tab_preferences_hidden_tabs_and_clear(self):
        result = run_page(page(), LOOK + r"""
          const tab = status => document.querySelector('#colnav button[data-status="' + status + '"]');
          const current = () => document.querySelector('.col.shown').dataset.status;
          click(tab('blocked'));
          type($('f-text'), 'needle');
          const first = current();
          const visible = [...document.querySelectorAll('#colnav button')].filter(tab => !tab.hidden).map(tab => tab.dataset.status);
          click(tab('deferred'));
          type($('f-text'), 'need');
          const tapped = current();
          type($('f-text'), 'missing');
          await clock.tick(250);
          const all = [...document.querySelectorAll('#colnav button')].every(tab => !tab.hidden);
          type($('f-text'), 'needle');
          const backToTapped = current();
          click($('clear-filters'));
          return {first, visible, tapped, all, backToTapped, own: current()};
        """, answers([issue("dm-o", "Needle"), issue("dm-d", "Needle", status="deferred")]))
        self.assertEqual(result, {"first": "open", "visible": ["deferred", "open"], "tapped": "deferred",
                                 "all": True, "backToTapped": "deferred", "own": "blocked"})

    def test_phone_prefers_own_matching_tab_then_work_lane_order(self):
        for own, expected in (("in_progress", "in_progress"), ("closed", "ready")):
            with self.subTest(own=own):
                data = answers([issue("dm-r", "Needle"), issue("dm-i", "Needle", status="in_progress"),
                                issue("dm-b", "Needle", status="blocked"), issue("dm-d", "Needle", status="deferred")])
                data["/api/r/demo/ready"]["body"] = [{"id": "dm-r"}]
                result = run_page(page(), r"""
                  click(document.querySelector('#colnav button[data-status="' + data + '"]'));
                  type($('f-text'), 'needle');
                  return document.querySelector('.col.shown').dataset.status;
                """, data, own)
                self.assertEqual(result, expected)

    def test_phone_work_lane_order_when_own_tab_has_no_match(self):
        order = ["open", "ready", "in_progress", "blocked", "deferred", "closed"]
        for index, expected in enumerate(order):
            with self.subTest(expected=expected):
                items = [issue("dm-" + status, "Needle", status="open" if status == "ready" else status,
                               closed_at="2026-10-13T00:00:00Z") for status in order[index:]]
                data = answers(items)
                data["/api/r/demo/ready"]["body"] = [{"id": "dm-ready"}] if "ready" in order[index:] else []
                result = run_page(page(), r"""
                  type($('f-text'), 'missing');
                  click(document.querySelector('#colnav button[data-status="open"]'));
                  type($('f-text'), 'needle');
                  return document.querySelector('.col.shown').dataset.status;
                """, data)
                self.assertEqual(result, expected)

    def test_deletion_and_unknown_item_refresh_only_closed_lane(self):
        result = run_page(page(), LOOK + r"""
          type($('f-text'), 'needle');
          await clock.tick(250);
          const open = $('col-open').firstElementChild;
          routes['/api/r/demo/closed-search'] = {body: {items: [], total: 0}};
          page("applyChanges([], [], ['dm-c'])");
          await clock.tick(0);
          page("applyChanges([{id:'dm-new', repo:'demo', title:'Other', status:'open', priority:2}])");
          await clock.tick(0);
          return {same: open === $('col-open').firstElementChild, closed: ids('closed'), calls: calls().length};
        """, answers([issue("dm-o", "Needle")], [closed("dm-c")]))
        self.assertEqual(result, {"same": True, "closed": [], "calls": 3})

    def test_live_close_and_reopen_refresh_immediately_keep_total_and_drop_late_run(self):
        result = run_page(page(), LOOK + r"""
          type($('f-text'), 'needle');
          await clock.tick(250);
          routes['/api/r/demo/closed-search'] = {wait: 800, body: {items: [data], total: 9}};
          page('applyChanges([' + JSON.stringify(data) + '])');
          await clock.tick(0);
          const refreshing = [$('count-closed').textContent, calls().length];
          routes['/api/r/demo/closed-search'] = {body: {items: [], total: 0}};
          page('applyChanges([' + JSON.stringify({...data, status:'open'}) + '])');
          await clock.tick(0);
          await clock.tick(800);
          return {refreshing, calls: calls().length, closed: ids('closed'), open: ids('open'),
            count: $('count-closed').textContent, folded: folded('closed')};
        """, answers([issue("dm-o", "Needle")], [closed("dm-c")], 3), dict(closed("dm-c"), repo="demo"))
        self.assertEqual(result, {"refreshing": ["1 of 3", 2], "calls": 3, "closed": [], "open": ["dm-c", "dm-o"],
                                 "count": "0", "folded": True})

    def test_refresh_does_not_restart_slow_timer_or_open_lane(self):
        result = run_page(page(), LOOK + r"""
          type($('f-text'), 'needle');
          await clock.tick(250);
          routes['/api/r/demo/closed-search'] = null;
          page('applyChanges([' + JSON.stringify(data) + '])');
          await clock.tick(0);
          await clock.tick(400);
          page('applyChanges([' + JSON.stringify(data) + '])');
          await clock.tick(0);
          await clock.tick(100);
          return {slow: note(), folded: folded('closed'), calls: calls().length};
        """, answers(), dict(closed("dm-c", "Other"), repo="demo"))
        self.assertEqual(result, {"slow": [False, "Searching closed items..."], "folded": True, "calls": 3})

    def test_later_success_and_failure_do_not_open_closed_lane(self):
        for fail in (False, True):
            with self.subTest(fail=fail):
                result = run_page(page(), LOOK + r"""
                  type($('f-text'), 'needle');
                  await clock.tick(250);
                  const item = {id:'dm-c', title:'Needle', repo:'demo', status:'closed', priority:2,
                    closed_at:'2026-10-14T11:00:00Z'};
                  routes['/api/r/demo/closed-search'] = data ? {status:500, body:{error:'failed'}}
                    : {body:{items:[item], total:1}};
                  page('applyChanges([' + JSON.stringify(item) + '])');
                  await clock.tick(0);
                  return [folded('closed'), rail('closed').classList.contains('has-matches'),
                    $('search-failed').hidden];
                """, answers(), fail)
                self.assertEqual(result, [True, True, not fail])

    def test_focus_and_scroll_survive_changed_card_with_and_without_search(self):
        for text in ("", "needle"):
            with self.subTest(text=text):
                result = run_page(page(), LOOK + r"""
                  if (data) { type($('f-text'), data); await clock.tick(250); }
                  const card = $('col-open').firstElementChild;
                  card.focus();
                  $('col-open').scrollTop = 88;
                  document.querySelector('.board').scrollLeft = 250;
                  page("applyChanges([{id:'dm-o', title:'Needle changed', repo:'demo', status:'open', priority:2}])");
                  return {focus: document.activeElement.dataset.id, title: document.activeElement.textContent.includes('changed'),
                    top: $('col-open').scrollTop, left: document.querySelector('.board').scrollLeft};
                """, answers([issue("dm-o", "Needle")]), text)
                self.assertEqual(result, {"focus": "dm-o", "title": True, "top": 88, "left": 250})

    def test_new_text_scrolls_to_the_first_match_lane_only_when_none_is_in_sight(self):
        # jsdom has no layout, so each lane gets a place: 0 to 200, 300 to 500 and so on in a window of 800.
        for saved_open, items, older, expected in (
            (False, [], [closed("dm-old")], ["closed"]),
            (True, [], [closed("dm-old")], ["closed"]),
            (False, [issue("dm-b", "Needle", status="blocked")], [closed("dm-old")], ["blocked"]),
            (False, [issue("dm-p", "Needle", status="in_progress"), issue("dm-b", "Needle", status="blocked")], [], ["in_progress"]),
            (True, [issue("dm-o", "Needle")], [closed("dm-old")], []),
        ):
            with self.subTest(saved_open=saved_open, items=len(items), expected=expected):
                result = run_page(page(), LOOK + r"""
                  if (data) click(rail('closed'));
                  const board = document.querySelector('.board');
                  board.getBoundingClientRect = () => ({left: 0, right: 800});
                  let scrolled = 0;
                  const seen = [];
                  [...board.querySelectorAll('.col')].forEach((column, index) => {
                    column.getBoundingClientRect = () => ({left: index * 300 - scrolled, right: index * 300 + 200 - scrolled});
                    column.scrollIntoView = () => { seen.push(column.dataset.status); scrolled = index * 300 - 100; board.scrollLeft = scrolled; };
                  });
                  type($('f-text'), 'needle');
                  await clock.tick(250);
                  const place = board.scrollLeft;
                  return {seen, kept: place === scrolled};
                """, answers(items, older), saved_open)
                self.assertEqual(result, {"seen": expected, "kept": True})

    def test_a_pinned_lane_takes_room_only_at_its_own_side(self):
        # The window is 800 wide. The folded lane covers 0 to 50 or 750 to 800, the match lane sits at the other edge or under it.
        for folded, opened, lane, scrolls in (
            ("deferred", "closed", (600, 800), False), ("deferred", "closed", (20, 220), True),
            ("closed", "deferred", (0, 200), False), ("closed", "deferred", (580, 780), True),
        ):
            with self.subTest(folded=folded, lane=lane):
                result = run_page(page(), LOOK + r"""
                  const [pinned, opened, [left, right]] = data;
                  click(rail(opened));
                  const column = status => $('col-' + status).closest('.col');
                  document.querySelector('.board').getBoundingClientRect = () => ({left: 0, right: 800});
                  column(pinned).getBoundingClientRect = () => pinned === 'deferred' ? {left: 0, right: 50} : {left: 750, right: 800};
                  column(opened).getBoundingClientRect = () => ({left, right});
                  let scrolled = false;
                  column(opened).scrollIntoView = () => { scrolled = true; };
                  type($('f-text'), 'needle');
                  return [folded(pinned), folded(opened), scrolled];
                """, answers([issue("dm-d", "Needle", status="deferred"),
                              closed("dm-c", closed_at="2026-10-13T00:00:00Z")]), [folded, opened, lane])
                self.assertEqual(result, [True, False, scrolls])

    def test_cleared_phone_search_scrolls_to_the_own_tab_after_its_counts_are_set(self):
        result = run_page(page(), LOOK + r"""
          const seen = [];
          type($('f-text'), 'needle');
          await clock.tick(250);
          window.HTMLElement.prototype.scrollIntoView = function () {
            if (this.closest('#colnav')) seen.push([this.dataset.status, $('nav-ready').textContent, $('nav-closed').textContent]);
          };
          click($('clear-filters'));
          return seen.at(-1);
        """, answers([issue("dm-a", "Other"), issue("dm-b", "Other")], [closed("dm-old")]))
        self.assertEqual(result, ["open", "0", "0"])

    def test_answer_preserves_open_card_and_running_or_pressed_drag(self):
        for moved in (False, True):
            with self.subTest(moved=moved):
                result = run_page(page(), r"""
                  type($('f-text'), 'needle');
                  const card = $('col-open').firstElementChild;
                  card.focus();
                  const Pointer = window.PointerEvent || window.MouseEvent;
                  document.elementFromPoint = () => $('col-open');
                  card.querySelector('.handle').dispatchEvent(new Pointer('pointerdown', {bubbles:true, clientY:5}));
                  if (data) document.dispatchEvent(new Pointer('pointermove', {bubbles:true, clientY:40}));
                  await clock.tick(250);
                  return {same: card === $('col-open').firstElementChild, focus: document.activeElement === card,
                    drag: page('drag.card.isConnected'), dimmed: page("drag.card.classList.contains('dragging')")};
                """, answers([issue("dm-o", "Needle")], [closed("dm-c")]), moved)
                self.assertEqual(result, {"same": True, "focus": True, "drag": True, "dimmed": moved})

    def test_closed_drag_hands_over_on_answer_and_survives_clear(self):
        for moved in (False, True):
            with self.subTest(moved=moved):
                result = run_page(page(), r"""
                  type($('f-text'), 'needle');
                  await clock.tick(250);
                  const Pointer = window.PointerEvent || window.MouseEvent;
                  document.elementFromPoint = () => $('col-closed');
                  const before = $('col-closed').firstElementChild;
                  before.querySelector('.handle').dispatchEvent(new Pointer('pointerdown', {bubbles:true, clientY:5}));
                  if (data) document.dispatchEvent(new Pointer('pointermove', {bubbles:true, clientY:40}));
                  click($('search-again'));
                  await clock.tick(0);
                  const handed = page("drag.card === byId('col-closed').firstElementChild");
                  const dimmed = page("drag.card.classList.contains('dragging')");
                  click($('clear-filters'));
                  return {handed, dimmed, retained: page("state.issues.has('dm-c')"), ghost: !!document.querySelector('.ghost')};
                """, answers(older=[closed("dm-c")]), moved)
                self.assertEqual(result, {"handed": True, "dimmed": moved, "retained": True, "ghost": moved})

    def test_open_detail_and_recent_closed_item_survive_dropping_older_results(self):
        recent = closed("dm-recent", closed_at="2026-10-13T00:00:00Z")
        result = run_page(page(), r"""
          type($('f-text'), 'needle');
          await clock.tick(250);
          page("state.open = 'dm-old'");
          click($('clear-filters'));
          return {open: page("state.issues.has('dm-old')"), recent: page("state.issues.has('dm-recent')"),
            discarded: page("state.issues.has('dm-drop')"), shown: $('col-closed').children.length};
        """, answers([recent], [closed("dm-old"), closed("dm-drop"), recent]))
        self.assertEqual(result, {"open": True, "recent": True, "discarded": False, "shown": 1})

    def test_drop_during_search_reorders_and_reopens_older_closed_item(self):
        for older in (False, True):
            with self.subTest(older=older):
                data = write_routes(**answers([issue("dm-a1", "Needle one", rank=1), issue("dm-a2", "Needle two", rank=2)],
                                              [closed("dm-c")] if older else []))
                result = run_page(page(), DROP + r"""
                  type($('f-text'), 'needle');
                  await clock.tick(250);
                  await drop(data.older ? 'dm-c' : 'dm-a1', 200);
                  return {posts: posts().map(post => post.url), order: ids('open')};
                """, data, {"to": "open", "older": older})
                self.assertEqual(result["posts"], ["/api/r/demo/reopen", "/api/r/demo/reorder"] if older
                                 else ["/api/r/demo/reorder"])
                if not older:
                    self.assertEqual(result["order"], ["dm-a2", "dm-a1"])
