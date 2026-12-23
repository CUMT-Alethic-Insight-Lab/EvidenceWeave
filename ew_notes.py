"""Export saved EvidenceWeave opinions and continue local review at the command line."""

from argparse import ArgumentParser
from collections import defaultdict
import csv
import io
import json
from pathlib import Path
import re
import sqlite3
import sys

from ew_project import Project, _local_path
from ew_records import Invalid, Records


_ADVISOR = '协作建议'
_ROLES = ('一作', '二作', _ADVISOR)
_FORMATS = ('notes', 'draft', 'tsv')
_NAMES = {
    'expression': '表述判断', 'opinion': '作者意见', 'decision': '处理决定',
    'zh': '中文改写', 'en': '英文改写', 'enRequest': '英文修改要求',
    'origin': '表述来源', 'target': '终稿位置', 'suggestion': '建议', 'flag': '跟进',
    'customSource': '补充来源', 'limitNote': '本句的证据边界', 'risk': '重要程度',
    'comparison': '对应关系', 'compareNote': '版本比较意见', 'logic': '段落论证与遗漏',
    'placement': '段落安排', 'direction': '证据方向', 'strength': '证据强度',
    'read': '查阅情况', 'reason': '核对依据', 'pin': '版本与位置',
    'counter': '其他解释与限制', 'quote': '摘录', 'translation': '辅助对译',
    'model': '翻译工具', 'translationNote': '译文疑点',
}
_LANES = {'en': '英文', 'zh': '中文', 'old': '旧版'}
_DB_NAME = 'evidenceweave.sqlite3'
_FORMULA_PREFIX = re.compile(r'^[\s\u200b-\u200f\u2060\ufeff]*[=+@\-＝＋＠－]')


def _md(text):
    return re.sub(r'([\\`*_\[\]<>~|#!&])', r'\\\1', text)


def _field(label, text):
    lines = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    return [f'**{label}**', '', *(f'> {_md(line)}' for line in lines), '']


def _record_fields(rows):
    lines = []
    for row in rows:
        field = row['field']
        if field.startswith('mark_'):
            mark = json.loads(row['value'])
            lane = _LANES[mark['lane']]
            lines.extend(_field(f'{lane}划注', mark['text']))
            if mark['note']:
                lines.extend(_field('划注备注', mark['note']))
        else:
            lines.extend(_field(_NAMES.get(field, field), row['value']))
    return lines


def _source_heading(source, docs):
    doc = docs.get(source['doc'], {})
    parts = [source['id'], doc.get('title') or source['doc'], source['label']]
    if pages := source['pages']:
        positions = '、'.join(map(str, pages))
        unit = '段' if doc.get('format') == 'text' else '页'
        parts.append(f'第 {positions} {unit}')
    return ' · '.join(_md(part) for part in parts if part)


def _notes(project, by_scope):
    data = project.data
    docs = {doc['id']: doc for doc in data['documents']}
    old_items = {item['id']: item for item in data['previousItems']}
    groups = defaultdict(list)
    lines = []
    for item in data['items']:
        item_id = item['id']
        groups[item['group']].append(item_id)
        sentence = by_scope.get(f's:{item_id}', ())
        sources = item['sources']
        if not sentence and not any(f"e:{source['id']}" in by_scope for source in sources):
            continue
        lines.extend((f'## {item_id}', ''))
        location = [item['loc']]
        if item['page']:
            location.append(f"稿件第 {item['page']} 页")
        if position := ' · '.join(filter(None, location)):
            lines.extend((_md(position), ''))
        for lane in ('en', 'zh'):
            if value := item[lane]:
                lines.extend(_field(_LANES[lane], value))
        if any(row['field'] in ('comparison', 'compareNote') for row in sentence):
            if old := old_items.get(item['oldId']):
                location = ' · '.join(filter(None, (old['id'], old['loc'])))
                lines.extend((_md(f'旧版位置 · {location}'), ''))
                for lane in ('en', 'zh'):
                    if value := old[lane]:
                        lines.extend(_field(f'旧版{_LANES[lane]}', value))
        lines.extend(_record_fields(sentence))
        for source in sources:
            lines.extend((f'### 出处 · {_source_heading(source, docs)}', ''))
            lines.extend(_record_fields(by_scope.get(f"e:{source['id']}", ())))
    for group, item_ids in groups.items():
        if rows := by_scope.get(f'p:{group}'):
            lines.extend((f'## 段落 {group}', '', '句号 · ' + '、'.join(item_ids), ''))
            lines.extend(_record_fields(rows))
    return lines


