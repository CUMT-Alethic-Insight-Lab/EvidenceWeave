"""Behavior checks for Markdown ledgers against a small review manifest."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ew_ledger import render, write_book
from ew_project import Project
from examples.make_demo import generate


BASE = 'http://127.0.0.1:8771'


class DemoTests(unittest.TestCase):
    def test_two_page_demo_and_share(self):
        with TemporaryDirectory() as folder:
            root = Path(folder) / 'demo'
            generate(root)
            with self.assertRaises(FileExistsError):
                generate(root)
            project = Project(root / 'paper.json')
            book = root / 'ledger'
            write_book(project, book, base=BASE)
            quick = (book / 'quick.md').read_text(encoding='utf-8')
            link = f'{BASE}/pdf/synthetic#page='
            self.assertLess(quick.index(link + '2'), quick.index(link + '1'))
            self.assertIn((root / 'scores.pdf').resolve().as_uri() + '#page=2', render(project))
            for shared in ((book / 'public-links.md').read_text(encoding='utf-8'),
                           render(project, item='S1', share=True, base=BASE)):
                self.assertIn('得分提高了两分', shared)
                self.assertIn('表 2 · PDF 第 2、1 页', shared)
                for private in ('file:', '127.0.0.1', '/pdf/', 'scores.pdf', str(root)):
                    self.assertNotIn(private, shared)


class LedgerTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.draft = self.root / 'private manuscript (draft).pdf'
        self.reference = self.root / 'private reference.pdf'
        for path in (self.draft, self.reference):
            path.write_bytes(b'%PDF-1.7\nsample\n%%EOF\n')
        webpage = self.root / 'private webpage.html'
        webpage.write_text('<p>Example source</p>', encoding='utf-8')
        locator = {
            'doc': 'paper-conf', 'pages': [4, 6], 'label': 'Table 2',
            'note': '核对训练语料复用条件', 'anchor': 'same data',
        }
        manifest = {
            'name': 'Sample', 'version': 'v1', 'doc': 'draft',
            'documents': [
                {'id': 'draft', 'path': self.draft.name, 'kind': 'manuscript'},
                {'id': 'paper-conf', 'path': self.reference.name,
                 'title': 'Reference (conference edition)', 'origin': 'https://example.org/c.pdf'},
                {'id': 'paper-pre', 'path': self.reference.name,
                 'title': 'Reference (preprint)', 'origin': 'https://example.org/preprint'},
                {'id': 'online', 'path': webpage.name,
                 'title': 'Online appendix', 'origin': 'https://example.org/appendix#proof'},
            ],
            'items': [
                {'id': 'S01', 'group': 'p1', 'section': '背景',
                 'en': 'Before.', 'zh': '上文原句。', 'page': 1},
                {'id': 'S02', 'group': 'p1', 'section': '背景', 'page': 1,
                 'en': 'English finding.', 'zh': '中文结论。', 'loc': str(self.root / 'hidden.tex'),
                 'hint': 'private editorial comment',
                 'sources': [{**locator, 'via': 'cite', 'direction': 'private review verdict'}]},
                {'id': 'S03', 'group': 'p1', 'section': '背景',
                 'en': 'Consecutive finding.', 'zh': '同一实验发现。', 'page': 2,
                 'sources': [{**locator, 'via': 'paragraph'}]},
                {'id': 'S04', 'group': 'p2', 'section': '背景',
                 'en': 'Then the preprint.', 'zh': '预印本实证。', 'page': 2,
                 'sources': [{**locator, 'doc': 'paper-pre', 'pages': []}]},
                {'id': 'S05', 'tag': '02', 'group': 'p3', 'section': '追加实验',
                 'en': 'Unlinked conjecture.', 'zh': '问题留待下文。', 'page': 3},
                {'id': 'S06', 'tag': '02', 'group': 'p3', 'section': '追加实验',
                 'en': 'An online result.', 'zh': '在线结果。', 'page': 3,
                 'sources': [{
                     'doc': 'online', 'pages': [2], 'label': 'Proof', 'via': 'previous',
                     'link': 'https://localhost:8771/private',
                 }, {
                     'link': 'https://127.0.0.1/private', 'label': 'Other source',
                 }]},
            ],
        }
        manuscript = self.root / 'paper.json'
        manuscript.write_text(json.dumps(manifest, ensure_ascii=False), encoding='utf-8')
        self.project = Project(manuscript)

    def test_chapter_groups_continuous_claims_but_preserves_citation_scope(self):
        ledger = render(self.project, tag='01', base=BASE)
        self.assertIn('## 01 · 背景', ledger)
        self.assertIn('### S02–S03', ledger)
        self.assertIn('本句显引 S02，同段线索 S03', ledger)
        self.assertEqual(ledger.count('Reference (conference edition)'), 1)
        self.assertIn('Reference (preprint)', ledger)
        self.assertIn('Table 2 · PDF 第 4、6 页', ledger)
        self.assertIn('检索词「same data」', ledger)
        self.assertIn('核对训练语料复用条件', ledger)
        self.assertIn('English finding.', ledger)
        self.assertIn('中文结论。', ledger)
        self.assertIn(f'{BASE}/pdf/draft#page=2', ledger)
        self.assertIn(f'{BASE}/pdf/paper-conf#page=6', ledger)
        self.assertIn(f'{BASE}/#s=S02&tab=evidence', ledger)
        self.assertIn('https://example.org/c.pdf#page=4', ledger)
        self.assertIn('https://example.org/preprint)', ledger)
        self.assertNotIn('S05', ledger)
        self.assertNotIn('private editorial comment', ledger)
        self.assertNotIn('private review verdict', ledger)

    def test_copy_includes_adjacent_text_and_public_links_only(self):
        ledger = render(self.project, item='S02', share=True, base=BASE)
        self.assertLess(ledger.index('上文 · S01'), ledger.index('本句 · S02'))
        self.assertLess(ledger.index('本句 · S02'), ledger.index('下文 · S03'))
        for sentence in ('Before.', 'English finding.', 'Consecutive finding.',
                         '上文原句。', '中文结论。', '同一实验发现。'):
            self.assertIn(sentence, ledger)
        self.assertIn('https://example.org/c.pdf#page=4', ledger)
        self.assertNotIn('同段线索', ledger)
        self.assertNotIn('S04', ledger)
        self.assertNotIn(BASE, ledger)
        self.assertNotIn(str(self.root), ledger)
        self.assertNotIn('file:', ledger)

    def test_pdf_file_links_and_web_locations(self):
        ledger = render(self.project)
        self.assertIn(self.draft.as_uri() + '#page=2', ledger)
        self.assertIn(self.reference.as_uri() + '#page=6', ledger)
        self.assertIn('网页第 2 段', ledger)
        self.assertIn('https://example.org/appendix#proof', ledger)
        self.assertNotIn('localhost', ledger)
        self.assertNotIn('127.0.0.1', ledger)
        self.assertNotIn('appendix#page=', ledger)
        self.assertNotIn('private%20webpage.html', ledger)

    def test_paragraph_selection_and_unknown_selection(self):
        ledger = render(self.project, group='p1', share=True)
        for entry in ('S01', 'S02', 'S03'):
            self.assertIn(entry, ledger)
        self.assertNotIn('S04', ledger)
        for selection in ({'group': 'missing'}, {'tag': 'missing'}, {'item': 'missing'},
                          {'item': 'S02', 'group': 'p1'}):
            with self.subTest(selection=selection), self.assertRaises(ValueError):
                render(self.project, **selection)

    def test_book_is_standalone_and_does_not_overwrite_existing_content(self):
        output = self.root / 'book'
        index = write_book(self.project, output)
        self.assertEqual(index, output / 'index.md')
        index_text = index.read_text(encoding='utf-8')
        self.assertIn('all.md', index_text)
        self.assertIn('chapter-01-01.md', index_text)
        self.assertIn('chapter-02-02.md', index_text)
        quick = (output / 'quick.md').read_text(encoding='utf-8')
        self.assertIn('chapter-01-01.md#ew-s02', quick)
        self.assertIn('S02–S03', quick)
        self.assertIn('https://example.org/c.pdf#page=4', quick)
        self.assertNotIn('file:', (output / 'public-links.md').read_text(encoding='utf-8'))
        first = output / 'chapter-01-01.md'
        chapter = first.read_text(encoding='utf-8')
        self.assertIn('中文结论。', chapter)
        self.assertIn('id="ew-s02"', chapter)
        self.assertIn('https://example.org/c.pdf#page=4', chapter)
        self.assertNotIn('S05', chapter)
        self.assertIn('S05', (output / 'all.md').read_text(encoding='utf-8'))
        first.write_text('manual edits', encoding='utf-8')
        with self.assertRaises(FileExistsError):
            write_book(self.project, output)
        self.assertEqual(first.read_text(encoding='utf-8'), 'manual edits')


if __name__ == '__main__':
    unittest.main()

