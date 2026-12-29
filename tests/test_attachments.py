import base64
import io
import json
from unittest import mock
from urllib.parse import parse_qs, quote, urlsplit

from helpers import ClientCase, DbCase, TempHomeCase

from bd_lite.client import commands, passthrough, settings
from bd_lite.client.api import Api as ClientApi
from bd_lite.client.api import Unreachable
from bd_lite.client.argv import ArgvError, parse
from bd_lite.server import backup, events, jsonl, paths, restore, schema, writes
from bd_lite.server.api import Api, error_response
from bd_lite.server.db import Db
from bd_lite.server.errors import BdError
from bd_lite.server.serve import MAX_BODY, Handler

CAP = 10 * 1024 * 1024
PNG = b'\x89PNG\r\n\x1a\n'
FILES = [('x.png', PNG, 'image/png'), ('x.JPG', b'\xff\xd8\xff', 'image/jpeg'),
         ('x.gif', b'GIF89a', 'image/gif'), ('x.webp', b'RIFF1234WEBP', 'image/webp'),
         ('x.pdf', b'%PDF-1.7', 'application/pdf')]
MD = '# Note\n\n<script>alert(1)</script> café\n'.encode('utf-8')


def payload(issue_id, name='x.png', data=PNG):
    return {'actor': 'Uploader', 'id': issue_id, 'name': name, 'data': base64.b64encode(data).decode('ascii')}


def download(api, issue_id, name='x.png', *, repo='repo', headers=None):
    return api.handle('GET', f'/api/r/{quote(repo, safe="")}/attachment',
                      {'id': [issue_id], 'name': [name]}, headers or {}, b'')


