"""Page script tests of the board's lane order, drag to a spot, and the Needs you filter."""

from test_board_page import CARD, COLUMNS, SIGNAL, issue, page, routes, write_routes

from page_script import PageScriptCase, run_page

# Each card is 40px high with a 10px gap, top to bottom in lane order, so a test drops by y.
DROP = r"""
const Pointer = window.PointerEvent || window.MouseEvent;
const fire = (target, kind, y) => target.dispatchEvent(new Pointer(kind, {bubbles: true, clientX: 10, clientY: y,
  pointerId: 1}));
window.Element.prototype.getBoundingClientRect = function () {
  const list = this.closest && this.closest('.cards');
  if (!this.classList.contains('card') || !list) return {top: 0, bottom: 400, left: 0, width: 200, height: 400};
  const top = [...list.querySelectorAll('.card')].indexOf(this) * 50;
  return {top, bottom: top + 40, left: 0, width: 200, height: 40};
};
document.elementFromPoint = () => $('col-' + data.to);
const ids = status => [...$('col-' + status).querySelectorAll('.card')].map(card => card.dataset.id);
const drop = async (id, y, settleAfter = true) => {
  const dragged = [...document.querySelectorAll('.card')].find(card => card.dataset.id === id);
  fire(dragged.querySelector('.handle'), 'pointerdown', 5);
  fire(document, 'pointermove', y);
  const marker = $('drop-marker');
  const shown = !!marker && !marker.hidden;
  fire(document, 'pointerup', y);
  if (settleAfter) await settle();
  return shown;
};
const posts = () => requests.filter(r => r.method === 'POST').map(r => ({url: r.url, body: r.body}));
"""

RANKED = [issue("dm-a1", "First", rank=1), issue("dm-a2", "Second", rank=2), issue("dm-a3", "Third", rank=3)]


class LaneOrderTest(PageScriptCase):
    def test_open_lanes_sort_by_priority_then_rank_then_newest(self):
        issues = [issue("dm-a1", "Ranked second", rank=2), issue("dm-a2", "Ranked first", rank=1),
                  issue("dm-a3", "Unranked newer", created_at="2026-10-12T09:00:00Z"), issue("dm-a4", "Unranked older"),
                  issue("dm-p1", "Urgent", priority=1)]
        result = run_page(page(), COLUMNS + "return columns.open;", routes(issues))
        self.assertEqual(result, ["dm-p1", "dm-a2", "dm-a1", "dm-a3", "dm-a4"])

    def test_closed_lane_shows_the_newest_close_on_top_and_ties_by_id(self):
        issues = [issue("dm-c1", "Old", status="closed", closed_at="2026-10-10T08:00:00Z", priority=0),
                  issue("dm-c3", "Tie b", status="closed", closed_at="2026-10-13T08:00:00Z"),
                  issue("dm-c2", "Tie a", status="closed", closed_at="2026-10-13T08:00:00Z", rank=1)]
        result = run_page(page(), COLUMNS + "return columns.closed;", routes(issues))
        self.assertEqual(result, ["dm-c2", "dm-c3", "dm-c1"])

    def test_a_poll_keeps_the_closed_order(self):
        issues = [issue("dm-c1", "Older", status="closed", closed_at="2026-10-12T08:00:00Z"),
                  issue("dm-c2", "Newer", status="closed", closed_at="2026-10-13T08:00:00Z")]
        closed_now = dict(issue("dm-a1", "Just closed", status="closed", closed_at="2026-10-14T11:00:00Z"), repo="demo")
        result = run_page(page(), COLUMNS + r"""
          routes['/api/changes'].body = data;
          await clock.tick(5000);
          const after = [...$('col-closed').querySelectorAll('.card')].map(card => card.dataset.id);
          return after;
        """, routes([*issues, issue("dm-a1", "Just closed")]), {"seq": 8, "issues": [closed_now]})
        self.assertEqual(result, ["dm-a1", "dm-c2", "dm-c1"])

    def test_a_poll_applies_shifted_ranks_around_unchanged_cards(self):
        two = routes(RANKED)
        two["/api/repos"] = {"body": [{"name": "demo", "prefix": "dm"}, {"name": "other", "prefix": "ot"}]}
        two["/api/r/other/ready"] = {"body": []}
        two["/api/r/other/list"] = {"body": [
            issue("ot-z9", "Other bead", rank=2, created_at="2026-10-11T09:00:00Z"),
        ]}
        shifted = [dict(RANKED[1], rank=1, repo="demo"), dict(RANKED[2], rank=2, repo="demo"),
                   dict(RANKED[0], rank=3, repo="demo")]
        result = run_page(page(), r"""
          routes['/api/changes'].body = data;
          await clock.tick(5000);
        """ + COLUMNS + "return columns.open;", two, {"seq": 10, "issues": shifted})
        self.assertEqual(result, ["dm-a2", "ot-z9", "dm-a3", "dm-a1"])

    def test_a_poll_and_reload_order_tied_cards_the_same_way(self):
        two = routes(RANKED)
        two["/api/repos"] = {"body": [{"name": "demo", "prefix": "dm"}, {"name": "other", "prefix": "ot"}]}
        two["/api/r/other/ready"] = {"body": []}
        two["/api/r/other/list"] = {"body": [issue("ot-z9", "Other bead", rank=1)]}
        shifted = [
            dict(RANKED[2], rank=1, repo="demo"),
            dict(RANKED[0], rank=2, repo="demo"),
            dict(RANKED[1], rank=3, repo="demo"),
        ]
        result = run_page(
            page(),
            r"""
          const order = () => [...$('col-open').children].map(card => card.dataset.id);
          routes['/api/changes'].body = {seq: 10, issues: data};
          await clock.tick(5000);
          const polled = order();
          routes['/api/r/demo/list'].body = data;
          await page('loadBoard()');
          return {polled, reloaded: order()};
        """,
            two,
            shifted,
        )
        order = ["dm-a3", "ot-z9", "dm-a1", "dm-a2"]
        self.assertEqual(result, {"polled": order, "reloaded": order})


