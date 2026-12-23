import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

from ew_library import Library


def row(doc, position, body, title='Study'):
    return {'docid': doc, 'position': position, 'body': body, 'title': title,
            'link': 'file:///never-visible.pdf', 'path': '/never-visible.pdf'}


class LibraryTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.corpus = Path(directory.name) / 'pages.jsonl'
        self.write_rows([
            row('ref-a', 'p.1', ('Preamble. ' * 40) + 'Figure 7: validation accuracy is 12.6%.'),
            row('ref-a', 'p.2', 'Figure 70: validation accuracy is 112.6%. Latency is 12.6ms.'),
            row('ref-a', 'p.3', 'An accuracy of 12.6 without a percentage.'),
            row('ref-a', 'p.4', 'Calibration was 12.6 % and the error was −0.52.'),
            row('ref-b', 'html-1', 'A distinct methodology.\n<script>verbatim</script>'),
            row('ref-b', 'html-2', 'Figure 7 explains another result.'),
            row('ref-b', 'p.3', 'Wrong format secret'),
            row('ref-b', 'html-3', 'Out of bounds secret'),
            row('private', 'p.1', 'Unlisted secret'),
        ])
        self.project = SimpleNamespace(corpus=self.corpus, data={'documents': [
            {'id': 'ref-a', 'format': 'pdf', 'pages': 4},
            {'id': 'ref-b', 'format': 'text', 'pages': 2},
        ]})
        self.library = Library(self.project)
        self.addCleanup(self.library.close)

    def write_rows(self, rows):
        self.corpus.write_text(''.join(json.dumps(page) + '\n' for page in rows), encoding='utf-8-sig')

    def hits(self, q, doc=''):
        return self.library.search(q, doc)['hits']

    def test_cross_document_and_single_document_search(self):
        self.assertEqual({(hit['doc'], hit['page']) for hit in self.hits('Figure 7')},
                         {('ref-a', 1), ('ref-b', 2)})
        hit, = self.hits('Figure 7', 'ref-a')
        self.assertEqual(set(hit), {'doc', 'page', 'snippet'})
        self.assertEqual(hit['page'], 1)
        self.assertIn('Figure 7: validation', hit['snippet'])
        self.assertTrue(hit['snippet'].startswith('…'))
        self.assertEqual(self.hits('missingterm'), [])

    def test_decimal_and_percentage_matching(self):
        self.assertEqual({hit['page'] for hit in self.hits('12.6%')}, {1, 4})
        self.assertEqual([hit['page'] for hit in self.hits('12.6')], [3])
        self.assertEqual([hit['page'] for hit in self.hits('calibration 12.6%')], [4])
        self.assertEqual(self.hits('missingterm 12.6%'), [])
        self.assertEqual([hit['page'] for hit in self.hits('-0.52')], [4])
        self.assertEqual([hit['page'] for hit in self.hits('−.52')], [4])
        self.assertEqual(self.hits('12'), [])

    def test_multilingual_boundaries_and_joined_table_caption(self):
        raw = '本文スパンの始点，单词15%のWhole Word Masking 任务SST-2. Text shouldTable 2'
        self.write_rows([row('ref-a', 'p.1', raw), row('ref-a', 'p.2', '始字。点。SST-20 Table 20')])
        for query in ('始点', '15%', 'Whole Word Masking', 'SST-2', 'Table 2'):
            with self.subTest(query=query):
                hits = self.hits(query)
                self.assertEqual([x['page'] for x in hits], [1])
                self.assertIn(query, hits[0]['snippet'])
        self.assertEqual(self.library.text('ref-a', 1)['body'], raw)

    def test_text_preserves_page_body_and_limits_catalog(self):
        self.assertEqual(self.library.text('ref-b', '1'), {
            'doc': 'ref-b', 'page': 1, 'body': 'A distinct methodology.\n<script>verbatim</script>',
        })
        self.assertEqual(self.hits('secret'), [])
        for doc, page in [('ref-b', 3), ('ref-b', False), ('ref-b', '1.0'), ('private', 1)]:
            with self.assertRaises(ValueError):
                self.library.text(doc, page)
        with self.assertRaises(ValueError):
            self.library.search('secret', 'private')

    def test_optional_corpus_and_hybrid_fallback(self):
        result = self.library.search('methodology', mode='hybrid')
        self.assertEqual(result['mode'], 'keyword')
        self.assertIn('CLI', result['warning'])
        self.assertEqual(result['hits'][0]['doc'], 'ref-b')
        empty = Library(SimpleNamespace(corpus=None, data=self.project.data))
        self.addCleanup(empty.close)
        result = empty.search('methodology')
        self.assertEqual(result['hits'], [])
        self.assertTrue(result['warning'])
        self.assertEqual(empty.search('')['hits'], [])
        with self.assertRaises(ValueError):
            empty.text('ref-b', 1)

    def test_reuse_across_requests_and_threads(self):
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(self.library.search, ('Figure 7', '12.6%', 'methodology')))
        self.assertEqual([len(result['hits']) for result in results], [2, 2, 1])
        self.write_rows([])
        self.assertIn('methodology', self.library.text('ref-b', 1)['body'])
        self.assertEqual(len(self.hits('methodology')), 1)
        self.library.close()
        self.library.close()
        with self.assertRaises(ValueError):
            self.library.search('methodology')

    def test_reject_ambiguous_positions_without_path_disclosure(self):
        self.write_rows([row('ref-a', 'p.1', 'First'), row('ref-a', 'p.1', 'Second')])
        with self.assertRaisesRegex(ValueError, '^Duplicate corpus page on line 2'):
            self.library.text('ref-a', 1)


if __name__ == '__main__':
    unittest.main()
