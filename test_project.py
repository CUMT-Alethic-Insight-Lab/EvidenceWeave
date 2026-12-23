import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ew_project import Project


PDF = b'%PDF-1.7\nold\n%%EOF\n'
PDF_CHANGED = b'%PDF-1.7\nnew\n%%EOF\n'


class ProjectTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.manifest = self.root / 'paper.json'
        self.draft = self.root / 'private manuscript.pdf'
        self.draft.write_bytes(PDF)

    def load(self, **fields):
        raw = {'name': 'Sample', 'items': [{'id': 'S1', 'en': 'Example.'}], **fields}
        self.manifest.write_text(json.dumps(raw), encoding='utf-8')
        return Project(self.manifest)

    def test_static_defaults_and_scopes(self):
        project = self.load()
        data = project.data
        self.assertRegex(data['dataset'], '^[0-9a-f]{64}$')
        self.assertEqual(data['dataset'], project.dataset)
        self.assertEqual(data['doc'], '')
        self.assertEqual(data['previousDoc'], '')
        self.assertEqual(data['previousItems'], [])
        self.assertFalse(data['hasCorpus'])
        self.assertFalse(data['hasSemantic'])
        self.assertEqual(data['items'][0], {
            'id': 'S1', 'tag': '01', 'section': '', 'group': 'S1', 'kind': 'text',
            'en': 'Example.', 'zh': '', 'loc': '', 'page': 0, 'priority': False, 'hint': '',
            'oldId': '', 'match': 'unpaired', 'link': '', 'sources': [],
        })
        self.assertEqual(project.scopes, {'s': {'S1'}, 'e': set(), 'p': {'S1'}})
        self.assertEqual(project.state, self.root / 'state')

    def test_documents_and_corpus_use_public_projection(self):
        html = self.root / 'private article.html'
        html.write_text('<script>private</script>', encoding='utf-8')
        corpus = self.root / 'private corpus.jsonl'
        corpus.write_text('{"doc":"paper","page":1,"body":"One"}\n', encoding='utf-8')
        review = self.load(
            doc='draft', previousDoc='draft', corpus=corpus.name,
            semantic={'model': 'private model', 'vectors': 'private vectors', 'python': 'private interpreter'},
            documents=[
                {'id': 'draft', 'path': self.draft.name, 'kind': 'manuscript', 'pages': 2,
                 'title': 'Manuscript', 'sha256': hashlib.sha256(PDF).hexdigest().upper()},
                {'id': 'paper', 'path': str(html), 'origin': 'https://example.com/article'},
            ],
            previousItems=[{'id': 'V1.2', 'en': 'Previous.'}],
            items=[
                {'id': 'S1', 'en': 'Previous.', 'tag': '01', 'group': '01.3', 'oldId': 'V1.2', 'match': 'same',
                 'sources': [{'doc': 'paper', 'pages': [8, 9], 'via': 'cite', 'anchor': 'entry point',
                              'direction': '支持', 'secret': 'never send this'}]},
                {'id': 'S2', 'en': 'Reworded.', 'tag': '01', 'group': '01.3', 'oldId': 'V1.2', 'match': 'candidate'},
            ],
        )
        self.assertEqual(review.files, {'draft': self.draft})
        self.assertEqual(review.paths, {'draft': self.draft, 'paper': html})
        self.assertEqual(review.corpus, corpus)
        self.assertEqual(review.semantic['model'], str(self.root / 'private model'))
        self.assertTrue(review.data['hasCorpus'])
        self.assertTrue(review.data['hasSemantic'])
        self.assertEqual(review.data['documents'][0]['sha256'], hashlib.sha256(PDF).hexdigest())
        self.assertEqual(review.data['documents'][1]['format'], 'text')
        self.assertEqual(review.data['documents'][1]['origin'], 'https://example.com/article')
        self.assertEqual(review.data['items'][0]['sources'][0]['anchor'], 'entry point')
        self.assertEqual(review.scopes, {'s': {'S1', 'S2'}, 'e': {'S1.1'}, 'p': {'01.3'}})
        self.assertNotIn('never send this', json.dumps(review.data))
        self.assertNotIn('direction', json.dumps(review.data))
        self.assertNotIn('private', json.dumps(review.data))
        with review.open_pdf('draft') as file:
            self.assertEqual(file.read(), PDF)
        with self.assertRaises(ValueError):
            review.open_pdf('paper')

    def test_pdf_declared_hash_detects_same_size_and_timestamp_change(self):
        docs = [{'id': 'draft', 'path': self.draft.name, 'sha256': hashlib.sha256(PDF).hexdigest()}]
        original = self.load(documents=docs)
        before = self.draft.stat()
        self.draft.write_bytes(PDF_CHANGED)
        os.utime(self.draft, ns=(before.st_atime_ns, before.st_mtime_ns))
        with self.assertRaisesRegex(ValueError, 'contents'):
            self.load(documents=docs)
        with self.assertRaisesRegex(ValueError, 'changed'):
            original.open_pdf('draft')

    def test_dataset_depends_on_content_and_not_path_or_formatting(self):
        docs = [{'id': 'draft', 'path': self.draft.name}]
        corpus = self.root / 'corpus.jsonl'
        corpus.write_text('{}\n', encoding='utf-8')
        baseline = self.load(documents=docs, corpus=corpus.name).dataset
        raw = json.loads(self.manifest.read_text(encoding='utf-8'))
        raw['unused'] = 'private configuration'
        raw['documents'][0]['path'] = str(self.draft)
        self.manifest.write_text(json.dumps(raw, sort_keys=True, indent=4), encoding='utf-8-sig')
        self.assertEqual(Project(self.manifest).dataset, baseline)
        self.draft.write_bytes(PDF_CHANGED)
        changed = self.load(documents=docs, corpus=corpus.name).dataset
        self.assertNotEqual(changed, baseline)
        corpus.write_text('{"changed":true}\n', encoding='utf-8')
        self.assertNotEqual(self.load(documents=docs, corpus=corpus.name).dataset, changed)

    def test_unsafe_paths_and_disguised_files_rejected(self):
        fake = self.root / 'active.pdf'
        fake.write_bytes(b'MZ executable')
        for name in (r'\\server\share\data.pdf', '//server/share/data.pdf',
                     r'\\?\C:\Draft\a.pdf', 'https://example.com/data.pdf',
                     self.draft.name + ':stream.pdf', 'CON.pdf', 'CON .pdf',
                     'other.exe', 'missing.pdf', fake.name):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.load(documents=[{'id': 'draft', 'path': name}])
        with self.assertRaisesRegex(ValueError, 'corpus'):
            self.load(corpus=False)

    def test_legacy_file_links_are_scoped_as_pdfs(self):
        article = self.root / 'private source.pdf'
        article.write_bytes(PDF_CHANGED)
        bad = self.root / 'private active.html'
        bad.write_text('<script>private</script>', encoding='utf-8')
        items = [{
            'id': 'S1', 'en': 'Example.', 'link': self.draft.as_uri() + '#page=3',
            'sources': [
                {'label': 'Table 2', 'link': article.as_uri() + '#page=5'},
                {'label': 'Remote file', 'link': 'file://server/share/ref.pdf'},
                {'label': 'HTML file', 'link': bad.as_uri()},
            ],
        }]
        review = self.load(items=items, compare='private prior.json')
        self.assertEqual(set(review.files.values()), {self.draft, article})
        self.assertEqual(review.files[review.data['doc']], self.draft)
        item = review.data['items'][0]
        self.assertEqual(item['page'], 3)
        self.assertEqual(item['link'], '')
        source, remote, html = item['sources']
        self.assertEqual(source['pages'], [5])
        self.assertEqual(review.files[source['doc']], article)
        for unsafe in (remote, html):
            self.assertEqual(unsafe['link'], '')
            self.assertEqual(unsafe['doc'], '')
        self.assertNotIn('private', json.dumps(review.data))
        self.assertEqual(self.load(items=items, documents=[]).files, {})

    def test_public_https_links_only(self):
        allowed = 'https://doi.org/10.1234/example'
        unsafe = ['javascript:alert(1)', 'https://user@host.com/',
                  'https://@host.com/', 'https://host.com:abc/', 'https://127.0.0.1/a',
                  'https://[::1]/', 'https://0177.0.0.1/', 'https://server.local/',
                  'https://host.com\\@example.org/', 'https://host.com\n/path']
        project = self.load(items=[{'id': 'S1', 'en': 'One', 'link': allowed, 'sources': [
            {'link': url, 'origin': url} for url in unsafe
        ]}])
        item = project.data['items'][0]
        self.assertEqual(item['link'], allowed)
        self.assertTrue(all(source['link'] == source['origin'] == '' for source in item['sources']))

    def test_invalid_schema(self):
        cases = [
            {'items': []},
            {'items': [{'id': 'S1', 'zh': '   '}]},
            {'items': [{'id': 'S1', 'en': 'Different.', 'match': 'same', 'oldId': 'V1'}],
             'previousItems': [{'id': 'V1', 'en': 'Previous.'}]},
            {'items': [{'id': 'S1', 'en': 'One.', 'sources': [{'doc': 'src', 'pages': [8]}]}],
             'documents': [{'id': 'src', 'path': self.draft.name, 'pages': 7}]},
            {'name': ' '},
            {'items': {'id': 'S1'}},
            {'items': [{'id': 'S1'}, {'id': 'S1'}]},
            {'items': [{'id': 'S1', 'group': '01.2', 'tag': '01'}, {'id': 'S2', 'group': '01.2', 'tag': '02'}]},
            {'items': [{'id': 'S1', 'oldId': 'absent'}]},
            {'items': [{'id': '../S1'}]},
            {'items': [{'id': 'S1', 'priority': 1}]},
            {'items': [{'id': 'S1', 'page': True}]},
            {'items': [{'id': 'S1', 'sources': [{'pages': [0]}]}]},
            {'items': [{'id': 'S1', 'sources': [{'doc': 'unknown'}]}]},
            {'doc': 'unknown'},
            {'semantic': {'model': 'x'}},
        ]
        for fields in cases:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.load(**fields)
        self.manifest.write_text('{"name":"Sample","name":"Duplicate","items":[]}', encoding='utf-8')
        with self.assertRaises(ValueError):
            Project(self.manifest)


if __name__ == '__main__':
    unittest.main()