class AttachmentsTest(DbCase):
    def setUp(self):
        super().setUp()
        self.api = Api(self.db)
        self.issue = self.create()

    def upload(self, body=None):
        return self.api.handle('POST', '/api/r/repo/attach', {}, {'X-BD-Lite': '1'},
                               json.dumps(body or payload(self.issue)).encode('utf-8'))

    def remove(self, issue_id=None, name='x.png', **fields):
        body = {'actor': 'Remover', 'id': issue_id or self.issue, 'name': name, **fields}
        return self.api.handle('POST', '/api/r/repo/attachment-delete', {}, {'X-BD-Lite': '1'},
                               json.dumps(body).encode())

    def test_delete_keeps_other_files_updates_item_and_exports_event(self):
        self.upload()
        self.upload(payload(self.issue, 'keep.png'))
        with mock.patch('bd_lite.server.clock.now', return_value='2030-02-03T04:05:06Z'):
            response = self.remove()
        self.assertEqual(response.status, 200)
        self.assertEqual(json.loads(response.body), {'id': self.issue, 'name': 'x.png',
                                                    'removed_at': '2030-02-03T04:05:06Z', 'removed_by': 'Remover'})
        self.assertEqual(download(self.api, self.issue).status, 404)
        self.assertEqual(download(self.api, self.issue, 'keep.png').body, PNG)
        with self.db.read() as conn:
            self.assertEqual(conn.execute('SELECT updated_at FROM issues WHERE id = ?',
                                          (self.issue,)).fetchone()[0], '2030-02-03T04:05:06Z')
        exported = json.loads(self.api.handle('GET', '/api/r/repo/events', {'issue': [self.issue]}, {}, b'').body)
        event = exported[-1]
        self.assertEqual((event['op'], event['actor'], event['attachment']),
                         ('attachment_remove', 'Remover', {'name': 'x.png'}))
        self.assertEqual(event['issue_id'], self.issue)
        self.assertEqual(event['issue']['updated_at'], '2030-02-03T04:05:06Z')
        self.assertEqual(self.upload().status, 200)

    def test_delete_missing_item_or_file_writes_nothing(self):
        self.upload()
        self.db.write(lambda c: writes.add_repo(c, 'other', 'ot'))
        other = self.db.write(lambda c: writes.create(c, 'ot', 'Claude', '', {'title': 'Other'}))['id']
        with self.db.read() as conn:
            before = list(conn.iterdump())
        for issue_id, name, message in [('gx-missing', 'x.png', 'no issue found'),
                                         (other, 'x.png', 'no issue found'),
                                         (self.issue, 'missing.png', f'attachment "missing.png" not found on {self.issue}')]:
            with self.subTest(issue_id=issue_id, name=name):
                response = self.remove(issue_id, name)
                self.assertEqual(response.status, 404)
                self.assertIn(message, json.loads(response.body)['error'])
                with self.db.read() as conn:
                    self.assertEqual(list(conn.iterdump()), before)

    def test_delete_requires_text_fields(self):
        for field in ('actor', 'id', 'name'):
            with self.subTest(field=field):
                response = self.remove(**{field: 1})
                self.assertEqual(response.status, 400)
                self.assertIn('must be text', json.loads(response.body)['error'])

    def test_delete_event_survives_journal_import(self):
        self.upload()
        self.assertEqual(self.remove().status, 200)
        with self.db.read() as conn:
            journal = [json.dumps(event) for event in events.export(conn, 'gx')]
            issues = list(jsonl.export_lines(conn, 'gx', include_all=True))
        self.db.write(lambda c: (c.execute('DELETE FROM events'),
                                 jsonl.replace_repo(c, 'repo', 'gx', issues, journal)))
        with self.db.read() as conn:
            self.assertEqual(events.export(conn, 'gx')[-1]['attachment'], {'name': 'x.png'})

    def assert_refused(self, body, status, message):
        response = self.upload(body)
        error = json.loads(response.body)
        self.assertEqual((response.status, error['exit']), (status, 1), error)
        self.assertIn(message, error['error'])
        return error

    def test_allowed_types_are_stored_and_listed_without_blobs(self):
        files = FILES + [('other.jpeg', b'\xff\xd8\xff', 'image/jpeg'), ('other.gif', b'GIF87a', 'image/gif')]
        for name, data, content_type in files:
            with self.subTest(name=name), mock.patch('bd_lite.server.clock.now', return_value='2030-01-02T03:04:05Z'):
                response = self.upload(payload(self.issue, name, data))
                result = json.loads(response.body)
                self.assertEqual(response.status, 200, result)
                self.assertEqual(result, {'id': self.issue, 'name': name, 'content_type': content_type,
                                         'size': len(data), 'created_at': '2030-01-02T03:04:05Z', 'created_by': 'Uploader'})
                self.assertEqual(download(self.api, self.issue, name).body, data)
                with self.db.read() as conn:
                    stored = conn.execute('SELECT data, created_by FROM attachments WHERE issue_id = ? AND name = ?',
                                          (self.issue, name)).fetchone()
                self.assertEqual(tuple(stored), (data, 'Uploader'))
        shown = json.loads(self.api.handle('GET', '/api/r/repo/show', {'id': [self.issue]}, {}, b'').body)[0]
        self.assertEqual(shown['updated_at'], '2030-01-02T03:04:05Z')
        self.assertNotIn('attachment_count', shown)
        self.assertEqual(len(shown['attachments']), 7)
        for item in shown['attachments']:
            self.assertEqual(set(item), {'name', 'content_type', 'size', 'created_at', 'created_by', 'url'})
            url = urlsplit(item['url'])
            response = self.api.handle('GET', url.path, parse_qs(url.query), {}, b'')
            self.assertEqual((response.status, len(response.body)), (200, item['size']))
        with self.db.read() as conn:
            journal = events.export(conn, 'gx')
        self.assertEqual([(event['op'], event['actor'], event.get('attachment')) for event in journal[1:]],
                         [('attachment_add', 'Uploader', {'name': name}) for name, _, _ in files])
        self.assertEqual(journal[-1]['issue']['updated_at'], shown['updated_at'])

    def test_list_counts_only_issues_with_attachments(self):
        empty = self.create(title='No files')
        self.assertEqual(self.upload().status, 200)
        self.assertEqual(self.upload(payload(self.issue, 'other.png')).status, 200)
        response = self.api.handle('GET', '/api/r/repo/list', {}, {}, b'')
        self.assertEqual(response.status, 200)
        items = {item['id']: item for item in json.loads(response.body)}
        self.assertEqual(items[self.issue]['attachment_count'], 2)
        self.assertNotIn('attachment_count', items[empty])

    def test_show_omits_empty_attachments(self):
        response = self.api.handle('GET', '/api/r/repo/show', {'id': [self.issue]}, {}, b'')
        self.assertNotIn('attachments', json.loads(response.body)[0])

    def test_size_boundary(self):
        too_big = payload(self.issue, data=PNG + b'x' * (CAP + 1 - len(PNG)))
        self.assert_refused(too_big, 413, 'the cap is 10 MB')
        self.assertEqual(self.upload(payload(self.issue, data=PNG + b'x' * (CAP - len(PNG)))).status, 200)
        self.assertEqual(len(download(self.api, self.issue).body), CAP)

    def test_unknown_types_and_wrong_extensions(self):
        for name, data in [('x.svg', b'<svg/>'), ('x.html', b'<html>'), ('x.htm', b'# md'), ('x.txt', b'plain text'),
                           ('x.markdown', b'# md'), ('x.svg', MD), ('x.png', b'<html>'), ('x.md', b'# bad \xff\xfe'),
                           ('md', b'# no suffix')]:
            with self.subTest(name=name, data=data):
                self.assert_refused(payload(self.issue, name, data), 415,
                                    f'unknown file type for "{name}": only PNG, JPEG, WebP, GIF, PDF and UTF-8 Markdown (.md) are allowed')
        self.assert_refused(payload(self.issue, 'x.md', b'%PDF-1.7'), 415, 'does not match its content (PDF)')
        self.assert_refused(payload(self.issue, 'x.pdf'), 415, 'does not match its content (PNG)')
        self.assert_refused(payload(self.issue, 'x.png', b'%PDF-'), 415, 'does not match its content (PDF)')
        self.assert_refused(payload(self.issue, 'x.webp', b'RIFF1234WAVE'), 415, 'unknown file type')

    def test_bad_base64_is_refused(self):
        for data in ('!!!', 'a', 'aGVsbG8=\n', 'é', 1, None):
            with self.subTest(data=data):
                self.assert_refused({**payload(self.issue), 'data': data}, 400, 'base64')

    def test_bad_names_are_refused(self):
        for name in ('../x.png', 'a/b.png', 'a\\b.png', '.png', '', 'a\n.png', 'a\x7f.png', 'a\x85.png', 'a' * 197 + '.png', None):
            with self.subTest(name=name):
                self.assert_refused(payload(self.issue, name), 400, 'file name')
        self.assertEqual(self.upload(payload(self.issue, 'a' * 196 + '.png')).status, 200)

    def test_duplicate_name_requires_rename_and_preserves_original(self):
        self.assertEqual(self.upload().status, 200)
        self.assert_refused(payload(self.issue, data=PNG + b'new'), 409, 'rename')
        self.assertEqual(download(self.api, self.issue).body, PNG)

    def test_unknown_issue_and_cross_repo_issue_are_refused(self):
        self.assert_refused(payload('gx-missing'), 404, 'no issue found')
        self.db.write(lambda c: writes.add_repo(c, 'other', 'ot'))
        other = self.db.write(lambda c: writes.create(c, 'ot', 'Claude', '', {'title': 'Other'}))['id']
        self.assert_refused(payload(other), 404, 'no issue found')
        self.upload()
        self.assertEqual(download(self.api, self.issue, repo='other').status, 404)

    def test_read_only_and_beads_mode_refuse_uploads_but_allow_downloads(self):
        self.upload()
        self.db.write(lambda c: writes.set_writable(c, False))
        self.assert_refused(payload(self.issue, 'new.png'), 409, 'read-only')
        self.assertEqual(download(self.api, self.issue).status, 200)
        self.db.write(lambda c: (writes.set_writable(c, True), writes.set_modes(c, {'repo': 'beads'}, None)))
        self.assert_refused(payload(self.issue, 'new.png'), 409, 'beads mode')
        self.assertEqual(download(self.api, self.issue).status, 200)

    def test_serving_uses_safe_headers(self):
        for name, data, content_type in FILES:
            with self.subTest(name=name):
                self.upload(payload(self.issue, name, data))
                response = download(self.api, self.issue, name)
                self.assertEqual((response.status, response.body, response.content_type), (200, data, content_type))
                self.assertEqual(response.headers['X-Content-Type-Options'], 'nosniff')
                self.assertEqual(response.headers['Content-Security-Policy'], "default-src 'none'; sandbox")
                disposition = 'attachment' if name.endswith('.pdf') else 'inline'
                self.assertEqual(response.headers['Content-Disposition'],
                                 f'{disposition}; filename="{name}"; filename*=UTF-8\'\'{quote(name, safe="")}')

    def test_markdown_is_stored_whole_and_served_as_plain_text(self):
        for name, data in [('note.md', MD), ('UPPER.MD', b'# Upper'), ('empty.md', b''), ('big.md', b'#' * CAP)]:
            with self.subTest(name=name):
                response = self.upload(payload(self.issue, name, data))
                result = json.loads(response.body)
                self.assertEqual((response.status, result['content_type'], result['size']), (200, 'text/markdown', len(data)))
                served = download(self.api, self.issue, name)
                self.assertEqual((served.status, served.body), (200, data))
                self.assertEqual(served.content_type, 'text/plain; charset=utf-8')
                self.assertEqual(served.headers['X-Content-Type-Options'], 'nosniff')
                self.assertEqual(served.headers['Content-Security-Policy'], "default-src 'none'; sandbox")
                self.assertTrue(served.headers['Content-Disposition'].startswith('inline; '))
        self.assert_refused(payload(self.issue, 'over.md', b'#' * (CAP + 1)), 413, 'the cap is 10 MB')
        shown = json.loads(self.api.handle('GET', '/api/r/repo/show', {'id': [self.issue]}, {}, b'').body)[0]
        self.assertIn({'name': 'note.md', 'content_type': 'text/markdown', 'size': len(MD)},
                      [{k: item[k] for k in ('name', 'content_type', 'size')} for item in shown['attachments']])

    def test_tampered_markdown_is_refused(self):
        self.upload(payload(self.issue, 'note.md', MD))
        for data in (b'\xff\xfe', PNG):
            self.db.write(lambda c: c.execute('UPDATE attachments SET data = ?', (data,)))
            response = download(self.api, self.issue, 'note.md')
            self.assertEqual(response.status, 500)
            self.assertIn('content type', json.loads(response.body)['error'])

    def test_missing_and_tampered_attachment_are_refused(self):
        self.assertEqual(download(self.api, self.issue).status, 404)
        self.upload()
        for data in (b'<html>', b'%PDF-'):
            self.db.write(lambda c: c.execute('UPDATE attachments SET data = ?', (data,)))
            response = download(self.api, self.issue)
            self.assertEqual(response.status, 500)
            self.assertIn('content type', json.loads(response.body)['error'])

    def test_disposition_and_show_url_escape_the_name_and_repo(self):
        name, repo = 'café".png', 'répo /x'
        self.upload(payload(self.issue, name))
        self.db.write(lambda c: c.execute('UPDATE repos SET name = ?', (repo,)))
        response = download(self.api, self.issue, name, repo=repo)
        self.assertEqual(response.headers['Content-Disposition'],
                         'inline; filename="caf__.png"; filename*=UTF-8\'\'caf%C3%A9%22.png')
        shown = self.api.handle('GET', f'/api/r/{quote(repo, safe="")}/show', {'id': [self.issue]}, {}, b'')
        url = json.loads(shown.body)[0]['attachments'][0]['url']
        self.assertEqual(url, f'/api/r/{quote(repo, safe="")}/attachment?id={self.issue}&name=caf%C3%A9%22.png')

    def test_download_requires_token_and_allowed_host(self):
        self.upload()
        api = Api(self.db, 'secret')
        self.assertEqual(download(api, self.issue).status, 401)
        self.assertEqual(download(api, self.issue, headers={'Authorization': 'Bearer secret'}).body, PNG)
        self.assertEqual(download(self.api, self.issue, headers={'Host': 'evil.example'}).status, 403)
        response = api.handle('POST', '/api/r/repo/attach', {}, {'X-BD-Lite': '1'}, json.dumps(payload(self.issue)).encode())
        self.assertEqual(response.status, 401)

    def test_replace_keeps_attachments_and_remove_deletes_only_its_prefix(self):
        self.upload()
        self.db.write(lambda c: writes.add_repo(c, 'other', 'ot'))
        other = self.db.write(lambda c: writes.create(c, 'ot', 'Claude', '', {'title': 'Other'}))['id']
        response = self.api.handle('POST', '/api/r/other/attach', {}, {'X-BD-Lite': '1'}, json.dumps(payload(other)).encode())
        self.assertEqual(response.status, 200)
        with self.db.read() as conn:
            lines = list(jsonl.export_lines(conn, 'gx', include_all=True))
        self.db.write(lambda c: jsonl.replace_repo(c, 'repo', 'gx', lines, []))
        self.assertEqual(download(self.api, self.issue).body, PNG)
        self.db.write(lambda c: writes.remove_repo(c, 'repo', True))
        with self.db.read() as conn:
            self.assertEqual([tuple(r) for r in conn.execute('SELECT prefix, issue_id FROM attachments')], [('ot', other)])


