"""Approved production scopes. Selecting a scope never submits or publishes."""
import os
import json
from pathlib import Path

REPO=Path(__file__).resolve().parents[1]
SERIES={
    'grundbildung':{'subject':'informatik','module':'grundbildung','title':'Informatische Grundbildung','scripts':'grundbildung','audioPrefix':'grundbildung','batches':[[1,2],[3,4],[5,6]],'workDate':'20261110'},
    'elektrizitaetslehre':{'subject':'physik','module':'elektrizitaetslehre','title':'Elektrizitätslehre','scripts':'elektrizitaetslehre','audioPrefix':'elektrizitaetslehre','batches':[[2,3,4],[5,6,7],[8,9,10],[11,12,13]]},
    'vibe-coding':{'subject':'informatik','module':'m3-vibe-coding','title':'Vibe Coding','scripts':'vibe-coding','audioPrefix':'vibe-coding','batches':[[1,2,3],[4,5]]},
    'energieversorgung':{'subject':'physik','module':'energieversorgung','title':'Energieformen und Versorgung','scripts':'energieversorgung','audioPrefix':'energie','batches':[[1,2,3],[4,5]]},
}
NAME=os.environ.get('PODCAST_SERIES','elektrizitaetslehre')
if NAME in SERIES:CONFIG=SERIES[NAME]
else:
    registry=json.loads((REPO/'docs/podcast-rollout-de.json').read_text())
    if registry.get('language')!='de' or registry.get('bestOf')!=8:raise RuntimeError('Invalid German rollout registry')
    CONFIG=next((row for row in registry['series'] if row['scope']==NAME),None)
    if CONFIG is None:raise RuntimeError('Unknown podcast series')
# New series use the spacious data volume. Existing private receipts keep their
# original location and exact episode; a default change never resubmits them.
default_work=(f'/mnt/md3/spirit/bude-podcast-production/{NAME}-{CONFIG["workDate"]}'
    if CONFIG.get('workDate') else f'/var/lib/bude-podcast-production/{NAME}-20261109')
WORK=Path(os.environ.get('PODCAST_PRODUCTION_DIR',default_work))
if not WORK.is_absolute() or WORK.resolve().is_relative_to(REPO.resolve()) or WORK.resolve().is_relative_to(Path('/var/lib/bude-learning-audio')):
    raise RuntimeError('Private production data must remain outside Git and public audio storage')
SOURCE=REPO/CONFIG['sourceDirectory'] if CONFIG.get('sourceDirectory') else REPO/'learning-paths'/CONFIG['subject']/CONFIG['module']
if not SOURCE.resolve().is_relative_to((REPO/'learning-paths').resolve()):raise RuntimeError('Unsafe lesson source directory')
SCRIPTS=REPO/'podcast-scripts'/CONFIG['scripts']
BEST_OF=int(os.environ.get('PODCAST_BEST_OF','8'))
if BEST_OF not in (1,2,4,8,16):raise RuntimeError('Unsupported best-of setting')
