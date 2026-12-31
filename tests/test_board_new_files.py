"""Files kept in the new bead panel and failures carried to the created item."""

from page_script import PageScriptCase, run_page
from test_board_attachments import OPEN, PICK, answers, attachment
from test_board_page import issue, page


def new_answers():
    data = answers([])
    made = issue("dm-new", "New item")
    data["/api/r/demo/create"] = {"body": [made]}
    data["/api/r/demo/show"] = {"body": [dict(made, attachments=[])]}
    data["/api/r/demo/attach"] = {"body": dict(attachment("one.png", "image/png"), id="dm-new")}
    return data


NEW = PICK + r"""
click($('new'));
$('c-repo').value = 'demo';
type($('c-title'), 'New item');
const pickNew = files => {
  Object.defineProperty($('c-file-input'), 'files', {value: files, configurable: true});
  $('c-file-input').dispatchEvent(new window.Event('change', {bubbles: true}));
};
const postCalls = () => requests.filter(r => r.method === 'POST');
const failedRows = () => [...$('d-attachments').querySelectorAll('.attachment-error')];
const paste = (files, text = '') => {
  const event = new window.Event('paste', {bubbles: true, cancelable: true});
  Object.defineProperty(event, 'clipboardData', {value: {files, getData: () => text}});
  document.dispatchEvent(event);
  return event.defaultPrevented;
};
const dropNew = (type, files) => {
  const event = new window.Event(type, {bubbles: true, cancelable: true});
  Object.defineProperty(event, 'dataTransfer', {value: {files, types: ['Files']}});
  window.dispatchEvent(event);
  return event.defaultPrevented;
};
"""