class DropOrderTest(PageScriptCase):
    def test_a_drop_between_cards_reorders_the_lane_and_shows_a_marker(self):
        result = run_page(page(), DROP + r"""
          const marker = await drop('dm-a3', 30);
          return {marker, hiddenAfter: $('drop-marker').hidden, order: ids('open'), posts: posts()};
        """, write_routes(**{"/api/r/demo/list": {"body": RANKED}}), {"to": "open"})
        self.assertEqual(result, {"marker": True, "hiddenAfter": True, "order": ["dm-a1", "dm-a3", "dm-a2"],
                                  "posts": [{"url": "/api/r/demo/reorder", "body": {
                                      "actor": "board", "ids": ["dm-a1", "dm-a3", "dm-a2"], "moved": "dm-a3"}}]})

    def test_the_card_stays_where_it_was_dropped_while_the_write_runs(self):
        result = run_page(page(), DROP + r"""
          routes['/api/r/demo/reorder'] = null;
          await drop('dm-a1', 200);
          return ids('open');
        """, write_routes(**{"/api/r/demo/list": {"body": RANKED}}), {"to": "open"})
        self.assertEqual(result, ["dm-a2", "dm-a3", "dm-a1"])

    def test_a_poll_after_the_drop_does_not_move_the_card(self):
        moved = dict(issue("dm-a3", "Third", rank=2), repo="demo")
        shifted = dict(issue("dm-a2", "Second", rank=3), repo="demo")
        result = run_page(page(), DROP + r"""
          await drop('dm-a3', 30);
          routes['/api/changes'].body = data;
          await clock.tick(5000);
          return ids('open');
        """, write_routes(**{"/api/r/demo/list": {"body": RANKED}}), {"to": "open", "seq": 9, "issues": [shifted, moved]})
        self.assertEqual(result, ["dm-a1", "dm-a3", "dm-a2"])

    def test_a_drop_under_a_card_of_another_priority_takes_that_priority(self):
        lane = [issue("dm-p1", "Urgent", priority=1), issue("dm-a1", "First", rank=1), issue("dm-a2", "Second", rank=2)]
        result = run_page(page(), DROP + r"""
          await drop('dm-a2', 30);
          return {order: ids('open'), body: posts()[0].body};
        """, write_routes(**{"/api/r/demo/list": {"body": lane}}), {"to": "open"})
        self.assertEqual(result, {"order": ["dm-p1", "dm-a2", "dm-a1"], "body": {
            "actor": "board", "ids": ["dm-p1", "dm-a2", "dm-a1"], "moved": "dm-a2", "priority": 1}})

    def test_a_drop_on_top_takes_the_priority_of_the_card_below(self):
        lane = [issue("dm-a1", "P2"), issue("dm-l1", "P3", priority=3)]
        result = run_page(page(), DROP + r"""
          await drop('dm-l1', -10);
          return {order: ids('open'), body: posts()[0].body};
        """, write_routes(**{"/api/r/demo/list": {"body": lane}}), {"to": "open"})
        self.assertEqual(result, {"order": ["dm-l1", "dm-a1"], "body": {
            "actor": "board", "ids": ["dm-l1", "dm-a1"], "moved": "dm-l1", "priority": 2}})

    def test_a_refused_reorder_puts_the_old_order_back_and_shows_why(self):
        refused = write_routes(**{"/api/r/demo/list": {"body": RANKED},
                                  "/api/r/demo/reorder": {"status": 400, "body": {"error": "bad request: nope"}}})
        result = run_page(page(), DROP + r"""
          await drop('dm-a3', 30);
          return {order: ids('open'), error: $('error').textContent};
        """, refused, {"to": "open"})
        self.assertEqual(result, {"order": ["dm-a1", "dm-a2", "dm-a3"], "error": "bad request: nope"})

    def test_hidden_beads_of_the_lane_keep_their_place_in_the_order(self):
        lane = [issue("dm-a1", "Shown one", rank=1), issue("dm-a2", "Hidden", rank=2, labels=["x"]),
                issue("dm-a3", "Shown two", rank=3)]
        result = run_page(page(), DROP + r"""
          type($('f-text'), 'shown');
          await drop('dm-a1', 200);
          return posts()[0].body.ids;
        """, write_routes(**{"/api/r/demo/list": {"body": lane}}), {"to": "open"})
        self.assertEqual(result, ["dm-a2", "dm-a3", "dm-a1"])

    def test_a_drag_inside_closed_sends_nothing_and_shows_no_marker(self):
        result = run_page(page(), DROP + r"""
          const marker = await drop('dm-c3', -10);
          return {marker, posts: posts()};
        """, write_routes(), {"to": "closed"})
        self.assertEqual(result, {"marker": False, "posts": []})

    def test_a_drop_into_closed_closes_without_a_rank(self):
        result = run_page(page(), DROP + "await drop('dm-a1', 200); return posts().map(p => p.url);", write_routes(),
                          {"to": "closed"})
        self.assertEqual(result, ["/api/r/demo/close"])

    def test_a_drop_across_lanes_changes_status_first_then_ranks_at_the_spot(self):
        lane = [issue("dm-b1", "Working one", status="in_progress", rank=1),
                issue("dm-b2", "Working two", status="in_progress", rank=2), issue("dm-a1", "Open one")]
        result = run_page(page(), DROP + "await drop('dm-a1', 30); return posts().map(p => [p.url, p.body.ids || []]);",
                          write_routes(**{"/api/r/demo/list": {"body": lane}}), {"to": "in_progress"})
        self.assertEqual(result, [["/api/r/demo/update", ["dm-a1"]],
                                  ["/api/r/demo/reorder", ["dm-b1", "dm-a1", "dm-b2"]]])