def _draft(project, by_scope):
    lines = []
    groups_written = set()
    for item in project.data['items']:
        for kind, identity in (('s', item['id']), ('p', item['group'])):
            scope = f'{kind}:{identity}'
            if scope in groups_written:
                continue
            groups_written.add(scope)
            values = {row['field']: row['value'] for row in by_scope.get(scope, ())}
            heading = identity if kind == 's' else f'段落 {identity}'
            if values.keys() & {'en', 'zh'}:
                lines.extend((f'## {heading}', ''))
                for lane in ('en', 'zh'):
                    if lane in values:
                        lines.extend((f'### {_LANES[lane]}改写', '', values[lane], ''))
    return lines


def _tsv_cell(value):
    if value.startswith(('\t', '\r', '\n')) or _FORMULA_PREFIX.match(value):
        return "'" + value
    return value


def _tsv(records):
    columns = ('rev', 'role', 'scope', 'field', 'value', 'stamp', 'origin', 'prior')
    output = io.StringIO(newline='')
    table = csv.writer(output, delimiter='\t')
    table.writerow(columns)
    for row in records:
        table.writerow(_tsv_cell(str(row[column])) for column in columns)
    return output.getvalue()


def render(project, records, *, role, format) -> str:
    """Render one role's latest synchronized field values."""
    if role not in _ROLES:
        raise Invalid('未知记录人')
    if format not in _FORMATS:
        raise Invalid('未知导出格式')
    records = [row for row in records if row['role'] == role and
               (row['field'] == 'suggestion') == (role == _ADVISOR)]
    if format == 'tsv':
        return _tsv(records)

    by_scope = defaultdict(list)
    for row in records:
        if row['value']:
            by_scope[row['scope']].append(row)

    title = ' '.join(filter(None, (project.data['name'], project.data['version'])))
    if format == 'draft':
        text = _draft(project, by_scope)
        label, empty = f'{role}改写', '暂无已保存的改写。'
    else:
        text = _notes(project, by_scope)
        label = role if role == _ADVISOR else f'{role}意见'
        empty = '暂无已填写的记录。'
    return '\n'.join([f'# {_md(title)} · {label}', '', *(text or [empty])]).rstrip('\n') + '\n'


class _ExistingRecords(Records):
    """Use the store's operations without running its schema initializer."""

    def __init__(self, project, db, *, read_only):
        self.dataset = project.dataset
        self.ids = project.scopes
        self.db = db
        self.read_only = read_only

    def conn(self):
        mode = 'ro' if self.read_only else 'rw'
        conn = sqlite3.connect(self.db.as_uri() + f'?mode={mode}', uri=True,
                               timeout=8, isolation_level=None)
        conn.row_factory = sqlite3.Row
        if not self.read_only:
            try:
                conn.execute('PRAGMA synchronous=FULL')
            except sqlite3.Error:
                conn.close()
                raise
        return conn


def _scope(project, key):
    if ':' in key:
        kind, identity = key.split(':', 1)
        if identity in project.scopes.get(kind, ()):
            return key
    else:
        for kind in ('s', 'e', 'p'):
            if key in project.scopes[kind]:
                return f'{kind}:{key}'
    raise Invalid('未识别编号。请使用句号或 s:句号、e:出处编号、p:段落编号')


