"""Exercise note export and the local command line with a temporary review store."""

import csv
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from ew_notes import render
from ew_project import Project
from ew_records import Records


class NotesTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.manifest = self.root / 'paper.json'
        self.manifest.write_text(json.dumps({
            'name': '合成稿', 'version': 'v1',
            'previousItems': [dict(id='OLD', en='Old sentence', loc='Old location')],
            'items': [
                dict(id='A1', group='G1', en='Current sentence', zh='当前句', page=2,
                     loc='sec01.tex L5', oldId='OLD', match='candidate',
                     sources=[dict(label='Table 2', pages=[3])]),
                dict(id='A2', group='G1', en='Related sentence'),
                dict(id='B1', group='G2', en='Unrelated sentence'),
            ],
        }, ensure_ascii=False), encoding='utf-8')
        self.project = Project(self.manifest)
        self.state = self.root / 'alternate'
        self.store = Records(self.project, state=self.state)

    def store_field(self, value, *, role='一作', scope='s:A1', field='opinion', prior=0):
        entry = dict(role=role, scope=scope, field=field, value=value, prior=prior)
        return self.store.write({'dataset': self.project.dataset, 'records': [entry]})['records'][0]

    def export(self, format='notes', role='一作'):
        return render(self.project, self.store.query()['records'], role=role, format=format)

    def cli(self, *args, input=None, status=0, use_override=True):
        argv = [sys.executable, '-B', '-X', 'utf8', str(Path(__file__).with_name('ew_notes.py')),
                str(self.manifest)]
        if use_override:
            argv.extend(('--state-dir', str(self.state)))
        result = subprocess.run([*argv, *args], input=input, capture_output=True, encoding='utf-8')
        self.assertEqual(result.returncode, status, result.stderr)
        return result

    def test_notes_join_scopes_and_keep_roles_separate(self):
        self.store_field('一作评语')
        self.store_field('二作评语', role='二作')
        self.store_field('独立建议', role='协作建议', field='suggestion')
        self.store_field('支持', field='direction', scope='e:A1.1')
        self.store_field('弱', field='strength', scope='e:A1.1')
        self.store_field('部分对应', field='comparison')
        self.store_field('新文须补限定', field='compareNote')
        self.store_field('段落意见', scope='p:G1', field='logic')
        self.store_field(json.dumps(dict(lane='old', start=0, text='Old', note='旧版划注备注')),
                         field='mark_example00001')
        initial = self.store_field('已清掉的值', field='customSource')
        self.store_field('', field='customSource', prior=initial['rev'])
        output = self.export()
        for text in ('一作意见', 'A1', 'Current sentence', '当前句', 'sec01.tex L5', '稿件第 2 页',
                     'A1.1', 'Table 2', '第 3 页', '证据方向', '支持', '弱', '旧版位置 · OLD',
                     '旧版划注', '旧版划注备注', '一作评语', '部分对应', '新文须补限定', '段落意见'):
            self.assertIn(text, output)
        for text in ('二作评语', '独立建议', '已清掉的值', '补充来源', 'B1'):
            self.assertNotIn(text, output)
        self.assertIn('二作评语', self.export(role='二作'))
        self.assertIn('独立建议', self.export(role='协作建议'))
        self.assertNotIn('作者意见', self.export(role='协作建议'))

    def test_draft_contains_only_saved_rewrites(self):
        self.store_field('一作改英文\n\n第二段', field='en')
        self.store_field('一作改段落', scope='p:G1', field='zh')
        self.store_field('一作意见')
        self.store_field('二作改中文', role='二作', field='zh')
        self.store_field('建议用词', role='协作建议', field='suggestion')
        output = self.export('draft')
        self.assertIn('一作改英文\n\n第二段', output)
        self.assertEqual(output.count('一作改段落'), 1)
        for text in ('Current sentence', '当前句', '一作意见', '二作改中文', '建议用词'):
            self.assertNotIn(text, output)
        self.assertIn('暂无已保存的改写', self.export('draft', role='协作建议'))

    def test_tsv_round_trips_multiline_values_and_neutralizes_formulas(self):
        inputs = ['=HYPERLINK("https://example.org","外部")', '\ufeff \t＋5',
                  '\n示例', '安全\t文本\n"带引号"']
        for field, value in zip(('opinion', 'customSource', 'en', 'zh'), inputs):
            self.store_field(value, field=field)
        self.store_field('二作字段', role='二作')
        table = list(csv.DictReader(io.StringIO(self.export('tsv'), newline=''), delimiter='\t'))
        self.assertEqual([row['value'] for row in table], ["'" + value for value in inputs[:3]] + inputs[3:])
        self.assertTrue(all(row['role'] == '一作' for row in table))

    def test_cli_lists_changes_retrieves_related_history_and_exports(self):
        initial = self.store_field('旧意见')
        self.store_field('新意见', prior=initial['rev'])
        self.store_field('二作者意见', role='二作')
        self.store_field('支持', field='direction', scope='e:A1.1')
        self.store_field('段落意见', field='logic', scope='p:G1')
        self.store_field('无关意见', scope='s:B1')
        index = json.loads(self.cli('--since', str(initial['rev'])).stdout)
        self.assertEqual(len(index['records']), 5)
        self.assertNotIn('value', index['records'][0])
        self.assertEqual(index['records'][0]['chars'], 3)
        self.assertEqual(index['cursor'], index['records'][-1]['rev'])
        history = json.loads(self.cli('--item', 'A1', '--history').stdout)
        self.assertEqual(history['item']['scope'], 's:A1')
        self.assertEqual(history['item']['entries'][0]['en'], 'Current sentence')
        self.assertEqual([row['value'] for row in history['records']],
                         ['旧意见', '新意见', '二作者意见', '支持', '段落意见'])
        output = self.cli('--item', 's:A1', '--role', '一作', '--format', 'notes').stdout
        self.assertIn('新意见', output)
        self.assertIn('段落意见', output)
        for text in ('旧意见', '二作者意见', '无关意见'):
            self.assertNotIn(text, output)
        values = json.loads(self.cli('--text', '--role', '二作').stdout)['records']
        self.assertEqual([row['value'] for row in values], ['二作者意见'])
        self.assertEqual(self.cli(use_override=False, status=2).stdout, '')
        self.assertFalse(self.project.state.exists())

    def test_cli_only_writes_utf8_advice_with_explicit_scope_and_revision(self):
        author = self.store_field('作者保留')
        args = ('--suggest', '--item', 's:A1', '--prior', '0')
        written = json.loads(self.cli(*args, input='建议第一版\n').stdout)['records'][0]
        self.assertEqual(written['role'], '协作建议')
        self.assertEqual(written['field'], 'suggestion')
        self.assertEqual(written['value'], '建议第一版')
        self.assertIn('当前版本', self.cli(*args, input='过期建议', status=2).stderr)
        self.cli(*args, '--role', '一作', input='尝试更改作者', status=2)
        self.cli('--suggest', '--item', 's:A1', input='缺少版本', status=2)
        self.cli('--suggest', '--item', 'A1', '--prior', '0', input='缺少范围', status=2)
        self.cli('--suggest', '--item', 's:missing', '--prior', '0', input='非法编号', status=2)
        self.cli(*args, input='  \n', status=2)
        self.assertEqual(self.store.query(all_events=True)['records'], [author, written])
        newer = json.loads(self.cli(*args[:-1], str(written['rev']), input='建议第二版').stdout)['records'][0]
        self.assertEqual(self.store.query()['records'], [author, newer])


if __name__ == '__main__':
    unittest.main()
