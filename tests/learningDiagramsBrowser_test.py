"""Offline SVG rendering/label bounds, both languages, desktop and phone.
No provider calls or pupil data. Run from repository root with Playwright.
"""
import json
import subprocess
from pathlib import Path
from playwright.sync_api import sync_playwright

result = subprocess.run(['deno','eval', '''import {LEARNING_DIAGRAM_IDS,learningDiagramSvg,learningDiagramUrl} from "./utils/learningDiagrams.ts";
console.log(JSON.stringify(LEARNING_DIAGRAM_IDS.flatMap(id=>["de","en"].map(lang=>({id,lang,svg:learningDiagramSvg(id,lang),url:learningDiagramUrl(id,lang)})))));'''],capture_output=True,text=True,check=True)
diagrams=json.loads(result.stdout)
output=Path('/tmp/bude-physics-diagrams');output.mkdir(exist_ok=True)
with sync_playwright() as p:
    browser=p.chromium.launch(headless=True)
    page=browser.new_page(viewport={'width':1000,'height':750})
    for item in diagrams:
        page.set_content(item['svg'])
        overflow=page.evaluate('''()=>{const svg=document.querySelector('svg'),b=svg.viewBox.baseVal;return [...svg.querySelectorAll('text')].filter(e=>{const r=e.getBBox();return r.x<2||r.x+r.width>b.width-2||r.y<0||r.y+r.height>b.height}).map(e=>e.textContent)}''')
        assert not overflow,(item['id'],item['lang'],overflow)
        if item['lang']=='de':page.locator('svg').screenshot(path=output/(item['id']+'.png'))
    phone=browser.new_page(viewport={'width':390,'height':844})
    phone.set_content('<meta name="viewport" content="width=device-width, initial-scale=1"><style>body{margin:16px;font:16px Arial}figure{margin:0 0 24px}img{width:100%;height:auto}figcaption{margin-top:8px}</style>'+''.join('<figure><img src="'+item['url']+'" alt="'+item['id']+'"><figcaption>'+item['id']+'</figcaption></figure>' for item in diagrams if item['lang']=='de'))
    phone.wait_for_function('Array.from(document.images).every(i=>i.complete&&i.naturalWidth>0)')
    assert phone.evaluate('document.documentElement.scrollWidth<=innerWidth')
    phone.screenshot(path=output/'phone.png',full_page=True)
    print('PASS',len(diagrams),'localized SVG diagrams: readable text within bounds, local images, mobile no horizontal overflow')
    browser.close()
