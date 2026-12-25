"""Exercise the desk over HTTP with disposable manuscripts and loopback servers."""

from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.parse import quote, urlencode

from desk import Desk, HOST
from ew_project import Project


PDF = b'%PDF-1.7\nsynthetic content\n%%EOF\n'


class DeskTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.state = self.root / 'alternate-state'
        for name in ('private draft.pdf', 'private reference.pdf', 'unregistered.pdf'):
            (self.root / name).write_bytes(PDF)
        self.project = self.make_project('v1')
        self.server = self.start(self.project, self.state)

    def make_project(self, version):
        manifest = self.root / f'review-{version}.json'
        manifest.write_text(json.dumps({
            'name': 'Synthetic review', 'version': version, 'doc': 'draft',
            'documents': [
                {'id': 'draft', 'path': 'private draft.pdf', 'kind': 'manuscript'},
                {'id': 'paper', 'path': 'private reference.pdf',
                 'origin': 'https://example.org/reference.pdf'},
            ],
            'items': [{
                'id': 'S1', 'group': 'G1', 'en': 'Original sentence.', 'page': 2,
                'sources': [{'doc': 'paper', 'pages': [4], 'label': 'Table 2'}],
            }],
        }), encoding='utf-8')
        return Project(manifest)

    def start(self, project, state):
        server = Desk(project, state, port=0)
        self.addCleanup(server.server_close)
        worker = Thread(target=server.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 3)
        self.addCleanup(server.shutdown)
        return server

    def request(self, path, *, server=None, method='GET', body=None, headers=None, status=200):
        server = server or self.server
        con = HTTPConnection(HOST, server.server_port, timeout=3)
        if method == 'GET' and path.split('?')[0] in {'/api/records', '/api/history', '/api/export'}:
            headers = {'X-Review-Dataset': server.dataset, 'X-Review-Workspace': server.workspace,
                       **(headers or {})}
        try:
            con.request(method, path, body=body, headers=headers or {})
            response = con.getresponse()
            content = response.read()
            self.assertEqual(response.status, status, f'{method} {path}: {content[:300]!r}')
            return response.headers, content
        finally:
            con.close()

    def read_json(self, path, **kwargs):
        return json.loads(self.request(path, **kwargs)[1])

    def post(self, path, session, packet, *, headers=None, **kwargs):
        return self.read_json(path, method='POST', body=json.dumps(packet).encode('utf-8'), headers={
            'Origin': self.server.origin, 'X-Review-Session': session,
            'Content-Type': 'application/json', **(headers or {}),
        }, **kwargs)

    def save(self, session, *rows, **kwargs):
        return self.post('/api/save', session, {
            'dataset': self.project.dataset, 'workspace': self.server.workspace, 'records': rows}, **kwargs)

    @staticmethod
    def edit(field, value, *, prior=0, role='一作', scope='s:S1'):
        return dict(role=role, scope=scope, field=field, value=value, prior=prior)

    def test_two_windows_conflict_history_and_snapshot(self):
        window_a = self.read_json('/api/records')
        window_b = self.read_json('/api/records')
        self.assertEqual(window_a, window_b)
        self.assertEqual(window_a['records'], [])
        a, b = window_a['session'], window_b['session']

        initial = self.save(a, self.edit('opinion', '初稿意见'))
        first, = initial['records']
        self.assertEqual(initial['conflicts'], [])
        stale = self.save(b, self.edit('opinion', '过期的覆盖'), self.edit('en', 'New sentence.'))
        rewrite, = stale['records']
        self.assertEqual(rewrite['value'], 'New sentence.')
        self.assertEqual(stale['conflicts'], [first])

        opinion, paragraph = self.save(a, self.edit('opinion', '新稿意见', prior=first['rev']),
                                       self.edit('logic', '段落意见', scope='p:G1'))['records']
        current = self.read_json(f"/api/records?after={first['rev']}")
        self.assertEqual(current['records'], [rewrite, opinion, paragraph])
        self.assertEqual(current['cursor'], paragraph['rev'])
        history = self.read_json('/api/history?scope=s%3AS1')
        self.assertEqual(history['records'], [first, rewrite, opinion])

        snapshot = self.post('/api/snapshot', b, {'dataset': self.project.dataset,
                                                   'workspace': self.server.workspace})
        name = Path(snapshot['path']).name
        self.assertEqual(snapshot['path'], name)
        backup = json.loads((self.state / name).read_text(encoding='utf-8'))
        self.assertEqual(backup['schema'], 'ew-events-v1')
        self.assertEqual(backup['dataset'], self.project.dataset)
        self.assertEqual(backup['records'], [first, rewrite, opinion, paragraph])
        self.request('/' + snapshot['path'], status=404)

    def test_workspace_and_manuscript_isolation(self):
        session = self.read_json('/api/records')['session']
        self.save(session, self.edit('opinion', '仅属于原工作区与原稿'))
        alternate = self.start(self.project, self.root / 'other-state')
        other_project = self.make_project('v2')
        other = self.start(other_project, self.state)

        original = self.read_json('/api/status')
        separate = self.read_json('/api/status', server=alternate)
        changed = self.read_json('/api/status', server=other)
        self.assertEqual(separate['dataset'], original['dataset'])
        self.assertNotEqual(separate['workspace'], original['workspace'])
        self.assertEqual(changed['workspace'], original['workspace'])
        self.assertNotEqual(changed['dataset'], original['dataset'])
        self.assertEqual(self.read_json('/api/records', server=alternate)['records'], [])
        self.assertEqual(self.read_json('/api/history', server=other)['records'], [])
        self.assertFalse(self.project.state.exists())

    def test_unbound_and_mismatched_requests_cannot_access_records(self):
        project = self.read_json('/api/project')
        current = self.read_json('/api/records')
        self.assertEqual(project['workspace'], current['workspace'])
        self.assertEqual(project['workspace'], self.server.workspace)
        for identity in ({}, {'workspace': 'other'}, {'workspace': project['workspace'], 'dataset': 'other'}):
            packet = {'dataset': project['dataset'], **identity, 'records': [self.edit('opinion', 'draft-A')]}
            headers = {'X-Review-Dataset': packet['dataset'], 'X-Review-Workspace': packet.get('workspace', '')}
            for path in ('/api/records?after=0', '/api/history', '/api/export'):
                self.assertEqual(self.read_json(path, headers=headers, status=409)['code'], 'review_identity')
            for path in ('/api/save', '/api/snapshot', '/api/stop'):
                self.post(path, current['session'], packet, status=409)
        self.assertEqual(self.read_json('/api/records'), current)
        self.assertEqual(list(self.state.glob('changes-*.json')), [])

    def test_markdown_locations_and_role_exports(self):
        for share in (False, True):
            with self.subTest(share=share):
                headers, body = self.request(f'/api/ledger?item=S1&share={int(share)}')
                output = body.decode('utf-8')
                self.assertEqual(headers.get_content_type(), 'text/markdown')
                self.assertIn('https://example.org/reference.pdf#page=4', output)
                self.assertIn('稿件第 2 页', output)
                self.assertIn('Table 2', output)
                self.assertNotIn('file:', output)
                self.assertNotIn('private draft.pdf', output)
                if share:
                    self.assertNotIn(self.server.origin, output)
                else:
                    self.assertIn(f'{self.server.origin}/pdf/draft#page=2', output)
                    self.assertIn(f'{self.server.origin}/pdf/paper#page=4', output)

        session = self.read_json('/api/records')['session']
        self.save(session, self.edit('opinion', '一作的意见'), self.edit('en', 'Saved rewrite.'),
                  self.edit('opinion', '二作的意见', role='二作'))
        for format, included, excluded in (('notes', '一作的意见', '二作的意见'),
                                          ('draft', 'Saved rewrite.', 'Original sentence.')):
            with self.subTest(format=format):
                query = urlencode({'format': format, 'role': '一作'})
                headers, body = self.request('/api/export?' + query)
                self.assertEqual(headers.get_content_type(), 'text/markdown')
                self.assertIn(included, body.decode('utf-8'))
                self.assertNotIn(excluded, body.decode('utf-8'))

    def test_pdf_ranges_and_exact_document_ids(self):
        headers, body = self.request('/pdf/draft')
        self.assertEqual(headers.get_content_type(), 'application/pdf')
        self.assertEqual(headers['Accept-Ranges'], 'bytes')
        self.assertEqual(body, PDF)
        for spec, start, end in (('bytes=2-6', 2, 6), ('bytes=-4', len(PDF) - 4, len(PDF) - 1)):
            with self.subTest(range=spec):
                headers, body = self.request('/pdf/draft', headers={'Range': spec}, status=206)
                self.assertEqual(headers['Content-Range'], f'bytes {start}-{end}/{len(PDF)}')
                self.assertEqual(body, PDF[start:end + 1])
        headers, body = self.request('/pdf/draft', method='HEAD')
        self.assertEqual(headers['Content-Length'], str(len(PDF)))
        self.assertEqual(body, b'')
        headers, _ = self.request('/pdf/draft', headers={'Range': f'bytes={len(PDF)}-'}, status=416)
        self.assertEqual(headers['Content-Range'], f'bytes */{len(PDF)}')
        for path in ('/pdf/unregistered.pdf', '/pdf/draft.pdf', '/pdf/' + quote('private draft.pdf'),
                     '/pdf/../unregistered.pdf', '/pdf/draft/extra'):
            with self.subTest(path=path):
                self.request(path, status=404)

    def test_save_rejects_wrong_site_session_and_dataset(self):
        before = self.read_json('/api/records')
        row = self.edit('opinion', '拒绝写入')
        self.save(before['session'], row, headers={'Origin': 'https://example.org'}, status=403)
        self.save(before['session'], row, headers={'Host': 'example.org'}, status=403)
        self.save('stale-session', row, status=403)
        self.post('/api/save', before['session'], {'dataset': 'another-dataset', 'records': [row]}, status=409)
        packet = {'dataset': self.project.dataset, 'records': [row]}
        self.read_json('/api/save', method='POST', body=json.dumps(packet).encode('utf-8'),
                       headers={'Content-Type': 'application/json', 'X-Review-Session': before['session']}, status=403)
        self.assertEqual(self.read_json('/api/records'), before)


if __name__ == '__main__':
    unittest.main()