HUMAN = [issue("dm-h1", "Pick a name", labels=["human", "ui"]),
         issue("dm-h2", "Was asked", status="closed", closed_at="2026-10-13T08:00:00Z", labels=["human"]),
         issue("dm-a1", "Agent work")]


VIEW_SNAPSHOT = r"""
  const snapshot = () => ({
    cards: [...document.querySelectorAll('.card')].map(card => card.dataset.id).sort(),
    pressed: $('needs-you').getAttribute('aria-pressed'),
    stored: window.localStorage.getItem('bd-lite-board-needs-you')
  });
"""


class NeedsYouTest(PageScriptCase):
    def test_a_human_bead_gets_a_badge_and_the_button_counts_open_ones(self):
        result = run_page(page(), CARD + r"""
          const chips = id => [...card(id).querySelectorAll('.chip')].map(chip => chip.textContent);
          return {open: chips('dm-h1'), closed: chips('dm-h2'), plain: chips('dm-a1'),
                  button: $('needs-you').textContent, pressed: $('needs-you').getAttribute('aria-pressed')};
        """, routes(HUMAN))
        self.assertEqual(result, {"open": ["Human", "ui"], "closed": ["human"], "plain": [],
                                  "button": "Needs you (1)", "pressed": "false"})

    def test_the_button_shows_only_open_human_beads_and_stores_nothing(self):
        result = run_page(page(), r"""
          const cards = () => [...document.querySelectorAll('.card')].map(card => card.dataset.id);
          click($('needs-you'));
          const on = {cards: cards(), pressed: $('needs-you').getAttribute('aria-pressed'),
                      stored: window.localStorage.getItem('bd-lite-board-needs-you')};
          click($('needs-you'));
          return {on, off: cards().sort(), stored: window.localStorage.getItem('bd-lite-board-needs-you')};
        """, routes(HUMAN))
        self.assertEqual(result, {"on": {"cards": ["dm-h1"], "pressed": "true", "stored": None},
                                  "off": ["dm-a1", "dm-h1", "dm-h2"], "stored": None})

    def test_an_empty_lane_says_why_under_needs_you(self):
        result = run_page(page(), r"""
          const notes = () => [...document.querySelectorAll('.cards')].map(list => list.dataset.empty);
          const off = notes();
          click($('needs-you'));
          return {off, on: notes(), openCards: $('col-open').children.length};
        """, routes(HUMAN))
        self.assertEqual(result, {"off": [""] * 6, "on": ["Nothing needs you here."] * 6, "openCards": 1})

    def test_needs_you_is_off_with_nothing_to_show_but_stays_usable_while_pressed(self):
        tagged = dict(issue("dm-h1", "Pick a name", status="closed", closed_at="2026-10-14T11:00:00Z",
                            labels=["human"]), repo="demo")
        result = run_page(page(), r"""
          const none = $('needs-you').disabled;
          click($('needs-you'));
          routes['/api/changes'].body = data;
          await clock.tick(5000);
          const pressed = [$('needs-you').textContent, $('needs-you').disabled];
          click($('needs-you'));
          return {none, pressed, after: $('needs-you').disabled};
        """, routes([issue("dm-a1", "Agent work"), issue("dm-h1", "Pick a name", labels=["human"])]),
            {"seq": 8, "issues": [tagged]})
        self.assertEqual(result, {"none": False, "pressed": ["Needs you (0)", False], "after": True})

    def test_the_count_follows_a_poll(self):
        tagged = dict(issue("dm-a1", "Agent work", labels=["human"]), repo="demo")
        result = run_page(page(), r"""
          routes['/api/changes'].body = data;
          await clock.tick(5000);
          return $('needs-you-count').textContent;
        """, routes(HUMAN), {"seq": 8, "issues": [tagged]})
        self.assertEqual(result, "(2)")

    def test_blocked_storage_does_not_stop_forgetting_the_old_pick(self):
        result = run_page(page(), r"""
          const broken = () => { throw new Error('blocked'); };
          Object.defineProperty(window, 'localStorage', {get: broken, configurable: true});
          page('forgetNeedsYou()');
          return 'ok';
        """, routes())
        self.assertEqual(result, "ok")