class AttachmentBodyLimitTest(TempHomeCase):
    def test_oversized_content_length_never_reads_body_or_calls_api(self):
        handler = object.__new__(Handler)
        handler.path = '/api/r/repo/attach'
        handler.headers = {'Content-Length': str(MAX_BODY + 1)}
        handler.rfile = mock.Mock()
        handler.wfile = io.BytesIO()
        handler.server = mock.Mock()
        handler.send_response = mock.Mock()
        handler.send_header = mock.Mock()
        handler.end_headers = mock.Mock()
        handler._dispatch('POST')
        handler.rfile.read.assert_not_called()
        handler.server.api.handle.assert_not_called()
        handler.send_response.assert_called_once_with(413)
        expected = error_response(BdError('request body exceeds the 16 MB cap', status=413))
        self.assertEqual(json.loads(handler.wfile.getvalue()), json.loads(expected.body))


class AttachmentStorageTest(TempHomeCase):
    def test_v4_database_upgrades_and_gains_attachments(self):
        db = Db(paths.db_path())
        db.write(lambda c: (c.execute('DROP TABLE attachments'), c.execute('PRAGMA user_version = 4')))
        db.close()
        db = Db(paths.db_path())
        self.addCleanup(db.close)
        with db.read() as conn:
            self.assertEqual(conn.execute('PRAGMA user_version').fetchone()[0], 6)
            self.assertEqual(schema.SCHEMA_VERSION, 6)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM attachments').fetchone()[0], 0)

    def test_v5_database_gains_event_attachment_and_keeps_history(self):
        db = Db(paths.db_path())
        db.write(lambda c: (writes.add_repo(c, 'repo', 'gx'),
                            writes.create(c, 'gx', 'Claude', '', {'title': 'Kept'}),
                            c.execute('ALTER TABLE events DROP COLUMN attachment'),
                            c.execute('PRAGMA user_version = 5')))
        db.close()
        db = Db(paths.db_path())
        self.addCleanup(db.close)
        with db.read() as conn:
            self.assertEqual(conn.execute('PRAGMA user_version').fetchone()[0], 6)
            self.assertIn('attachment', [row[1] for row in conn.execute('PRAGMA table_info(events)')])
            self.assertEqual(conn.execute('SELECT attachment FROM events').fetchone()[0], None)
            self.assertEqual(events.export(conn, 'gx')[0]['issue']['title'], 'Kept')

    def test_backup_and_restore_include_attachment_bytes(self):
        db = Db(paths.db_path())
        db.write(lambda c: (writes.add_repo(c, 'repo', 'gx'), writes.set_writable(c, True)))
        issue = db.write(lambda c: writes.create(c, 'gx', 'Claude', '', {'title': 'Backed up'}))['id']
        api = Api(db)
        response = api.handle('POST', '/api/r/repo/attach', {}, {'X-BD-Lite': '1'}, json.dumps(payload(issue)).encode())
        self.assertEqual(response.status, 200)
        api.handle('POST', '/api/r/repo/attach', {}, {'X-BD-Lite': '1'}, json.dumps(payload(issue, 'old.png')).encode())
        response = api.handle('POST', '/api/r/repo/attachment-delete', {}, {'X-BD-Lite': '1'},
                              json.dumps({'actor': 'Remover', 'id': issue, 'name': 'old.png'}).encode())
        self.assertEqual(response.status, 200)
        folder = self.tmp / 'snapshot'
        with db.read() as conn:
            backup.write_snapshot(conn, folder)
        db.write(lambda c: c.execute('DELETE FROM attachments'))
        db.close()
        stopped, started = mock.Mock(), mock.Mock()
        with mock.patch.object(restore, 'Api') as restore_api:
            restore_api.return_value.get.side_effect = Unreachable('http://127.0.0.1:1')
            result = restore.main(str(folder / 'tracker.db'), yes=True, stop=stopped, start=started,
                                  url='http://127.0.0.1:1', stamp='20300109-033000', check_service=lambda: '')
        self.assertEqual(result, 0)
        stopped.assert_called_once()
        started.assert_called_once()
        restored = Db(paths.db_path())
        self.addCleanup(restored.close)
        response = download(Api(restored), issue)
        self.assertEqual((response.status, response.body), (200, PNG))
        with restored.read() as conn:
            self.assertEqual(events.export(conn, 'gx')[-1]['attachment'], {'name': 'old.png'})


