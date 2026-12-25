"""Build an optional two-page evidence fixture using only the standard library."""

import argparse
import json
from pathlib import Path


def demo_pdf():
    # Fixed ASCII text and a built-in PDF font. No external fonts or input files.
    objects = [
        '<< /Type /Catalog /Pages 2 0 R >>',
        '<< /Type /Pages /Count 2 /Kids [4 0 R 6 0 R] /MediaBox [0 0 480 420] '
        '/Resources << /Font << /F 3 0 R >> >> >> >>',
        '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
    ]
    pages = [
        ('Test conditions', 'Both runs use the same 100 synthetic questions.',
         'Score = one point per correct answer.'),
        ('Table 2   /   Test scores', 'Baseline                         76 points',
         'Revised                          78 points'),
    ]
    for number, (heading, first, second) in enumerate(pages, 1):
        stream = (
            f'BT /F 11 Tf 0.05 0.4 0.4 rg 44 364 Td (SYNTHETIC REPORT     /     PAGE {number}) Tj '
            f'/F 26 Tf 0.08 0.15 0.24 rg 0 -70 Td ({heading}) Tj '
            f'/F 16 Tf 0 -65 Td ({first}) Tj 0 -36 Td ({second}) Tj ET\n'
        )
        objects.extend([
            f'<< /Type /Page /Parent 2 0 R /Contents {len(objects) + 2} 0 R >>',
            f'<< /Length {len(stream)} >>\nstream\n{stream}endstream',
        ])

    pdf = bytearray(b'%PDF-1.4\n')
    offsets = ['0000000000 65535 f \n']
    for index, obj in enumerate(objects, 1):
        offsets.append(f'{len(pdf):010d} 00000 n \n')
        pdf.extend(f'{index} 0 obj\n{obj}\nendobj\n'.encode('ascii'))
    xref = len(pdf)
    pdf.extend(f'xref\n0 {len(offsets)}\n'.encode('ascii'))
    pdf.extend(''.join(offsets).encode('ascii'))
    pdf.extend(f'trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode('ascii'))
    return bytes(pdf)


def generate(folder):
    manifest = json.loads(Path(__file__).with_name('paper.json').read_text(encoding='utf-8'))
    manifest['documents'] = [{
        'id': 'synthetic', 'title': 'Synthetic report', 'kind': 'citation',
        'path': 'scores.pdf', 'pages': 2,
    }]
    manifest['items'][0]['sources'][0].update(
        doc='synthetic', pages=[2, 1], anchor='Table 2',
        note='先比较表 2 的两项得分，再回第 1 页核对题目和计分规则。',
    )
    folder.mkdir(exist_ok=False)
    (folder / 'scores.pdf').write_bytes(demo_pdf())
    (folder / 'paper.json').write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path, help='New directory for paper.json and scores.pdf')
    args = parser.parse_args()
    try:
        generate(args.folder)
    except FileExistsError:
        parser.error('Choose a new directory. Existing directories are left untouched.')