class NeedsYouViewTest(PageScriptCase):
    def test_needs_you_shows_its_cards_and_keeps_off_when_cleared(self):
        result = run_page(page(), VIEW_SNAPSHOT + r"""
          click($('needs-you'));
          const on = snapshot();
          click($('needs-you'));
          return {on, off: snapshot()};
        """, routes([*HUMAN, SIGNAL]))
        self.assertEqual(result, {
            "on": {"cards": ["dm-h1"], "pressed": "true", "stored": None},
            "off": {"cards": ["dm-a1", "dm-h1", "dm-h2"], "pressed": "false", "stored": None},
        })

    def test_needs_you_counts_only_open_non_ephemeral_humans(self):
        result = run_page(page(), r"""
          return {text: $('needs-you').textContent, disabled: $('needs-you').disabled};
        """, routes([*HUMAN, dict(SIGNAL, labels=["human"]), dict(SIGNAL, id="dm-s2", labels=["human"])]))
        self.assertEqual(result, {"text": "Needs you (1)", "disabled": False})

    def test_an_old_saved_pick_is_ignored_and_removed_on_load(self):
        html = page().replace("<script>", """<script>
          localStorage.setItem('bd-lite-board-needs-you', '1');
          localStorage.setItem('bd-lite-board-signals', '1');
        </script><script>""", 1)
        result = run_page(html, VIEW_SNAPSHOT + "return snapshot();", routes([*HUMAN, SIGNAL]))
        self.assertEqual(result, {"cards": ["dm-a1", "dm-h1", "dm-h2"], "pressed": "false", "stored": None})


class DeletedCardTest(PageScriptCase):
    def test_a_poll_drops_the_card_the_feed_reports_deleted(self):
        result = run_page(page(), COLUMNS + r"""
          const before = columns.open;
          routes['/api/changes'].body = {seq: 9, issues: [], deleted: ['dm-a2']};
          await clock.tick(5000);
          const after = [...$('col-open').querySelectorAll('.card')].map(card => card.dataset.id);
          return {before, after, counts: $('col-open').textContent};
        """, routes(RANKED))
        self.assertEqual(result["before"], ["dm-a1", "dm-a2", "dm-a3"])
        self.assertEqual(result["after"], ["dm-a1", "dm-a3"])
