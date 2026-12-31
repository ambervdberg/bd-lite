"""Attachment display, viewing and uploads through the rendered board page."""

import base64

from page_script import PageScriptCase, run_page
from test_board_page import CARD, ISSUES, page, routes

PNG = b"\x89PNG\r\n\x1a\n\x00\xff"


def attachment(name, content_type):
    return {"name": name, "content_type": content_type, "size": 10,
            "created_at": "2026-10-14T09:00:00Z", "created_by": "board",
            "url": "/api/r/demo/attachment?id=dm-a1&name=" + name}


FILES = [attachment("shot.png", "image/png"), attachment("photo.jpg", "image/jpeg"),
         attachment("report.pdf", "application/pdf"), attachment("notes.md", "text/markdown")]


def answers(files=None, writable=True):
    result = routes(writable=writable)
    result["/api/r/demo/show"] = {"body": [dict(ISSUES[0], attachments=FILES if files is None else files)]}
    result["/api/r/demo/comments"] = {"body": []}
    result["/api/r/demo/attach"] = {"body": dict(attachment("new.png", "image/png"), id="dm-a1")}
    result["/api/r/demo/attachment-delete"] = {"body": {"id": "dm-a1", "name": "shot.png"}}
    return result


OPEN = CARD + r"""
click(card('dm-a1'));
await settle();
const tiles = () => [...$('d-attachments').querySelectorAll('button.attachment-tile')];
const tile = name => tiles().find(el => el.title === name);
const posts = () => requests.filter(r => r.method === 'POST');
"""
PICK = r"""
const png = name => new window.File([new window.Uint8Array([137,80,78,71,13,10,26,10,0,255])], name,
  {type: 'image/png'});
const pick = files => {
  Object.defineProperty($('d-attachment-input'), 'files', {value: files, configurable: true});
  $('d-attachment-input').dispatchEvent(new window.Event('change', {bubbles: true}));
};
const drag = (type, files = [], types = ['Files'], relatedTarget = null) => {
  const event = new window.Event(type, {bubbles: true, cancelable: true});
  Object.defineProperty(event, 'dataTransfer', {value: {types, files}});
  Object.defineProperty(event, 'relatedTarget', {value: relatedTarget});
  $('detail').dispatchEvent(event);
  return event.defaultPrevented;
};
"""