class AttachmentClientTest(ClientCase):
    def test_remove_plain_output_history_and_reattach(self):
        issue = self.create()
        (self.repo_dir / 'x.png').write_bytes(PNG)
        self.assertEqual(self.bd('attach', issue, 'x.png')[2], 0)
        self.assertEqual(self.bd('attachment', 'remove', issue, 'x.png', '--actor', 'Remover'),
                         (f'✓ Removed attachment x.png from {issue}\n', '', 0))
        history = json.loads(self.bd('history', issue, '--json')[0])
        self.assertEqual((history[-1]['op'], history[-1]['actor'], history[-1]['attachment']),
                         ('attachment_remove', 'Remover', {'name': 'x.png'}))
        self.assertEqual(self.bd('attach', issue, 'x.png')[2], 0)

    def test_remove_json_answer_and_missing_item_or_file(self):
        issue = self.create()
        (self.repo_dir / 'x.png').write_bytes(PNG)
        self.assertEqual(self.bd('attach', issue, 'x.png')[2], 0)
        out, err, code = self.bd('attachment', 'remove', issue, 'x.png', '--json', '--actor', 'Remover')
        self.assertEqual((err, code), ('', 0))
        answer = json.loads(out)
        self.assertEqual(answer, {'id': issue, 'name': 'x.png', 'removed_by': 'Remover',
                                  'removed_at': answer['removed_at']})
        for issue_id, message in [('gx-missing', 'no issue found'),
                                  (issue, f'attachment "x.png" not found on {issue}')]:
            out, err, code = self.bd('attachment', 'remove', issue_id, 'x.png')
            self.assertEqual((out, code), ('', 1))
            self.assertIn(message, err)
        out, err, code = self.bd('attachment', '--help')
        self.assertEqual((err, code), ('', 0))
        self.assertIn('attachment remove <id> <name>', out)

    def test_upload_download_and_show_end_to_end(self):
        issue = self.create()
        (self.repo_dir / 'x.png').write_bytes(PNG)
        out, err, code = self.bd('attach', issue, 'x.png', '--actor', 'Uploader')
        self.assertEqual((out, err, code), (f'Attached x.png to {issue} (8 bytes, image/png)\n', '', 0))
        out, err, code = self.bd('show', issue)
        self.assertEqual((err, code), ('', 0))
        self.assertIn('ATTACHMENTS\n  x.png · image/png · 8 bytes · ', out)
        self.assertIn(' · Uploader\n', out)
        self.assertIn(f'  Get one with: bd attachment get {issue} <name> --out <path>\n', out)
        out, err, code = self.bd('attachment', 'get', issue, 'x.png', '--out', 'saved.png')
        self.assertEqual((out, err, code), ('Saved saved.png\n', '', 0))
        self.assertEqual((self.repo_dir / 'saved.png').read_bytes(), PNG)
        self.assertEqual(ClientApi(self.url).get_bytes('/api/r/repo/attachment', {'id': issue, 'name': 'x.png'}), PNG)
        out, _, code = self.bd('attach', issue, 'x.png', '--actor', 'Uploader')
        self.assertEqual((out, code), ('', 1))
        self.assertEqual(self.bd('attachment', 'get', issue, 'missing.png')[2], 1)
        self.assertFalse((self.repo_dir / 'missing.png').exists())

    def test_markdown_round_trip_end_to_end(self):
        issue = self.create()
        (self.repo_dir / 'note.md').write_bytes(MD)
        out, err, code = self.bd('attach', issue, 'note.md', '--actor', 'Uploader')
        self.assertEqual((out, err, code), (f'Attached note.md to {issue} ({len(MD)} bytes, text/markdown)\n', '', 0))
        out, err, code = self.bd('show', issue, '--json')
        self.assertEqual((err, code), ('', 0))
        self.assertEqual([a['name'] for a in json.loads(out)[0]['attachments']], ['note.md'])
        self.assertEqual(self.bd('attachment', 'get', issue, 'note.md', '--out', 'saved.md'), ('Saved saved.md\n', '', 0))
        self.assertEqual((self.repo_dir / 'saved.md').read_bytes(), MD)
        (self.repo_dir / 'page.html').write_bytes(b'<html></html>')
        out, err, code = self.bd('attach', issue, 'page.html', '--actor', 'Uploader')
        self.assertEqual((out, code), ('', 1))
        self.assertIn('unknown file type', err)

    def test_json_upload_and_default_output_refuses_overwrite_unless_forced(self):
        issue = self.create()
        (self.repo_dir / 'x.png').write_bytes(PNG)
        out, err, code = self.bd('attach', issue, 'x.png', '--json', '--actor', 'Uploader')
        self.assertEqual((err, code), ('', 0))
        self.assertEqual((json.loads(out)['created_by'], json.loads(out)['name']), ('Uploader', 'x.png'))
        (self.repo_dir / 'x.png').unlink()
        self.assertEqual(self.bd('attachment', 'get', issue, 'x.png'), ('Saved x.png\n', '', 0))
        (self.repo_dir / 'x.png').write_bytes(b'keep me')
        for args in ((), ('--out', 'x.png')):
            out, err, code = self.bd('attachment', 'get', issue, 'x.png', *args)
            self.assertEqual((out, code), ('', 1))
            self.assertIn('--force', err)
            self.assertEqual((self.repo_dir / 'x.png').read_bytes(), b'keep me')
        self.assertEqual(self.bd('attachment', 'get', issue, 'x.png', '--out', 'x.png', '--force')[2], 0)
        self.assertEqual((self.repo_dir / 'x.png').read_bytes(), PNG)

    def test_client_size_cap_and_file_errors_fail_without_posting(self):
        issue = self.create()
        (self.repo_dir / 'huge.png').write_bytes(PNG + b'x' * (CAP + 1 - len(PNG)))
        with mock.patch.object(ClientApi, 'post') as post:
            for file in ('huge.png', 'missing.png'):
                out, err, code = self.bd('attach', issue, file, '--actor', 'Uploader')
                self.assertEqual((out, code), ('', 1))
                self.assertIn('10 MB' if file == 'huge.png' else 'cannot read', err)
            post.assert_not_called()

    def test_prime_and_help_name_attachment_commands(self):
        out, err, code = self.bd('prime')
        self.assertEqual((err, code), ('', 0))
        section = out.split('## Attachments\n', 1)[1].split('\n## ', 1)[0]
        for expected in ('bd attach <id> <file>', 'bd attachment get <id> <name> --out <path>',
                         'PNG', 'JPEG', 'WebP', 'GIF', 'PDF', '`.md`', '10 MB', 'bd show'):
            self.assertIn(expected, section)
        help_text = self.bd('help')[0]
        self.assertIn('attach', help_text)
        self.assertIn('attachment get', help_text)
        self.assertIn('attach', commands.HANDLERS)
        self.assertIn('attachment get', commands.HANDLERS)

    def test_beads_mode_follows_the_existing_passthrough_pattern(self):
        self.db.write(lambda c: writes.set_modes(c, {'repo': 'beads'}, None))
        (settings.config_home() / 'modes.json').unlink(missing_ok=True)
        with mock.patch.object(passthrough, 'run_real_bd', return_value=7) as run:
            for args in (('attach', 'gx-abc', 'x.png'), ('attachment', 'get', 'gx-abc', 'x.png'),
                         ('attachment', 'remove', 'gx-abc', 'x.png')):
                self.assertEqual(self.bd(*args)[2], 7)
                run.assert_called_with(list(args), '')


