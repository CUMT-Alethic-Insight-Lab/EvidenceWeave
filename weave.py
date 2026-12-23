"""Build a local, self-contained review sheet from a private paper manifest."""
import argparse
import difflib
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent

def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()

def validate_link(url):
    if not url:
        return ''
    parts = urlsplit(url)
    if parts.scheme == 'https' and parts.hostname and not parts.username:
        return url
    if parts.scheme == 'file' and not parts.netloc and not parts.path.startswith('//'):
        return url
    raise ValueError('Expected local file URI or HTTPS')

def load(path):
    project = json.loads(path.read_text(encoding='utf-8-sig'))
    if path.resolve().is_relative_to(HERE):
        raise ValueError('Keep private manifests outside the source directory')
    if not project['name'].strip() or not project['items']:
        raise ValueError('Empty review')
    seen = set()
    for x in project['items']:
        i = x['id']
        if not re.fullmatch('[A-Z][A-Z0-9._]{0,60}', i) or i in seen:
            raise ValueError('Invalid or duplicate ID: '+i)
        seen.add(i)
        if not x['en'].strip():
            raise ValueError('Empty text: '+i)
        validate_link(x.get('link'))
        for r in x.get('sources', []):
            validate_link(r.get('link'))
            validate_link(r.get('origin'))
    return project

def build(path, output):
    if output.resolve().is_relative_to(HERE) or output.suffix.lower() != '.html' or path.resolve() == output.resolve():
        raise ValueError('Choose a separate .html output')
    project = load(path)
    items = project['items']
    old = {}
    if project.get('compare'):
        old = {x['id']:x for x in load(path.parent / project['compare'])['items']}
    changes = {}
    for x in items:
        prior = old.get(x['id'])
        if prior and prior['en'] != x['en']:
            changes[x['id']] = list(difflib.ndiff(prior['en'].split(), x['en'].split()))
    # Link/label edits are included. Never silently move a judgment to another source.
    stamp = hashlib.sha256(json.dumps([project,old],sort_keys=True).encode()).hexdigest()
    info = dict(project=project, stamp=stamp, changes=changes)
    payload = json.dumps(info,ensure_ascii=False).replace('<',r'\u003c')
    template = (HERE / 'review.in').read_text(encoding='utf-8-sig')
    if template.count('/*DATA*/') != 1:
        raise ValueError('Review template broken')
    output.parent.mkdir(exist_ok=True,parents=True)
    output.write_text(template.replace('/*DATA*/',payload),encoding='utf-8')
    print(output.name, len(items), 'items,', len(changes), 'same-ID edits,', stamp[:12])

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('manifest',type=Path)
    p.add_argument('output',type=Path)
    args = p.parse_args()
    build(args.manifest,args.output)