class BoardAttachmentsTest(PageScriptCase):
    def test_delete_confirmation_names_file_and_cancel_or_escape_sends_nothing(self):
        result = run_page(page(), OPEN + r"""
          const button = tile('shot.png').parentElement.querySelector('.attachment-delete');
          click(button);
          const opened = [$('viewer-body').textContent, document.activeElement.textContent,
            !!$('viewer-body').querySelector('img'), button.getAttribute('aria-label'),
            !!button.closest('button.attachment-tile'), $('viewer').getAttribute('role'),
            $('viewer').getAttribute('aria-describedby')];
          click($('attachment-cancel'));
          const cancelled = [$('viewer').hidden, document.activeElement === button, $('viewer').getAttribute('role')];
          click(button);
          document.dispatchEvent(new window.KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
          return {opened, cancelled, escaped: [$('viewer').hidden, $('detail').hidden,
            document.activeElement === button], count: tiles().length, posts: posts()};
        """, answers())
        self.assertIn('Delete shot.png? You cannot get it back.', result['opened'][0])
        self.assertEqual(result['opened'][1:], ['Cancel', False, 'Delete shot.png', False, 'alertdialog',
                                               'attachment-confirm-text'])
        self.assertEqual(result['cancelled'], [True, True, 'dialog'])
        self.assertEqual(result['escaped'], [True, False, True])
        self.assertEqual((result['count'], result['posts']), (4, []))

    def test_confirm_delete_posts_once_and_updates_tiles_and_count(self):
        result = run_page(page(), OPEN + r"""
          const shows = requests.filter(r => r.url.includes('/show')).length;
          click(tile('shot.png').parentElement.querySelector('.attachment-delete'));
          const confirm = $('attachment-confirm');
          const danger = confirm.classList.contains('danger');
          click(confirm);
          click(confirm);
          await settle();
          return {posts: posts(), names: tiles().map(el => el.title), danger,
            count: $('d-attachments-count').textContent, closed: $('viewer').hidden,
            shows: requests.filter(r => r.url.includes('/show')).length - shows};
        """, answers())
        self.assertEqual(len(result['posts']), 1)
        self.assertEqual(result['posts'][0]['url'], '/api/r/demo/attachment-delete')
        self.assertEqual(result['posts'][0]['body'], {'actor': 'board', 'id': 'dm-a1', 'name': 'shot.png'})
        self.assertEqual(result['names'], ['photo.jpg', 'report.pdf', 'notes.md'])
        self.assertEqual((result['count'], result['closed'], result['danger'], result['shows']), ('3', True, True, 0))

    def test_delete_server_error_keeps_tile_and_shows_plain_message(self):
        data = answers()
        message = 'attachment "shot.png" not found on dm-a1'
        data['/api/r/demo/attachment-delete'] = {'status': 404, 'body': {'error': message}}
        result = run_page(page(), OPEN + r"""
          click(tile('shot.png').parentElement.querySelector('.attachment-delete'));
          click($('attachment-confirm'));
          await settle();
          return [$('viewer-body').textContent, tiles().length, $('d-attachments-count').textContent,
            $('viewer').hidden, $('attachment-confirm').disabled];
        """, data)
        self.assertIn(message, result[0])
        self.assertEqual(result[1:], [4, '4', False, False])

    def test_late_show_response_does_not_restore_deleted_file(self):
        result = run_page(page(), OPEN + r"""
          click(tile('shot.png').parentElement.querySelector('.attachment-delete'));
          click($('attachment-confirm'));
          await settle();
          await page('loadDetailExtras(state.issues.get(state.open))');
          return [tiles().map(el => el.title), $('d-attachments-count').textContent];
        """, answers())
        self.assertEqual(result, [['photo.jpg', 'report.pdf', 'notes.md'], '3'])

    def test_readonly_board_and_repo_hide_delete_controls(self):
        for repo_readonly in (False, True):
            with self.subTest(repo_readonly=repo_readonly):
                data = answers(writable=repo_readonly)
                if repo_readonly:
                    data['/api/settings']['body']['beads_repos'] = ['demo']
                result = run_page(page(), OPEN + r"""
                  const controls = [...$('d-attachments').querySelectorAll('.attachment-delete')];
                  controls.forEach(click);
                  return [controls.every(el => window.getComputedStyle(el).display === 'none'),
                    $('viewer').hidden, posts()];
                """, data)
                self.assertEqual(result, [True, True, []])

    def test_history_row_shows_attachment_name_as_text(self):
        data = answers()
        data['/api/r/demo/events'] = {'body': [{'ts': '2030-01-02T03:04:05Z', 'op': 'attachment_remove',
                                               'actor': 'board', 'issue_id': 'dm-a1',
                                               'attachment': {'name': '<old>.png'}}]}
        result = run_page(page(), OPEN + r"""
          click($('d-history'));
          await settle();
          return [$('d-events').textContent, $('d-events').querySelectorAll('li').length,
            $('d-events').querySelectorAll('old').length];
        """, data)
        self.assertEqual(result, ['2030-01-02 03:04 attachment_remove by board: <old>.png', 1, 0])

    def test_lists_files_with_lazy_thumbnails_and_icons(self):
        result = run_page(page(), OPEN + r"""
          return {count: $('d-attachments-count').textContent,
            names: tiles().map(el => el.querySelector('.attachment-name').textContent),
            images: tiles().slice(0, 2).map(el => {
              const img = el.querySelector('img');
              return [img.getAttribute('loading'), img.getAttribute('src'), img.alt];
            }), icons: tiles().slice(2).map(el => [el.querySelector('.attachment-icon').textContent, el.getAttribute('aria-label')]),
            section: $('d-main').contains($('d-attachments-block'))};
        """, answers())
        self.assertEqual(result["count"], "4")
        self.assertEqual(result["names"], ["shot.png", "photo.jpg", "report.pdf", "notes.md"])
        self.assertEqual(result["images"], [["lazy", FILES[0]["url"], ""],
                                            ["lazy", FILES[1]["url"], ""]])
        self.assertEqual(result["icons"], [["PDF", "report.pdf, opens in a new tab"], ["MD", None]])
        self.assertTrue(result["section"])

    def test_empty_section_has_add_file_button(self):
        result = run_page(page(), OPEN + r"""
          return [$('d-attachments-count').textContent, $('d-attachments-empty').textContent,
            $('d-attachments-empty').hidden, $('d-attachment-add').textContent,
            window.getComputedStyle($('d-attachment-add')).display,
            $('d-attachment-input').multiple, $('d-attachment-input').accept];
        """, answers([]))
        self.assertEqual(result[:4], ["0", "No files yet.", False, "Add file"])
        self.assertNotEqual(result[4], "none")
        self.assertEqual(result[5:], [True, ".png,.jpg,.jpeg,.gif,.webp,.pdf,.md"])

    def test_image_viewer_closes_and_returns_focus_without_closing_detail(self):
        result = run_page(page(), OPEN + r"""
          const button = tile('shot.png');
          button.focus();
          click(button);
          const image = $('viewer-body').querySelector('img');
          const shown = [!$('viewer').hidden, image.getAttribute('src'), image.alt,
            document.activeElement === $('viewer-close'), window.getComputedStyle($('viewer')).display];
          document.dispatchEvent(new window.KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
          const escaped = [$('viewer').hidden, $('detail').hidden, document.activeElement === button];
          click(button);
          click($('viewer-close'));
          const closed = $('viewer').hidden;
          click(button);
          click($('viewer'));
          return {shown, escaped, closed, backdrop: $('viewer').hidden};
        """, answers())
        self.assertEqual(result["shown"][:4], [True, FILES[0]["url"], "shot.png", True])
        self.assertNotEqual(result["shown"][4], "none")
        self.assertEqual(result["escaped"], [True, False, True])
        self.assertTrue(result["closed"])
        self.assertTrue(result["backdrop"])

    def test_markdown_is_rendered_and_raw_html_stays_text(self):
        data = answers()
        data["/api/r/demo/attachment"] = {"raw": '# Hi\n\n<script>alert(1)</script>\n\n<img onerror="bad()">'}
        result = run_page(page(), OPEN + r"""
          click(tile('notes.md'));
          await settle();
          const body = $('viewer-body');
          return [body.querySelector('.md h1').textContent, body.textContent,
            !!body.querySelector('script,img'), $('viewer-name').textContent];
        """, data)
        self.assertEqual(result[0], "Hi")
        self.assertIn('<script>alert(1)</script>', result[1])
        self.assertIn('<img onerror="bad()">', result[1])
        self.assertEqual(result[2:], [False, "notes.md"])

    def test_markdown_errors_show_server_message_status_and_fetch_failure(self):
        for route, expected in [({"status": 500, "body": {"error": "boom"}}, "boom"),
                                ({"status": 502, "raw": ""}, "HTTP 502")]:
            with self.subTest(expected=expected):
                data = answers()
                data["/api/r/demo/attachment"] = route
                result = run_page(page(), OPEN + r"""
                  click(tile('notes.md'));
                  await settle();
                  return $('viewer-body').textContent;
                """, data)
                self.assertEqual(result, "Could not read notes.md: " + expected)
        result = run_page(page(), OPEN + r"""
          window.fetch = () => Promise.reject(new Error('offline'));
          click(tile('notes.md'));
          await settle();
          return $('viewer-body').textContent;
        """, answers())
        self.assertEqual(result, "Could not read notes.md: offline")

    def test_pdf_opens_in_new_window(self):
        result = run_page(page(), OPEN + r"""
          const calls = [];
          window.open = (...args) => calls.push(args);
          click(tile('report.pdf'));
          return calls;
        """, answers())
        self.assertEqual(result, [[FILES[2]["url"], "_blank", "noopener"]])

    def test_upload_sends_bytes_and_adds_tile_without_refetching_detail(self):
        result = run_page(page(), OPEN + PICK + r"""
          let inputClicked = false;
          $('d-attachment-input').click = () => { inputClicked = true; };
          click($('d-attachment-add'));
          const shows = requests.filter(r => r.url.includes('/show')).length;
          const file = png('new.png');
          Object.defineProperty(file, 'size', {value: 10 * 1024 * 1024});
          pick([file]);
          await settle();
          return {posts: posts(), count: $('d-attachments-count').textContent,
            src: tile('new.png').querySelector('img').getAttribute('src'),
            shows: requests.filter(r => r.url.includes('/show')).length - shows, inputClicked};
        """, answers([]))
        self.assertEqual(len(result["posts"]), 1)
        post = result["posts"][0]
        self.assertEqual(post["url"], "/api/r/demo/attach")
        self.assertEqual({key: post["body"][key] for key in ("actor", "id", "name")},
                         {"actor": "board", "id": "dm-a1", "name": "new.png"})
        self.assertEqual(base64.b64decode(post["body"]["data"]), PNG)
        self.assertEqual(result["count"], "1")
        self.assertEqual(result["src"], "/api/r/demo/attachment?id=dm-a1&name=new.png")
        self.assertEqual(result["shows"], 0)
        self.assertTrue(result["inputClicked"])

    def test_drop_upload_and_overlay(self):
        result = run_page(page(), OPEN + PICK + r"""
          drag('dragenter', [], ['text/plain']);
          const ignored = $('d-attachment-drop').hidden;
          drag('dragenter');
          const shown = !$('d-attachment-drop').hidden && $('d-attachment-drop').textContent;
          drag('dragleave', [], ['Files'], $('d-title'));
          const inside = !$('d-attachment-drop').hidden;
          drag('dragleave');
          const left = $('d-attachment-drop').hidden;
          drag('dragover');
          const over = !$('d-attachment-drop').hidden;
          const prevented = drag('drop', [png('new.png')]);
          await settle();
          return {ignored, shown, inside, left, over, prevented,
            hidden: $('d-attachment-drop').hidden, count: $('d-attachments-count').textContent, posts: posts().length};
        """, answers([]))
        self.assertEqual(result, dict(ignored=True, shown="Drop files to attach to dm-a1", inside=True, left=True, over=True,
                                      prevented=True, hidden=True, count="1", posts=1))

    def test_board_checks_show_dismissible_errors_without_posting(self):
        result = run_page(page(), OPEN + PICK + r"""
          const large = png('huge.png');
          Object.defineProperty(large, 'size', {value: 11 * 1024 * 1024});
          pick([large, new window.File(['text'], 'plain.txt'), png('shot.png'), png('.hidden.png'),
            png('a/b.png'), png('a\\b.png'), png('x'.repeat(201) + '.png')]);
          await settle();
          const errors = [...$('d-attachments').querySelectorAll('.attachment-error')];
          const text = errors.map(el => el.querySelector('.attachment-status').textContent);
          click(errors[0].querySelector('button'));
          return {text, posts: posts(), remaining: $('d-attachments').querySelectorAll('.attachment-error').length};
        """, answers())
        self.assertEqual(result["text"][:3], ["huge.png is 11.0 MB. The limit is 10 MB.",
            "plain.txt is not a PNG, JPEG, WebP, GIF, PDF or Markdown file.",
            "shot.png is already on this item. Rename the file first."])
        self.assertEqual(len(result["text"]), 7)
        self.assertEqual(result["posts"], [])
        self.assertEqual(result["remaining"], 6)

    def test_server_errors_do_not_stop_batch_or_make_board_readonly(self):
        for status in (415, 409):
            with self.subTest(status=status):
                data = answers([])
                data["/api/r/demo/attach"] = {"status": status, "body": {"error": "File refused"}}
                result = run_page(page(), OPEN + PICK + r"""
                  pick([png('one.png'), png('two.png')]);
                  await settle();
                  return [posts().length, [...document.querySelectorAll('.attachment-error .attachment-status')]
                    .map(el => el.textContent), document.body.classList.contains('readonly'),
                    $('d-attachments-count').textContent];
                """, data)
                reason = "It is not a valid PNG file." if status == 415 else "File refused."
                self.assertEqual(result, [2, [name + " was not added. " + reason
                                             for name in ("one.png", "two.png")], False, "0"])

    def test_multiple_uploads_wait_for_each_answer_and_show_pending_rows(self):
        result = run_page(page(), OPEN + PICK + r"""
          const fetch = window.fetch;
          let release;
          window.fetch = (url, options) => {
            if (!url.endsWith('/attach')) return fetch(url, options);
            routes['/api/r/demo/attach'].body.name = JSON.parse(options.body).name;
            const response = fetch(url, options);
            if (JSON.parse(options.body).name === 'one.png') return new Promise(done => { release = () => done(response); });
            return response;
          };
          pick([png('one.png'), png('two.png')]);
          await settle();
          const before = [posts().map(r => r.body.name), $('d-attachments').textContent];
          release();
          await settle();
          return {before, names: posts().map(r => r.body.name), count: $('d-attachments-count').textContent,
            tiles: tiles().map(el => el.title)};
        """, answers([]))
        self.assertEqual(result["before"][0], ["one.png"])
        self.assertIn("one.png", result["before"][1])
        self.assertIn("two.png", result["before"][1])
        self.assertIn("Uploading…", result["before"][1])
        self.assertEqual(result["names"], ["one.png", "two.png"])
        self.assertEqual(result["tiles"], ["one.png", "two.png"])
        self.assertEqual(result["count"], "2")

    def test_new_item_clears_files_and_ignores_old_upload_results(self):
        result = run_page(page(), OPEN + PICK + r"""
          const fetch = window.fetch;
          let release;
          window.fetch = (url, options) => {
            const response = fetch(url, options);
            return url.endsWith('/attach') ? new Promise(done => { release = () => done(response); }) : response;
          };
          pick([png('new.png')]);
          await settle();
          routes['/api/r/demo/show'] = null;
          click(card('dm-b2'));
          const cleared = [$('d-attachments-count').textContent, tiles().length, $('d-attachments').textContent];
          release();
          await settle();
          return {cleared, count: $('d-attachments-count').textContent, tiles: tiles().length,
            title: $('d-title').value, text: $('d-attachments').textContent};
        """, answers())
        self.assertEqual(result, {"cleared": ["0", 0, ""], "count": "0", "tiles": 0,
                                  "title": "Working", "text": ""})

    def test_readonly_board_and_repo_hide_add_file_and_ignore_drop(self):
        for repo_readonly in (False, True):
            with self.subTest(repo_readonly=repo_readonly):
                data = answers([], writable=repo_readonly)
                if repo_readonly:
                    data["/api/settings"]["body"]["beads_repos"] = ["demo"]
                result = run_page(page(), OPEN + PICK + r"""
                  drag('dragenter');
                  drag('drop', [png('new.png')]);
                  pick([png('new.png')]);
                  await settle();
                  return [window.getComputedStyle($('d-attachment-add')).display,
                    $('d-attachment-drop').hidden, posts()];
                """, data)
                self.assertEqual(result, ["none", True, []])

    def test_upload_url_encodes_file_name(self):
        data = answers([])
        data["/api/r/demo/attach"]["body"]["name"] = "a & b.PNG"
        result = run_page(page(), OPEN + PICK + r"""
          pick([png('a & b.PNG')]);
          await settle();
          return [posts().length, tile('a & b.PNG').querySelector('img').getAttribute('src')];
        """, data)
        self.assertEqual(result, [1, "/api/r/demo/attachment?id=dm-a1&name=a%20%26%20b.PNG"])

    def test_bad_file_does_not_stop_valid_file_or_allow_duplicate_in_batch(self):
        result = run_page(page(), OPEN + PICK + r"""
          pick([new window.File(['text'], 'plain.txt'), png('new.png'), png('new.png')]);
          await settle();
          return [posts().map(r => r.body.name), $('d-attachments-count').textContent,
            [...document.querySelectorAll('.attachment-error .attachment-status')].map(el => el.textContent)];
        """, answers([]))
        self.assertEqual(result, [["new.png"], "1", [
            "plain.txt is not a PNG, JPEG, WebP, GIF, PDF or Markdown file.",
            "new.png is already on this item. Rename the file first."]])

    def test_viewer_returns_focus_to_tile_after_an_upload(self):
        result = run_page(page(), OPEN + PICK + r"""
          click(tile('shot.png'));
          pick([png('new.png')]);
          await settle();
          click($('viewer-close'));
          return [document.activeElement.title, $('d-attachments-count').textContent];
        """, answers())
        self.assertEqual(result, ["shot.png", "5"])

    def test_show_response_during_upload_does_not_duplicate_the_file(self):
        result = run_page(page(), OPEN + PICK + r"""
          const fetch = window.fetch;
          let release;
          window.fetch = (url, options) => {
            const response = fetch(url, options);
            return url.endsWith('/attach') ? new Promise(done => { release = () => done(response); }) : response;
          };
          pick([png('new.png')]);
          await settle();
          routes['/api/r/demo/show'].body[0].attachments = [routes['/api/r/demo/attach'].body];
          await page('loadDetailExtras(state.issues.get(state.open))');
          release();
          await settle();
          return [tiles().map(el => el.title), $('d-attachments-count').textContent];
        """, answers([]))
        self.assertEqual(result, [["new.png"], "1"])

    def test_drop_upload_uses_files_without_requiring_types(self):
        result = run_page(page(), OPEN + PICK + r"""
          const event = new window.Event('drop', {bubbles: true, cancelable: true});
          Object.defineProperty(event, 'dataTransfer', {value: {files: [png('new.png')]}});
          $('detail').dispatchEvent(event);
          await settle();
          return [posts().map(r => r.body.name), $('d-attachments-count').textContent];
        """, answers([]))
        self.assertEqual(result, [["new.png"], "1"])
