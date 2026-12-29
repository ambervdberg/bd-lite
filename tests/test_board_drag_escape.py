"""Page script regressions for cancelling a drag and focusing column buttons."""

from test_board_page import OPEN, detail_routes, page

from page_script import PageScriptCase, run_page


class BoardDragEscapeTest(PageScriptCase):
    def test_escape_cancels_drag_without_closing_panel_or_opening_item(self):
        result = run_page(page(), OPEN + r"""
          const dragged = card('dm-b2');
          const fire = (target, kind, x, buttons = 1) => target.dispatchEvent(new window.PointerEvent(kind,
            {bubbles: true, clientX: x, clientY: 10, pointerId: 1, pointerType: 'mouse', buttons}));
          const escape = () => {
            const event = new window.KeyboardEvent('keydown', {key: 'Escape', bubbles: true, cancelable: true});
            $('d-title').dispatchEvent(event);
            return event.defaultPrevented;
          };
          const look = () => ({ghosts: document.querySelectorAll('.ghost').length,
            marker: !$('drop-marker').hidden, dimmed: dragged.classList.contains('dragging'),
            panel: !$('detail').hidden, card: dragged.isConnected});
          document.elementFromPoint = () => $('col-blocked');
          fire(dragged, 'pointerdown', 10);
          fire(document, 'pointermove', 60);
          const during = look();
          const prevented = escape();
          const cancelled = look();
          fire(document, 'pointermove', 80);
          const movedAgain = look();
          const repeated = escape();
          const stillOpen = look();
          const beforeRelease = requests.length;
          fire(document, 'pointerup', 120, 0);
          click(dragged);
          await settle();
          const after = {requests: requests.length - beforeRelease, title: $('d-title').value,
            panel: !$('detail').hidden};
          const laterPrevented = escape();
          return {during, prevented, cancelled, movedAgain, repeated, stillOpen, after, laterPrevented, closed: $('detail').hidden};
        """, detail_routes())
        cleared = {"ghosts": 0, "marker": False, "dimmed": False, "panel": True, "card": True}
        self.assertEqual(result, {
            "during": {"ghosts": 1, "marker": True, "dimmed": True, "panel": True, "card": True},
            "prevented": True, "cancelled": cleared, "movedAgain": cleared,
            "repeated": True, "stillOpen": cleared,
            "after": {"requests": 0, "title": "Open task", "panel": True},
            "laterPrevented": False, "closed": True,
        })

    def test_cancelled_drag_still_cleans_up_when_mouse_button_is_released_outside(self):
        result = run_page(page(), OPEN + r"""
          const fire = (target, kind, x, buttons) => target.dispatchEvent(new window.PointerEvent(kind,
            {bubbles: true, clientX: x, clientY: 10, pointerId: 1, pointerType: 'mouse', buttons}));
          document.elementFromPoint = () => $('col-blocked');
          fire(card('dm-b2'), 'pointerdown', 10, 1);
          fire(document, 'pointermove', 60, 1);
          document.dispatchEvent(new window.KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
          fire(document, 'pointermove', 80, 0);
          const cleaned = page('drag === null');
          document.dispatchEvent(new window.KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
          return {cleaned, closed: $('detail').hidden};
        """, detail_routes())
        self.assertEqual(result, {"cleaned": True, "closed": True})

    def test_column_focus_scrolls_only_for_keyboard_focus(self):
        result = run_page(page(), r"""
          const button = document.querySelector('#colnav button[data-status="closed"]');
          const calls = [];
          button.scrollIntoView = options => calls.push(options);
          let keyboard = false;
          button.matches = selector => selector === ':focus-visible' && keyboard;
          button.dispatchEvent(new window.FocusEvent('focusin', {bubbles: true}));
          const mouseCalls = calls.length;
          keyboard = true;
          button.dispatchEvent(new window.FocusEvent('focusin', {bubbles: true}));
          return {mouseCalls, calls};
        """, detail_routes())
        self.assertEqual(result, {"mouseCalls": 0, "calls": [{"block": "nearest", "inline": "nearest"}]})
