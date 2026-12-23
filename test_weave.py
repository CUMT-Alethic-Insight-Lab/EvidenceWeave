import json
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
import weave
import find_pages

class Check(unittest.TestCase):
    def test_build(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            item = dict(id='S001',en='Old wording',zh='旧表述')
            data = dict(name='Demo',items=[item])
            (root/'before.json').write_text(json.dumps(data))
            data['compare']='before.json'
            item['en']='New wording </script>'
            source=root/'paper.json'
            source.write_text(json.dumps(data))
            weave.build(source,root/'review.html')
            result=(root/'review.html').read_text(encoding='utf8')
            self.assertIn('- Old',result)
            self.assertNotIn('wording </script>',result)
            data['items'].append(item)
            source.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                weave.load(source)
    def test_search(self):
        rows=[dict(title='Test',body='ratio 0.123'),dict(title='Test',body='ratio 0.456')]
        self.assertEqual(find_pages.keywords(rows,'0.456'),[1])
        with self.assertRaises(ValueError):
            weave.validate_link('javascript:alert(1)')

if __name__=='__main__':
    unittest.main()