class AttachmentClientUnitTest(TempHomeCase):
    def setUp(self):
        super().setUp()
        self.api = mock.create_autospec(ClientApi, instance=True)
        self.ctx = commands.Context(self.api, 'repo', self.tmp, self.tmp, explicit_actor='Uploader')

    def test_remove_sends_actor_and_prints_plain_or_json_answer(self):
        self.api.post.return_value = {'id': 'gx-abc', 'name': 'x.png', 'removed_at': '2030-01-02T03:04:05Z',
                                      'removed_by': 'Uploader'}
        result = commands.run(parse(['attachment', 'remove', 'gx-abc', 'x.png']), self.ctx)
        self.assertEqual(result.stdout, '✓ Removed attachment x.png from gx-abc\n')
        self.api.post.assert_called_once_with('/api/r/repo/attachment-delete',
                                              {'actor': 'Uploader', 'id': 'gx-abc', 'name': 'x.png'})
        result = commands.run(parse(['attachment', 'remove', 'gx-abc', 'x.png', '--json']), self.ctx)
        self.assertEqual(json.loads(result.stdout), self.api.post.return_value)
        self.api.reset_mock()
        with self.assertRaisesRegex(ArgvError, 'attachment remove <id> <name>'):
            commands.run(parse(['attachment', 'remove', 'gx-abc']), self.ctx)
        self.api.post.assert_not_called()

    def test_attach_encodes_binary_and_checks_the_cap_before_posting(self):
        (self.tmp / 'x.png').write_bytes(PNG)
        self.api.post.return_value = {'id': 'gx-abc', 'name': 'x.png', 'size': len(PNG), 'content_type': 'image/png'}
        result = commands.run(parse(['attach', 'gx-abc', 'x.png']), self.ctx)
        self.assertEqual(result.stdout, 'Attached x.png to gx-abc (8 bytes, image/png)\n')
        self.api.post.assert_called_once_with('/api/r/repo/attach', payload('gx-abc'))
        result = commands.run(parse(['attach', 'gx-abc', 'x.png', '--json']), self.ctx)
        self.assertEqual(json.loads(result.stdout), self.api.post.return_value)
        (self.tmp / 'x.png').write_bytes(PNG + b'x' * (CAP + 1 - len(PNG)))
        self.api.reset_mock()
        with self.assertRaisesRegex(ArgvError, '10 MB'):
            commands.run(parse(['attach', 'gx-abc', 'x.png']), self.ctx)
        self.api.post.assert_not_called()

    def test_get_defaults_to_name_and_protects_existing_output(self):
        self.api.get_bytes.return_value = PNG
        result = commands.run(parse(['attachment', 'get', 'gx-abc', 'x.png']), self.ctx)
        self.assertEqual(result.stdout, 'Saved x.png\n')
        self.assertEqual((self.tmp / 'x.png').read_bytes(), PNG)
        self.api.get_bytes.assert_called_once_with('/api/r/repo/attachment', {'id': 'gx-abc', 'name': 'x.png'})
        (self.tmp / 'x.png').write_bytes(b'keep')
        self.api.reset_mock()
        with self.assertRaisesRegex(ArgvError, '--force'):
            commands.run(parse(['attachment', 'get', 'gx-abc', 'x.png', '--out', 'x.png']), self.ctx)
        self.assertEqual((self.tmp / 'x.png').read_bytes(), b'keep')
        self.api.get_bytes.assert_not_called()
        commands.run(parse(['attachment', 'get', 'gx-abc', 'x.png', '--force']), self.ctx)
        self.assertEqual((self.tmp / 'x.png').read_bytes(), PNG)

    def test_show_text_and_prime_describe_attachments(self):
        from bd_lite.client import text

        item = {'id': 'gx-abc', 'title': 'A task', 'status': 'open', 'issue_type': 'task', 'priority': 2,
                'attachments': [{'name': 'x.png', 'content_type': 'image/png', 'size': 8,
                                 'created_at': '2030-01-02T03:04:05Z', 'created_by': 'Uploader'}]}
        shown = text.show_text(item, [])
        self.assertIn('ATTACHMENTS\n  x.png · image/png · 8 bytes · 2030-01-02 · Uploader\n', shown)
        self.assertIn('  Get one with: bd attachment get gx-abc <name> --out <path>\n', shown)
        self.api.get.side_effect = [[], {"new_version": None}]
        guide = commands.run(parse(['prime']), self.ctx).stdout
        section = guide.split('## Attachments\n', 1)[1].split('\n## ', 1)[0]
        for expected in ('bd attach <id> <file>', 'bd attachment get <id> <name> --out <path>',
                         'PNG', 'JPEG', 'WebP', 'GIF', 'PDF', '`.md`', '10 MB', 'bd show'):
            self.assertIn(expected, section)