def _item_selection(project, scope):
    kind, identity = scope.split(':', 1)
    related = {scope}
    entries = []
    for item in project.data['items']:
        sources = {f"e:{source['id']}" for source in item['sources']}
        if kind == 's' and item['id'] == identity or kind == 'p' and item['group'] == identity:
            related.update({f"s:{item['id']}", f"p:{item['group']}", *sources})
        elif scope not in sources:
            continue
        entries.append({key: item[key] for key in ('id', 'en', 'zh', 'loc', 'page', 'group')})
        entries[-1]['sources'] = [source for source in item['sources']
                                  if kind != 'e' or source['id'] == identity]
    return related, {'scope': scope, 'entries': entries}


def _suggest(store, scope, prior, value):
    if not value.strip():
        raise Invalid('未提供协作建议')
    result = store.write({
        'dataset': store.dataset,
        'records': [dict(role=_ADVISOR, scope=scope, field='suggestion', prior=prior, value=value)],
    })
    if conflicts := result['conflicts']:
        current = conflicts[0]['rev']
        raise Invalid(f'协作建议的当前版本为 {current}。请用 --item 读取同一位置再提交')
    return result


def _revision(value):
    rev = int(value)
    if not 0 <= rev < 2 ** 63:
        raise ValueError('版本号超出范围')
    return rev


def main(argv=None):
    parser = ArgumentParser(description='查看本机审阅记录或提交一条协作建议')
    parser.add_argument('manifest', type=Path, help='稿件配置 JSON')
    parser.add_argument('--since', type=_revision, default=0, metavar='REV', help='查看指定版本之后的变更')
    parser.add_argument('--item', help='查看句号及其关联意见，或用 e:出处编号、p:段落编号')
    parser.add_argument('--history', action='store_true', help='包含早期版本和清空操作')
    parser.add_argument('--text', action='store_true', help='在索引中显示原值')
    parser.add_argument('--state-dir', type=Path, help='指定保存目录，默认为稿件配置旁的 state 目录')
    parser.add_argument('--role', choices=_ROLES, help='按记录人查看或导出')
    parser.add_argument('--format', choices=_FORMATS, help='将所选记录人的现值输出到标准输出')
    parser.add_argument('--suggest', action='store_true', help='从 UTF-8 标准输入提交一条协作建议')
    parser.add_argument('--prior', type=_revision, metavar='REV', help='同一位置协作建议的基础版本，首次填写用 0')
    args = parser.parse_args(argv)
    if args.suggest:
        if not args.item or ':' not in args.item or args.prior is None:
            parser.error('--suggest 需要 --item s:编号、e:编号或 p:编号，并指定 --prior')
        if args.role not in (None, _ADVISOR) or args.format or args.history or args.text or args.since:
            parser.error('--suggest 提交协作建议，请用 --item 和 --prior 定位')
    elif args.prior is not None:
        parser.error('--prior 用于提交协作建议')
    elif args.format and (not args.role or args.history):
        parser.error('--format 需要 --role。查看历史版本请用 --history')

    try:
        project = Project(args.manifest)
        folder = _local_path(str(args.state_dir or project.state), Path.cwd(), 'State directory')
        db = folder / _DB_NAME
        if db.is_symlink() or not db.is_file():
            raise Invalid('请先在本机审阅台打开稿件，或用 --state-dir 指定已有的记录目录')
        scope = _scope(project, args.item) if args.item else None
        store = _ExistingRecords(project, db, read_only=not args.suggest)
        if args.suggest:
            value = sys.stdin.buffer.read().decode('utf-8-sig').rstrip('\r\n')
            result = _suggest(store, scope, args.prior, value)
        else:
            result = store.query(after=args.since, all_events=args.history)
            related = None
            if scope:
                related, result['item'] = _item_selection(project, scope)
            rows = [row for row in result['records']
                    if (related is None or row['scope'] in related) and
                    (args.role is None or row['role'] == args.role)]
            if args.format:
                sys.stdout.write(render(project, rows, role=args.role, format=args.format))
                return
            if not (args.text or scope):
                for row in rows:
                    row['chars'] = len(row.pop('value'))
            result['records'] = rows
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, OSError, sqlite3.Error) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
