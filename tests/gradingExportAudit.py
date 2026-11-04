"""Check local browser exports against their checkpoint, without model calls.
Requires Poppler; --word-pdf additionally checks Word's rendered pagination.
Student data stays local. Output contains counts, not names or answers.
"""
import argparse
import json
import re
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument('folder', type=Path)
p.add_argument('--checkpoint', type=Path)
p.add_argument('--word-pdf', type=Path)
args = p.parse_args()
saved = json.loads((args.checkpoint or args.folder / 'zwischenstand-fertig.json').read_text())
work = saved['work']
assert saved['status']['stage'] == 'done'
source_ids = {s['index'] for s in work['sources']}
assigned = [n for g in work['papers'] for n in g['pages']]
assert set(assigned) == source_ids and len(assigned) == len(source_ids)
active = [g for g in work['papers'] if not g.get('ignored')]
assert len(work['cache']['checked']) >= len(active)
expected = []
for at, group in enumerate(work['papers'], 1):
    label = f'Arbeit {at:02d} · '
    expected.append(label + ('Nicht bewertet' if group.get('ignored') else 'Deine Rückmeldung'))
    expected.extend(label + f'Original {n}' for n in group['pages'])

header = re.compile(r'Arbeit\s+\d+\s+·\s+(?:Deine Rückmeldung|Nicht bewertet|Original\s+\d+)')

def check_order(text):
    found = [' '.join(m.split()) for m in header.findall(text)]
    compact = [value for i, value in enumerate(found) if i == 0 or value != found[i-1]]
    assert compact == expected, 'Feedback and original page order differs from checkpoint'
    assert not re.search(r'Arbeit\s+\d+\s+·\s+Abschrift', text), 'Unexpected transcript pages'
    originals = re.findall(r'Arbeit\s+\d+\s+·\s+Original\s+(\d+)', '\n'.join(compact))
    assert sorted(map(int, originals)) == sorted(source_ids), 'Missing or repeated original'

pdf = args.folder / 'Korrekturvorschlaege-mit-Originalen.pdf'
text = subprocess.check_output(['pdftotext', '-layout', str(pdf), '-'], text=True)
check_order(text)
pages = [page for page in text.split('\f') if page.strip()]
image_list = subprocess.check_output(['pdfimages', '-list', str(pdf)], text=True)
image_rows = [line.split() for line in image_list.splitlines()[2:] if line.strip()]
image_count = sum(s['kind'] != 'text' for s in work['sources'])
assert len(image_rows) == image_count, 'PDF image count does not match original scans'
for row in image_rows:
    assert re.search(r'Arbeit\s+\d+\s+·\s+Original\s+\d+', pages[int(row[0])-1])
    assert int(row[3]) > 100 and int(row[4]) > 100, 'Unexpectedly tiny scan'

ns = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
with zipfile.ZipFile(args.folder / 'Korrekturvorschlaege-mit-Originalen.docx') as document:
    xml = ET.fromstring(document.read('word/document.xml'))
    word_text = '\n'.join(''.join(t.text or '' for t in par.findall('.//w:t', ns)) for par in xml.findall('.//w:p', ns))
    check_order(word_text)
    media = [n for n in document.namelist() if n.startswith('word/media/')]
    assert len(media) == image_count, 'Word is missing embedded scans'
    assert all(len(document.read(n)) > 100 for n in media)
    styles = document.read('word/styles.xml').decode()
    assert 'w:line="336"' in styles and 'w:line="312"' in styles

if args.word_pdf:
    word_render = subprocess.check_output(['pdftotext', '-layout', str(args.word_pdf), '-'], text=True)
    check_order(word_render)
    assert all(page.strip() for page in word_render.split('\f')[:-1]), 'Word rendered an empty page'

# Text bounds catch overflow, including tables and feedback continuation pages.
box_ns = {'x': 'http://www.w3.org/1999/xhtml'}
box = ET.fromstring(subprocess.check_output(['pdftotext', '-bbox', str(pdf), '-']))
for page in box.findall('.//x:page', box_ns):
    for word in page.findall('.//x:word', box_ns):
        assert float(word.attrib['xMin']) >= 35
        assert float(word.attrib['xMax']) <= float(page.attrib['width']) - 30
        assert 15 <= float(word.attrib['yMin']) < float(word.attrib['yMax']) <= float(page.attrib['height']) - 10

print(f'PASS: {len(active)} assessed works, {len(source_ids)} unique originals, {image_count} scans in PDF and Word; complete feedback before originals, correct order, no transcript pages, no PDF overflow' + ('; Word rendering checked' if args.word_pdf else ''))
print('This validates export integrity, not the factual correctness of grades.')