class BoardNewFilesTest(PageScriptCase):
    def test_close_and_create_return_focus_to_board_action(self):
        for action, focus in (
            ("click($('c-cancel'))", "new"),
            ("click($('backdrop'))", "new"),
            ("document.dispatchEvent(new window.KeyboardEvent('keydown', {key:'Escape', bubbles:true}))", "new"),
            ("click($('c-submit'))", "new"),
            ("page('setWritable(false)')", "f-text"),
        ):
            with self.subTest(action=action):
                result = run_page(page(), NEW + action + r""";
                  await settle();
                  return [$('create').hidden, document.activeElement.id];
                """, new_answers())
                self.assertEqual(result, [True, focus])

    def test_unreadable_image_uses_kind_tile_and_is_still_sent(self):
        result = run_page(page(), NEW + r"""
          pickNew([new window.File(['not an image'], 'broken.PNG', {type:'image/png'}),
            png('remove.png')]);
          await settle();
          for (const image of $('c-files').querySelectorAll('img')) {
            image.dispatchEvent(new window.Event('error'));
          }
          const tile = $('c-files').querySelector('[title="broken.PNG"]');
          const before = [tile.tagName, tile.querySelector('img') === null,
            tile.querySelector('.attachment-icon')?.textContent, $('c-files-note').textContent];
          click($('c-files').querySelector('[aria-label="Remove remove.png"]'));
          click($('c-submit'));
          await settle();
          return [before, postCalls().filter(r => r.url.endsWith('/attach')).map(r => r.body.name)];
        """, new_answers())
        self.assertEqual(result, [["DIV", True, "PNG", "2 files added."], ["broken.PNG"]])

    def test_tab_clears_the_whole_failed_row_and_leaves_visible_rows_still(self):
        data = new_answers()
        data["/api/r/demo/attach"] = {"status": 500, "body": {"error": "disk full"}}
        result = run_page(page(), NEW + r"""
          pickNew([png('one.png'), png('two.png')]);
          click($('c-submit'));
          await settle();
          $('d-error').getBoundingClientRect = () => ({bottom:150});
          const row = failedRows()[0];
          const button = row.querySelector('button');
          button.getBoundingClientRect = () => ({top:200, bottom:244});
          const scrolls = [];
          row.scrollIntoView = options => scrolls.push(options.block);
          const counts = [];
          for (const width of [344, 390]) {
            window.innerWidth = width;
            for (const [top, key] of [[100, 'Tab'], [100, 'a'], [160, 'Tab']]) {
              row.getBoundingClientRect = () => ({top, bottom:260});
              button.dispatchEvent(new window.KeyboardEvent('keyup', {key, shiftKey:true, bubbles:true}));
              counts.push(scrolls.length);
            }
          }
          return [counts, scrolls];
        """, data)
        self.assertEqual(result, [[1, 1, 1, 2, 2, 2], ["nearest", "nearest"]])

    def test_order_picker_remove_preview_and_no_early_requests(self):
        result = run_page(page(), NEW + r"""
          const order = [...$('create').querySelectorAll('label[for],section')]
            .map(el => el.htmlFor || el.id);
          pickNew([png('one.png'), new window.File(['pdf'], 'full-name.pdf')]);
          const pdf = $('c-files').querySelector('[title="full-name.pdf"]');
          const early = postCalls().length;
          const image = $('c-files').querySelector('[title="one.png"]');
          click(image);
          const waiting = $('viewer').hidden;
          await settle();
          click(image);
          const preview = !$('viewer').hidden;
          click($('viewer-close'));
          click($('c-files').querySelector('[aria-label="Remove one.png"]'));
          return {order, early, waiting, preview, pdf: [pdf.tagName, pdf.title],
            names: [...$('c-files').querySelectorAll('.attachment-tile')].map(el => el.title)};
        """, new_answers())
        self.assertEqual(result["order"], ["c-repo", "c-title", "c-type", "c-priority", "c-description",
                                          "c-files-block", "c-acceptance", "c-labels", "c-assignee",
                                          "c-parent", "c-deps"])
        self.assertEqual({k: v for k, v in result.items() if k != "order"},
                         {"early": 0, "waiting": True, "preview": True,
                          "pdf": ["DIV", "full-name.pdf"], "names": ["full-name.pdf"]})

    def test_full_spec_immediate_pick_double_click_and_serial_progress(self):
        result = run_page(page(), NEW + r"""
          const original = window.fetch;
          const releases = [];
          window.fetch = (url, options) => {
            const response = original(url, options);
            if (url.endsWith('/attach')) return new Promise(done => releases.push(() => done(response)));
            return response;
          };
          type($('c-assignee'), ' Pat ');
          type($('c-parent'), ' dm-a1 ');
          type($('c-deps'), 'dm-b2, blocks:dm-x');
          type($('c-labels'), 'a, b, a');
          pickNew([png('one.png'), png('two.png')]);
          click($('c-submit'));
          click($('c-submit'));
          const locked = [...$('create').querySelectorAll('input,select,textarea,button')]
            .filter(el => !el.disabled).map(el => el.id);
          const focus = document.activeElement.id;
          await settle();
          const first = [$('c-submit').textContent, $('c-files-note').textContent,
            postCalls().map(r => r.url.split('/').pop())];
          releases.shift()();
          await settle();
          const second = [$('c-files-note').textContent, postCalls().length];
          releases.shift()();
          await settle();
          return {locked, focus, first, second, closed: $('create').hidden,
            spec: postCalls()[0].body.issues[0],
            files: postCalls().slice(1).map(r => [r.body.name, r.body.data])};
        """, new_answers())
        self.assertEqual(result["locked"], ["c-cancel", "c-error-dismiss"])
        self.assertEqual(result["focus"], "c-heading")
        self.assertEqual(result["first"], ["Creating…", "Adding file 1 of 2…", ["create", "attach"]])
        self.assertEqual(result["second"], ["Adding file 2 of 2…", 3])
        self.assertTrue(result["closed"])
        self.assertEqual(result["spec"], {
            "title": "New item", "description": "", "acceptance_criteria": "", "design": "", "notes": "",
            "priority": 2, "issue_type": "task", "labels": ["a", "b"], "assignee": "Pat",
            "parent": "dm-a1", "ephemeral": False, "deps": ["dm-b2", "blocks:dm-x"], "external_ref": ""})
        self.assertEqual([file[0] for file in result["files"]], ["one.png", "two.png"])
        self.assertTrue(all(file[1] for file in result["files"]))

    def test_every_close_discards_files_without_writes(self):
        for close in ("click($('c-cancel'))", "click($('backdrop'))",
                      "document.dispatchEvent(new window.KeyboardEvent('keydown', {key:'Escape', bubbles:true}))",
                      "page('setWritable(false)')", "page(\"openCard('dm-a1')\")"):
            with self.subTest(close=close):
                result = run_page(page(), NEW + """
                  pickNew([png('one.png')]);
                """ + close + r""";
                  await settle();
                  return [$('create').hidden, $('c-files').children.length, postCalls().length];
                """, new_answers())
                self.assertEqual(result, [True, 0, 0])

    def test_unknown_ids_mark_correct_field_keep_files_and_clear_on_typing(self):
        for parent, deps, expected in (("dm-x", "", "c-parent"), ("", "dm-x", "c-deps"),
                                        ("dm-x", "dm-x", "c-parent"), ("", "blocks:dm-x", "c-deps"),
                                        ("else", "else", "c-submit")):
            with self.subTest(parent=parent, deps=deps):
                data = new_answers()
                data["/api/r/demo/create"] = {"status": 404, "body": {"error": 'no issue found matching "dm-x"'}}
                result = run_page(page(), NEW + r"""
                  type($('c-parent'), data[0]);
                  type($('c-deps'), data[1]);
                  pickNew([png('one.png')]);
                  click($('c-submit'));
                  await settle();
                  const before = [document.activeElement.id, $('error').textContent,
                    $(data[2]).getAttribute('aria-invalid'), $('c-title').value, $('c-files').children.length];
                  type($(data[2]), 'fixed');
                  return [before, $(data[2]).hasAttribute('aria-invalid')];
                """, data, [parent, deps, expected])
                text = ('Parent id: ' if expected == "c-parent" else 'Dependencies: ') + "dm-x does not exist."
                if expected == "c-submit":
                    text = 'no issue found matching "dm-x"'
                self.assertEqual(result, [[expected, text, None if expected == "c-submit" else "true",
                                           "New item", 1], False])

    def test_create_network_failure_keeps_inputs_files_and_focus(self):
        result = run_page(page(), NEW + r"""
          const original = window.fetch;
          window.fetch = (url, options) => url.endsWith('/create')
            ? Promise.reject(new window.TypeError('anything')) : original(url, options);
          pickNew([png('one.png')]);
          click($('c-submit'));
          await settle();
          return [$('error').textContent, document.activeElement.id, $('create').hidden,
            $('c-title').value, $('c-files').children.length, $('c-submit').disabled];
        """, new_answers())
        self.assertEqual(result, ["The server gave no answer.", "c-submit", False, "New item", 1, False])

    def test_drop_paste_text_paste_names_and_scroll(self):
        result = run_page(page(), NEW + r"""
          const scrolls = [];
          $('c-files-block').scrollIntoView = options => scrolls.push(options.block);
          const drop = dropNew('drop', [png('drop.png')]);
          const plain = paste([png('text.png')], 'keep text');
          $('c-description').focus();
          const one = paste([png('image.png')]);
          $('c-type').focus();
          const two = paste([png('image.png')]);
          $('c-heading').focus();
          paste([png('third.png')]);
          return {drop, plain, one, two, scrolls,
            names: [...$('c-files').querySelectorAll('.attachment-tile')].map(el => el.title),
            posts: postCalls().length};
        """, new_answers())
        self.assertEqual(result["names"][0], "drop.png")
        self.assertRegex(result["names"][1], r"^screenshot-\d{6}-1.png$")
        self.assertRegex(result["names"][2], r"^screenshot-\d{6}-2.png$")
        self.assertEqual(result["names"][3], "third.png")
        self.assertEqual({k: v for k, v in result.items() if k != "names"},
                         {"drop": True, "plain": False, "one": True, "two": True,
                          "scrolls": ["end", "end"], "posts": 0})

    def test_locked_and_viewer_drop_and_paste_are_ignored(self):
        result = run_page(page(), NEW + r"""
          pickNew([png('one.png')]);
          await settle();
          click($('c-files').querySelector('.attachment-tile'));
          const viewerPaste = paste([png('viewer.png')]);
          const viewerDrop = dropNew('dragover', [png('viewer.png')]);
          dropNew('drop', [png('viewer.png')]);
          const overlay = $('c-drop').hidden;
          click($('viewer-close'));
          routes['/api/r/demo/create'] = null;
          click($('c-submit'));
          const lockedPaste = paste([png('locked.png')]);
          const lockedDrop = dropNew('dragover', [png('locked.png')]);
          dropNew('drop', [png('locked.png')]);
          return [viewerPaste, viewerDrop, overlay, lockedPaste, lockedDrop, $('c-drop').hidden,
            $('c-files').children.length];
        """, new_answers())
        self.assertEqual(result, [False, True, True, False, True, True, 1])

    def test_refused_files_duplicate_count_and_focus_preservation(self):
        result = run_page(page(), NEW + r"""
          pickNew([png('one.png'), png('two.png')]);
          const keep = $('c-files').querySelector('[aria-label="Remove two.png"]');
          keep.focus();
          pickNew([png('one.png'), png('wrong.txt'), new window.File(['pdf'], 'paper.pdf')]);
          const focused = document.activeElement === keep;
          const rows = [...$('c-files').querySelectorAll('.attachment-error')];
          const errors = rows.map(row => [row.textContent, [...row.querySelectorAll('button')].map(b => b.textContent)]);
          const note = $('c-files-note').textContent;
          click($('c-submit'));
          await settle();
          return {focused, errors, note, sent: postCalls().slice(1).map(r => r.body.name)};
        """, new_answers())
        self.assertTrue(result["focused"])
        self.assertEqual(result["errors"], [
            ["A file named one.png is already added. To add both, rename one.Dismiss", ["Dismiss"]],
            ["wrong.txt is not a PNG, JPEG, WebP, GIF, PDF or Markdown file.Dismiss", ["Dismiss"]]])
        self.assertEqual(result["note"], "3 files added. 2 files will not be added.")
        self.assertEqual(result["sent"], ["one.png", "two.png", "paper.pdf"])

    def test_failed_create_files_open_even_with_other_repo_and_scroll_after_extras(self):
        data = new_answers()
        data["/api/repos"]["body"].append({"name": "shop", "prefix": "shop"})
        data["/api/r/shop/list"] = {"body": []}
        data["/api/r/shop/ready"] = {"body": []}
        data["/api/r/demo/attach"] = {"status": 503, "body": {"error": "file refused"}}
        result = run_page(page(), NEW + r"""
          $('repo').value = 'shop';
          $('repo').dispatchEvent(new window.Event('change', {bubbles: true}));
          await settle();
          click($('new'));
          $('c-repo').value = 'demo';
          type($('c-title'), 'New item');
          let scrolls = 0;
          $('d-attachments-block').scrollIntoView = () => scrolls++;
          pickNew([png('one.png'), png('two.png')]);
          click($('c-submit'));
          await settle();
          return {id: $('d-id').textContent, hidden: $('detail').hidden, line: $('error').textContent,
            focus: document.activeElement.getAttribute('aria-label'), scrolls,
            rows: failedRows().map(row => row.querySelector('.attachment-status').textContent),
            count: $('d-attachments-count').textContent, repo: $('repo').value};
        """, data)
        self.assertEqual(result, {"id": "dm-new", "hidden": False,
                                  "line": "The item was created, but 2 files were not added. Try again below.",
                                  "focus": "Try again: one.png", "scrolls": 2,
                                  "rows": ["one.png was not added. File refused.",
                                           "two.png was not added. File refused."],
                                  "count": "0", "repo": "shop"})

    def test_failed_rows_dismiss_count_focus_and_dismissed_line_stays_gone(self):
        data = new_answers()
        data["/api/r/demo/attach"] = {"status": 503, "body": {"error": "Failed to fetch"}}
        result = run_page(page(), NEW + r"""
          pickNew([png('one.png'), png('two.png'), png('three.png')]);
          click($('c-submit'));
          await settle();
          const rows = failedRows();
          click(rows[0].querySelector('button:last-child'));
          const first = [$('error').textContent, document.activeElement.getAttribute('aria-label')];
          click($('d-error-dismiss'));
          rows[2].querySelector('button').focus();
          click(rows[2].querySelector('button:last-child'));
          const last = [$('error').textContent, document.activeElement.getAttribute('aria-label')];
          click(rows[1].querySelector('button:last-child'));
          return [first, last, document.activeElement.id, failedRows().length,
            rows[0].querySelector('.attachment-status').textContent];
        """, data)
        self.assertEqual(result, [
            ["The item was created, but 2 files were not added. Try again below.", "Try again: two.png"],
            ["", "Try again: two.png"], "d-attachment-add", 0,
            "one.png was not added. The server gave no answer."])

    def test_retry_busy_double_click_failure_in_place_and_permanent_focus(self):
        data = new_answers()
        data["/api/r/demo/attach"] = {"status": 503, "body": {"error": "try later"}}
        result = run_page(page(), NEW + r"""
          pickNew([png('one.png')]);
          click($('c-submit'));
          await settle();
          const row = failedRows()[0], retry = row.querySelector('button');
          const original = window.fetch;
          let release;
          window.fetch = (url, options) => {
            const response = original(url, options);
            return url.endsWith('/attach') ? new Promise(done => { release = () => done(response); }) : response;
          };
          retry.focus();
          click(retry);
          click(retry);
          await settle();
          const busy = [row.querySelector('.attachment-status').textContent,
            [...row.querySelectorAll('button')].map(b => [b.disabled, b.getAttribute('aria-disabled')])];
          release();
          await settle();
          const again = [failedRows()[0] === row, row.querySelector('button') === retry, document.activeElement === retry];
          routes['/api/r/demo/attach'] = {status:415, body:{error:'bad'}};
          click(retry);
          await settle();
          release();
          await settle();
          return {busy, again, final: [failedRows()[0] === row, row.textContent,
            document.activeElement.getAttribute('aria-label'), row.querySelectorAll('button').length],
            sends: postCalls().filter(r => r.url.endsWith('/attach')).length};
        """, data)
        self.assertEqual(result, {"busy": ["one.png Uploading…", [[False, "true"], [False, "true"]]],
                                  "again": [True, True, True],
                                  "final": [True, "one.png was not added. It is not a valid PNG file.Dismiss",
                                            "Dismiss: one.png", 1], "sends": 3})

    def test_line_asks_to_try_again_only_while_a_file_can_be(self):
        data = new_answers()
        data["/api/r/demo/attach"] = {"status": 503, "body": {"error": "later"}}
        result = run_page(page(), NEW + r"""
          pickNew([png('one.png'), png('two.png')]);
          click($('c-submit'));
          await settle();
          const lines = [];
          routes['/api/r/demo/attach'] = {status:415, body:{error:'bad'}};
          for (const row of failedRows()) {
            click(row.querySelector('button'));
            await settle();
            lines.push($('error').textContent);
          }
          click(failedRows()[0].querySelector('button'));
          lines.push($('error').textContent);
          click(failedRows()[0].querySelector('button'));
          lines.push($('error').textContent);
          click($('new'));
          type($('c-title'), 'Second');
          $('c-repo').value = 'demo';
          pickNew([png('three.png')]);
          click($('c-submit'));
          await settle();
          return [...lines, $('error').textContent, document.activeElement.getAttribute('aria-label')];
        """, data)
        both = "The item was created, but 2 files were not added."
        one = "The item was created, but 1 file was not added."
        self.assertEqual(result, [both + " Try again below.", both, one, "", one, "Dismiss: three.png"])

    def test_retry_success_does_not_move_focus_on_other_row_or_field(self):
        for target in ("row", "field"):
            with self.subTest(target=target):
                data = new_answers()
                data["/api/r/demo/attach"] = {"status": 503, "body": {"error": "later"}}
                result = run_page(page(), NEW + r"""
                  pickNew([png('one.png'), png('two.png')]);
                  click($('c-submit'));
                  await settle();
                  const rows = failedRows(), retry = rows[0].querySelector('button');
                  routes['/api/r/demo/attach'] = {body:{name:'one.png',content_type:'image/png'}};
                  const original = window.fetch;
                  let release;
                  window.fetch = (url, options) => {
                    const response = original(url, options);
                    return url.endsWith('/attach') ? new Promise(done => {release = () => done(response);}) : response;
                  };
                  click(retry);
                  await settle();
                  const focus = data === 'row' ? rows[1].querySelector('button') : $('d-assignee');
                  focus.focus();
                  if (data === 'field') type(focus, 'typing');
                  release();
                  await settle();
                  return [document.activeElement === focus, failedRows()[0] === rows[1],
                    $('d-attachments-count').textContent, $('error').textContent, focus.value || ''];
                """, data, target)
                self.assertEqual(result, [True, True, "1",
                                          "The item was created, but 1 file was not added. Try again below.",
                                          "typing" if target == "field" else ""])

    def test_retry_ends_after_another_item_opens_without_touching_it(self):
        for status in (200, 503):
            with self.subTest(status=status):
                data = new_answers()
                data["/api/r/demo/attach"] = {"status": 503, "body": {"error": "later"}}
                result = run_page(page(), NEW + r"""
                  pickNew([png('one.png')]);
                  click($('c-submit'));
                  await settle();
                  const original = window.fetch;
                  let release;
                  window.fetch = (url, options) => {
                    const response = original(url, options);
                    return url.endsWith('/attach') ? new Promise(done => {release = () => done(response);}) : response;
                  };
                  routes['/api/r/demo/attach'] = {status:data,body:{name:'one.png',content_type:'image/png',error:'later'}};
                  click(failedRows()[0].querySelector('button'));
                  await settle();
                  routes['/api/r/demo/show'].body = [{id:'dm-a1',title:'Other',attachments:[]}];
                  await page("openCard('dm-a1')");
                  type($('d-assignee'), 'other typing');
                  const before = [$('d-attachments').innerHTML, $('error').textContent];
                  release();
                  await settle();
                  return [before, [$('d-attachments').innerHTML, $('error').textContent],
                    $('d-id').textContent, document.activeElement.id, $('d-assignee').value];
                """, data, status)
                self.assertEqual(result, [["", ""], ["", ""], "dm-a1", "d-assignee", "other typing"])

    def test_failure_kinds_and_retry_policy(self):
        for name, status, message, reason, retry in (
                ("one.png", 415, "bad", "It is not a valid PNG file.", False),
                ("one.jpeg", 415, "bad", "It is not a valid JPEG file.", False),
                ("one.gif", 415, "bad", "It is not a valid GIF file.", False),
                ("one.webp", 415, "bad", "It is not a valid WebP file.", False),
                ("one.pdf", 415, "bad", "It is not a valid PDF file.", False),
                ("one.md", 415, "bad", "It is not a valid Markdown file.", False),
                ("one.png", 400, "bad request", "Bad request.", False),
                ("one.png", 413, "too big", "Too big.", False),
                ("one.png", 409, "already exists", "Already exists.", False),
                ("one.png", 409, "try later", "Try later.", True),
                ("one.png", 502, "NetworkError when fetching", "The server gave no answer.", True),
                ("one.png", 503, "Load failed", "The server gave no answer.", True)):
            with self.subTest(name=name, status=status, message=message):
                data = new_answers()
                data["/api/r/demo/attach"] = {"status": status, "body": {"error": message}}
                result = run_page(page(), NEW + r"""
                  pickNew([png(data)]);
                  click($('c-submit'));
                  await settle();
                  const row = failedRows()[0];
                  return [row.querySelector('.attachment-status').textContent,
                    [...row.querySelectorAll('button')].map(b => b.getAttribute('aria-label'))];
                """, data, name)
                buttons = (["Try again: " + name] if retry else []) + ["Dismiss: " + name]
                self.assertEqual(result, [name + " was not added. " + reason, buttons])

    def test_closed_during_create_or_upload_defers_board_error(self):
        for phase, other, failure in (("create", False, False), ("attach", False, False),
                                       ("attach", True, False), ("create", True, True)):
            with self.subTest(phase=phase, other=other, failure=failure):
                data = new_answers()
                data["/api/r/demo/attach"] = {"status": 503, "body": {"error": "later"}}
                if failure:
                    data["/api/r/demo/create"] = {"status": 400, "body": {"error": "bad spec"}}
                result = run_page(page(), NEW + r"""
                  const original = window.fetch;
                  let release;
                  window.fetch = (url, options) => {
                    const response = original(url, options);
                    return url.endsWith('/' + data[0]) ? new Promise(done => {release = () => done(response);}) : response;
                  };
                  pickNew([png('one.png')]);
                  click($('c-submit'));
                  await settle();
                  click($('c-cancel'));
                  if (data[1]) click($('new'));
                  release();
                  await settle();
                  const covered = [$('error').textContent, $('detail').hidden, $('c-error').hidden];
                  if (data[1]) click($('c-cancel'));
                  return [covered, $('error').textContent, $('error').hidden, $('c-files').children.length];
                """, data, [phase, other])
                text = ("The new item was not created. bad spec" if failure else
                        "dm-new: The item was created, but 1 file was not added.")
                self.assertEqual(result, [["" if other else text, True, True], text, False, 0])

    def test_tab_trap_both_directions_heading_outside_hidden_and_viewer(self):
        result = run_page(page(), NEW + r"""
          const tab = shift => document.dispatchEvent(new window.KeyboardEvent('keydown',
            {key:'Tab',shiftKey:shift,bubbles:true,cancelable:true}));
          const focus = [];
          $('c-heading').focus();
          tab(false); focus.push(document.activeElement.id);
          $('c-heading').focus();
          tab(true); focus.push(document.activeElement.id);
          tab(false); focus.push(document.activeElement.id);
          tab(true); focus.push(document.activeElement.id);
          $('f-text').focus();
          tab(false); focus.push(document.activeElement.id);
          pickNew([png('one.png')]);
          await settle();
          click($('c-files').querySelector('.attachment-tile'));
          tab(true); focus.push(document.activeElement.id);
          tab(false); focus.push(document.activeElement.id);
          return focus;
        """, new_answers())
        self.assertEqual(result, ["c-cancel", "c-submit", "c-cancel", "c-submit",
                                  "c-cancel", "viewer-close", "viewer-close"])

    def test_paste_on_item_client_failure_dismiss_and_read_only_or_question_ignored(self):
        result = run_page(page(), OPEN + PICK + r"""
          const paste = (files, text = '') => {
            const event = new window.Event('paste', {bubbles:true,cancelable:true});
            Object.defineProperty(event, 'clipboardData', {value:{files,getData:()=>text}});
            document.dispatchEvent(event);
            return event.defaultPrevented;
          };
          let scrolls = 0;
          $('d-attachments-block').scrollIntoView = () => scrolls++;
          $('d-assignee').focus();
          const text = paste([png('text.png')], 'text');
          paste([png('pasted.png')]);
          await settle();
          $('d-heading').focus();
          paste([png('wrong.txt')]);
          await settle();
          const row = $('d-attachments').querySelector('.attachment-error');
          const failed = [row.textContent, row.querySelectorAll('button').length];
          row.querySelector('button').focus();
          click(row.querySelector('button'));
          const focus = document.activeElement.id;
          click($('d-attachments').querySelector('.attachment-delete'));
          const question = paste([png('ignored.png')]);
          click($('viewer-close'));
          page('setWritable(false)');
          const readonly = paste([png('ignored.png')]);
          return [text, question, readonly, scrolls, posts().length, failed, focus];
        """, answers([]))
        self.assertEqual(result, [False, False, False, 1, 1,
                                  ["wrong.txt is not a PNG, JPEG, WebP, GIF, PDF or Markdown file.Dismiss", 1],
                                  "d-attachment-add"])

    def test_failed_preview_read_does_not_reject_or_block_create(self):
        result = run_page(page(), NEW + r"""
          const Reader = window.FileReader;
          window.FileReader = class {
            readAsDataURL() {
              this.error = new window.Error('Could not read preview');
              this.onerror();
            }
          };
          pickNew([png('one.png')]);
          await settle();
          const tile = $('c-files').querySelector('.attachment-tile');
          click(tile);
          const preview = [tile.title, tile.querySelector('.attachment-icon').textContent, $('viewer').hidden];
          window.FileReader = Reader;
          click($('c-submit'));
          await settle();
          return [preview, postCalls().map(r => r.url.split('/').pop()), $('create').hidden];
        """, new_answers())
        self.assertEqual(result, [["one.png", "PNG", True], ["create", "attach"], True])

    def test_upload_fetch_rejection_and_successful_retry_focus(self):
        result = run_page(page(), NEW + r"""
          const original = window.fetch;
          window.fetch = (url, options) => url.endsWith('/attach')
            ? Promise.reject(new window.TypeError('unexpected fetch failure')) : original(url, options);
          pickNew([png('one.png')]);
          click($('c-submit'));
          await settle();
          const row = failedRows()[0];
          const text = row.querySelector('.attachment-status').textContent;
          window.fetch = original;
          click(row.querySelector('button'));
          await settle();
          return [text, failedRows().length, document.activeElement.id, $('error').textContent,
            $('d-attachments-count').textContent];
        """, new_answers())
        self.assertEqual(result, ["one.png was not added. The server gave no answer.", 0,
                                  "d-attachment-add", "", "1"])

    def test_only_own_count_line_is_updated_and_unfocused_dismiss_does_not_move_focus(self):
        data = new_answers()
        data["/api/r/demo/attach"] = {"status": 503, "body": {"error": "later"}}
        result = run_page(page(), NEW + r"""
          pickNew([png('one.png'), png('two.png')]);
          click($('c-submit'));
          await settle();
          const rows = failedRows();
          type($('d-assignee'), 'typing');
          page("showError('Another error')");
          click(rows[0].querySelector('button:last-child'));
          const other = [$('error').textContent, document.activeElement.id, $('d-assignee').value];
          paste([png('three.png')]);
          await settle();
          page("showError('The item was created, but 1 file was not added. Try again below.')");
          const third = failedRows()[1];
          click(third.querySelector('button:last-child'));
          const unrelated = $('error').textContent;
          click(rows[1].querySelector('button:last-child'));
          return [other, unrelated, $('error').textContent, document.activeElement.id];
        """, data)
        self.assertEqual(result, [["Another error", "d-assignee", "typing"],
                                  "The item was created, but 1 file was not added. Try again below.",
                                  "", "d-assignee"])

    def test_closed_create_failure_waits_behind_an_open_item(self):
        data = new_answers()
        data["/api/r/demo/create"] = {"status": 400, "body": {"error": "bad spec"}}
        result = run_page(page(), NEW + r"""
          const original = window.fetch;
          let release;
          window.fetch = (url, options) => {
            const response = original(url, options);
            return url.endsWith('/create') ? new Promise(done => {release = () => done(response);}) : response;
          };
          pickNew([png('one.png')]);
          click($('c-submit'));
          await settle();
          click($('c-cancel'));
          await page("openCard('dm-a1')");
          type($('d-assignee'), 'kept');
          release();
          await settle();
          const covered = [$('error').textContent, $('d-error').hidden, document.activeElement.id,
            $('d-assignee').value, postCalls().filter(r => r.url.endsWith('/attach')).length];
          click($('d-close-panel'));
          return [covered, $('error').textContent, $('error').hidden];
        """, data)
        self.assertEqual(result, [["", True, "d-assignee", "kept", 0],
                                  "The new item was not created. bad spec", False])

    def test_read_only_retry_and_empty_text_clipboard_send_nothing(self):
        data = new_answers()
        data["/api/r/demo/attach"] = {"status": 503, "body": {"error": "later"}}
        result = run_page(page(), NEW + r"""
          pickNew([png('one.png')]);
          click($('c-submit'));
          await settle();
          const retry = failedRows()[0].querySelector('button');
          const event = new window.Event('paste', {bubbles:true,cancelable:true});
          Object.defineProperty(event, 'clipboardData', {value:{files:[png('empty.png')],
            types:['Files','text/plain'], getData:()=>''}});
          document.dispatchEvent(event);
          page('setWritable(false)');
          click(retry);
          const readonly = paste([png('ignored.png')]);
          await settle();
          return [event.defaultPrevented, readonly, retry.classList.contains('edit'),
            postCalls().filter(r => r.url.endsWith('/attach')).length, failedRows().length];
        """, data)
        self.assertEqual(result, [False, False, True, 1, 1])
