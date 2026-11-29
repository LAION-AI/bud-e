"""Offline production safeguards; no synthesis or paid provider calls."""
import importlib.util
import hashlib
import json
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
spec=importlib.util.spec_from_file_location('podcast_review',ROOT/'scripts/review-learning-podcasts.py')
review=importlib.util.module_from_spec(spec);spec.loader.exec_module(review)

def words(text):
    return [{'word':word,'start':i*.4,'end':i*.4+.25,'probability':.99} for i,word in enumerate(text.split())]

class ProductionTest(unittest.TestCase):
    def test_new_fifty_are_source_bound_complete_and_unchanged_since_order(self):
        order = json.loads((ROOT/'docs/podcast-new50-de-20261113.json').read_text())
        self.assertEqual(order['requested'], 50)
        self.assertEqual(len(order['paths']), 50)
        self.assertEqual(len({p['id'] for p in order['paths']}), 50)
        self.assertEqual(order['language'], 'de')
        self.assertEqual(order['bestOf'], 8)
        for entry in order['paths']:
            path = ROOT/entry['script']
            data = json.loads(path.read_text())
            lesson = json.loads((ROOT/entry['source']).read_text())
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), entry['scriptSha256'])
            self.assertEqual(data['pathFile'], Path(entry['source']).name)
            self.assertEqual(data['title'], lesson['title']['de'])
            self.assertEqual(len(data['coverage']['screens']), len(lesson['screens']))
            self.assertGreaterEqual(len(data['coverage']['cloze']), 8)
            for kind in ['compare', 'reflect']:
                task = next(e for e in lesson['exercises'] if e['kind'] == kind)
                self.assertEqual(data['coverage'][kind], task['text']['de'])
            self.assertEqual(len(data['turns']), 20)
            self.assertGreaterEqual(len(set(data['thinkingAfter'])), 2)
            self.assertTrue(all(0 < n < len(data['turns']) for n in data['thinkingAfter']))
            for text in data['turns']:
                self.assertTrue(8 <= len(text.split()) <= 45, (path, text))
                self.assertLessEqual(len(text), 600)
                self.assertNotIn('___', text)
                self.assertNotIn('```', text)

    def test_all_requested_scripts_match_paths_and_cover_tasks(self):
        for script_dir,subject,module,count in [
            ('elektrizitaetslehre','physik','elektrizitaetslehre',12),
            ('vibe-coding','informatik','m3-vibe-coding',5),
            ('energieversorgung','physik','energieversorgung',5),
            ('grundbildung','informatik','grundbildung',6),
            ('informatik--m1-blockbasierte-programmierung','informatik','m1-blockbasierte-programmierung',6),
            ('informatik--m2-rechnernetze','informatik','m2-rechnernetze',7),
        ]:
            scripts=sorted((ROOT/'podcast-scripts'/script_dir).glob('*.json'))
            self.assertEqual(len(scripts),count,script_dir)
            for path in scripts:
                data=json.loads(path.read_text());lesson=json.loads((ROOT/'learning-paths'/subject/module/data['pathFile']).read_text())
                self.assertEqual(data['title'],lesson['title']['de'])
                self.assertEqual(len(data['coverage']['screens']),len(lesson['screens']))
                self.assertGreaterEqual(len(data['coverage']['cloze']),8)
                self.assertTrue(data['coverage']['compare'] and data['coverage']['reflect'])
                self.assertGreaterEqual(len(data['turns']),20)
                self.assertGreaterEqual(len(data['thinkingAfter']),2)
                self.assertEqual(len(set(data['thinkingAfter'])),len(data['thinkingAfter']))
                self.assertTrue(all(0<n<len(data['turns']) for n in data['thinkingAfter']))
                for text in data['turns']:
                    self.assertTrue(8<=len(text.split())<=45,(path.name,text));self.assertLessEqual(len(text),600)
                    self.assertNotIn('___',text)
    def test_first_complete_rendition_not_trailing_repeat(self):
        text='Ein neutrales Atom besitzt gleich viele Protonen und Elektronen.'
        match=review.prefix_match(text,words(text+' Das sind Protonen und Elektronen.'))
        self.assertFalse(match['needsReview']);self.assertEqual(match['lastWordIndex'],8)
        self.assertTrue(match['tail'])
    def test_missing_negation_never_silently_passes(self):
        text='Die Lampe verbraucht nicht die elektrische Ladung.'
        match=review.prefix_match(text,words(text.replace('nicht ','')))
        self.assertTrue(match['needsReview']);self.assertTrue(match['protectedDifference'])
    def test_wrong_number_never_silently_passes(self):
        text='Ein Heliumkern hat zwei Protonen und zwei Neutronen.'
        match=review.prefix_match(text,words(text.replace('zwei Protonen','drei Protonen')))
        self.assertTrue(match['needsReview']);self.assertTrue(match['protectedDifference'])
    def test_inflected_polarity_never_silently_changes(self):
        text='Bei negativer Ladung liegt ein Überschuss an Elektronen vor.'
        match=review.prefix_match(text,words(text.replace('negativer','positiver')))
        self.assertTrue(match['needsReview']);self.assertTrue(match['protectedDifference'])
    def test_digits_preserve_actual_values(self):
        self.assertEqual(review.tokens('Taste F fünf'),review.tokens('Taste F5'))
        self.assertEqual(review.tokens('Python drei'),review.tokens('Python3'))
        self.assertEqual(review.tokens('vierundzwanzig Stunden'),review.tokens('24 Stunden'))
        self.assertEqual(review.tokens('null Komma null fünf Ampere'),review.tokens('0,05 Ampere'))
        self.assertEqual(review.tokens('eintausendachthundertsechsunddreissig'),review.tokens('1.836'))
        self.assertNotEqual(review.tokens('24 Stunden'),review.tokens('25 Stunden'))
    def test_no_guessed_cut_when_tail_boundary_uncertain(self):
        ws=words('Ein Atom hat einen winzigen Kern. Fremde Wörter danach.')
        match=review.prefix_match('Ein Atom hat einen winzigen Kern.',ws)
        self.assertIsNone(review.tail_cut(match,ws,4,[]))
    def test_numeric_asr_fragments_and_units_preserve_values(self):
        self.assertEqual(review.tokens('hunderttausend Kilometer'),review.recognition_tokens(words('100 .000 km'))[0])
        self.assertEqual(review.tokens('null Komma null sieben Millimeter'),review.recognition_tokens(words('0 ,07 mm'))[0])
        self.assertNotEqual(review.tokens('hunderttausend Kilometer'),review.recognition_tokens(words('200 .000 km'))[0])
    def test_safe_guard_after_final_word_and_before_tail(self):
        ws=words('Ein Atom hat einen winzigen Kern. Fremde Wörter danach.')
        ws[6]['start']=3.0
        match=review.prefix_match('Ein Atom hat einen winzigen Kern.',ws)
        cut=review.tail_cut(match,ws,5,[])
        self.assertGreater(cut,ws[5]['end']);self.assertLess(cut,ws[6]['start'])
    def test_silence_resolves_timestamp_including_gap(self):
        ws=words('Der Kern besitzt zwei Protonen und zwei Neutronen. Zusatz danach.')
        ws[7].update(start=10.74,end=11.86);ws[8].update(start=11.86,end=12.74)
        match=review.prefix_match('Der Kern besitzt zwei Protonen und zwei Neutronen.',ws)
        cut=review.tail_cut(match,ws,17,[(11.28,11.91)])
        self.assertTrue(11.28<cut<11.91)
    def test_null_default_does_not_hide_a_changed_script(self):
        self.assertEqual(review.without_nulls({'text':'Licht','delivery_chunks':None}),{'text':'Licht'})
        self.assertNotEqual(review.without_nulls({'text':'Licht','direction':'loud'}),{'text':'Licht'})

if __name__=='__main__':unittest.main()
