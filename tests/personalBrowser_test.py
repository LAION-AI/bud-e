"""Two clean browser profiles; real crypto/storage, mocked provider only.
Usage: python personalBrowser_test.py http://127.0.0.1:8172
The server must use an isolated CLASSROOM_DATA_DIR, not production data.
Set BUDDY_TTS_ASR_DIR to an existing private directory to record the browser's
first eight synthetic speech markers into browser-playback.wav for local ASR.
"""
import base64, io, json, os, re, subprocess, sys, time, uuid, wave
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect

BACKEND=(sys.argv[1] if len(sys.argv)>1 else 'http://127.0.0.1:8172').rstrip('/')
ORIGIN='https://personal.test'
if len(sys.argv)>2:
    ORIGIN=sys.argv[2].rstrip('/')
SLUG='priv'+uuid.uuid4().hex[:12]
PASSWORD='BrowserPrivat!2026'
KEY='sk-or-v1-synthetic-browser-test-key'
PRIVATE='Nur fuer meine privaten Geraete 54321'
RAW_PICTURE='A widescreen 35mm cinematic film still of a blue paper boat on a wooden desk.'
FILE_SECRET='WELT_NOTIZ_RAW: Silber reagiert auf Nebel.'
NEW_SCENE='Victoria trat mit dem roten Mantel in den Leuchtturm.'
PDF_BYTES=b'%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n'
ASR_DIR=os.environ.get('BUDDY_TTS_ASR_DIR')
SPEECH_MARKERS=['Alpha', 'Bravo', 'Charlie', 'Delta', 'Echo', 'Foxtrot', 'Golf', 'Hotel']
def marker_pcm(word):
    return base64.b64encode(subprocess.check_output([
        'ffmpeg','-nostdin','-loglevel','error','-f','lavfi','-i',
        f'flite=text={word} is speaking now:voice=slt',
        '-ar','24000','-ac','1','-f','s16le','-',
    ])).decode()
GEMINI='google/gemini-3.8-flash-tts'
GEMINI_CHAT='google/gemini-3.8-flash'
LUNA='openai/gpt-6-luna'
PNG=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jVhcAAAAASUVORK5CYII=')
def wav(rate=16000):
    buffer=io.BytesIO()
    with wave.open(buffer,'wb') as audio:
        audio.setnchannels(1);audio.setsampwidth(2);audio.setframerate(rate);audio.writeframes(b'\x00\x00'*3200)
    return buffer.getvalue()

with sync_playwright() as playwright:
    browser=playwright.chromium.launch(headless=True,args=['--no-sandbox','--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream','--autoplay-policy=no-user-gesture-required'])
    server_bodies=[];provider_calls=[];provider_payloads=[];speech_payloads=[];errors=[]
    def prepare(context):
        context.grant_permissions(['microphone'],origin=ORIGIN)
        def proxy(route):
            request=route.request;parsed=urlsplit(request.url)
            if ORIGIN != 'https://personal.test' and parsed.path not in ['/api/personal','/'+SLUG]:
                route.continue_();return
            if request.method in ['POST','PUT']:
                body=request.post_data or ''
                assert KEY not in body and PASSWORD not in body and PRIVATE not in body and FILE_SECRET not in body and base64.b64encode(PDF_BYTES).decode() not in body, 'Private plaintext was sent to Buddy'
                server_bodies.append(body)
            headers={**request.headers,'host':urlsplit(ORIGIN).hostname}
            response=route.fetch(url=BACKEND+parsed.path+('?' + parsed.query if parsed.query else ''),headers=headers)
            route.fulfill(response=response)
        context.route(ORIGIN+'/**',proxy)
        def provider(route):
            request=route.request;parsed=urlsplit(request.url)
            headers={'access-control-allow-origin':ORIGIN,'access-control-allow-methods':'GET,POST,OPTIONS','access-control-allow-headers':'authorization,content-type,http-referer,x-title'}
            if request.method=='OPTIONS':route.fulfill(status=204,headers=headers);return
            if request.method=='GET':
                if parsed.path.endswith('/models') and not parsed.query and parsed.hostname=='openrouter.ai':
                    models=[]
                    for role,inputs,outputs in [('chat',['text','image'],['text']),('image',['text','image'],['image','text']),('asr',['audio'],['transcription']),('tts',['text'],['audio'])]:
                        models.append({'id':'test/'+role,'name':'Test '+role,'architecture':{'input_modalities':inputs,'output_modalities':outputs},'pricing':{'prompt':'0','completion':'0'},'context_length':32768,'top_provider':{'max_completion_tokens':8192}})
                    for id,name in [('qwen/search','Qwen Search'),('openai/search','Search Model'),('google/gemini-search','Gemini Search'),('anthropic/claude-search','Claude Search'),('other/embedded','The Gemini Alternative')]:
                        models.append({'id':id,'name':name,'architecture':{'input_modalities':['text'],'output_modalities':['text']},'pricing':{'prompt':'0.000001','completion':'0.000002'},'context_length':32768})
                    for id,name,efforts in [(GEMINI_CHAT,'Gemini 3.8 Flash',['high','medium','low']), (LUNA,'GPT-6 Luna',['max','xhigh','high','medium','low','none'])]:
                        models.append({'id':id,'name':name,'architecture':{'input_modalities':['text'],'output_modalities':['text']},'pricing':{'prompt':'0.000001','completion':'0.000002'},'context_length':32768,'reasoning':{'supported_efforts':efforts,'mandatory':'none' not in efforts}})
                    route.fulfill(json={'data':models},headers=headers)
                elif parsed.path.endswith('/models') and parsed.query=='output_modalities=speech':
                    route.fulfill(json={'data':[{'id':GEMINI,'name':'Google: Gemini 3.8 Flash TTS','architecture':{'output_modalities':['speech']}}]},headers=headers)
                elif parsed.path.endswith('/models'):route.fulfill(json={'data':[]},headers=headers)
                else:route.fulfill(status=404,json={'error':'test catalog'},headers=headers)
                return
            assert request.headers.get('authorization')=='Bearer '+KEY
            provider_calls.append(parsed.path)
            if parsed.path.endswith('/audio/transcriptions'):route.fulfill(json={'text':'Eine diktierte Nachricht'},headers=headers);return
            if parsed.path.endswith('/audio/speech'):
                speech=request.post_data_json;speech_payloads.append(speech)
                if speech['model']==GEMINI:
                    route.fulfill(body=wav(24000)[44:],content_type='audio/pcm',headers=headers)
                else:route.fulfill(body=wav(),content_type='audio/wav',headers=headers)
                return
            body=request.post_data_json
            provider_payloads.append(body)
            system=body.get('messages',[{}])[0].get('content','')
            def stream_answer(text):
                route.fulfill(body='data: '+json.dumps({'choices':[{'delta':{'content':text}}]})+'\n\ndata: [DONE]\n\n',content_type='text/event-stream',headers=headers)
            if body.get('modalities'):
                if 'SIM_BILD_FEHLER' in json.dumps(body):
                    route.fulfill(status=500,json={'error':{'message':'simuliert'}},headers=headers)
                    return
                route.fulfill(json={'choices':[{'message':{'images':[{'image_url':{'url':'data:image/png;base64,'+base64.b64encode(PNG).decode()}}]}}]},headers=headers)
            elif 'Du beschreibst genau einen Anhang' in system:
                content=body['messages'][-1]['content']
                if 'Victoria.jpg' in json.dumps(content):
                    stream_answer(json.dumps({'caption':'Victoria wartet im roten Mantel an der Tür.','people':['Victoria – roter Mantel, silberner Schlüssel, links.']}))
                elif 'weltregeln.txt' in json.dumps(content):
                    assert FILE_SECRET in json.dumps(content,ensure_ascii=False)
                    stream_answer(json.dumps({'caption':'Weltregeln über Silber und Nebel.','people':[]}))
                elif 'werkstatt.pdf' in json.dumps(content):
                    assert any(part.get('type')=='file' for part in content)
                    stream_answer(json.dumps({'caption':'Dieses PDF enthält den Plan der Werkstatt.','people':[]}))
                else:stream_answer(json.dumps({'caption':'Ein Bild am Meer.','people':[]}))
            elif 'Du bist Buddy und planst genau den nächsten Schritt' in system:
                inp=body['messages'][-1]['content']
                assert isinstance(inp,str) and 'base64,' not in inp
                rows=json.loads(inp.split('Anhangskatalog: ',1)[1].split('\nVerlauf: ',1)[0])
                text=json.loads(inp.rsplit('Letzter Nutzerauftrag: ',1)[1])
                action='image' if 'Bildmodus: ja' in inp else 'answer'
                if 'dann generiere' in text:action='answer_image'
                picks=[row['id'] for row in rows if row['name']=='weltregeln.txt' and 'weltregeln.txt' in text]
                stream_answer(json.dumps({'action':action,'read':picks+['file:outside']}))
            elif 'exakte Bild-ID' in system:
                inp=body['messages'][-1]['content']
                rows=json.loads(inp.rsplit('Bildkatalog: ',1)[1])
                if 'Leuchtturm' in inp:
                    assert NEW_SCENE in inp, 'Image planning must use the new scene, not the earlier prompt alone'
                    same_character=[row['id'] for row in rows if row['name']=='Victoria.jpg']
                    stream_answer(json.dumps({'prompt':NEW_SCENE+(' SIM_BILD_FEHLER' if 'SIM_BILD_FEHLER' in inp else ''),'references':same_character+['img:outside']}))
                else:
                    assert PRIVATE in inp, 'Image preparation missed the chat history'
                    stream_answer(json.dumps({'prompt':'Ein blauer Roboter am Strand, Aquarell.','references':[]}))
            elif 'Verdichte genau dieses chronologische Segment' in system:
                assert isinstance(body['messages'][-1]['content'],str)
                assert body['model']==GEMINI_CHAT and body['reasoning']=={'exclude':True}
                assert body['response_format']['json_schema']['name']=='buddy_timeline'
                start,end=map(int,__import__('re').search(r'gültige Quellnummern (\d+)–(\d+)',body['messages'][-1]['content']).groups())
                answer='<think>Gedankentest, darf nicht erscheinen.</think>'+json.dumps({'entries':[
                    {'source':min(start+1,end),'text':'Silber reagiert auf Nebel.'},
                    {'source':start,'text':'Victoria trägt Rot.'},
                    {'source':start,'text':'Victoria hat einen silbernen Schlüssel.'},
                ]})
                data={'choices':[{'delta':{'content':answer,'reasoning_content':'Separater Gedankentest, ebenfalls nicht anzeigen.'}}]}
                route.fulfill(body='data: '+json.dumps(data)+'\n\ndata: [DONE]\n\n',content_type='text/event-stream',headers=headers)
            elif 'Erfülle zuerst den Text- oder Erzählteil' in system:
                stream_answer(NEW_SCENE)
            elif body['messages'][-1]['content']==RAW_PICTURE:
                stream_answer('Dein Bild')
            elif body['messages'][-1]['content']=='TEST VORLESEN MIT KLAMMERN':
                stream_answer('Die Tür geht auf. {leise und langsam} Jetzt kommt die nächste Zeile.')
            elif body['messages'][-1]['content']=='TEST LANGE VORLESEANTWORT':
                stream_answer(' '.join(f'Abschnitt {n} bringt viele verständliche Wörter in einem vollständigen ruhigen Satz.' for n in range(1,33)))
            elif 'Du bereitest ausschließlich einen Bildauftrag' in body.get('messages',[{}])[0].get('content',''):
                assert PRIVATE in json.dumps(body['messages']), 'Image preparation missed the chat history'
                route.fulfill(body='data: '+json.dumps({'choices':[{'delta':{'content':'Ein blauer Roboter am Strand, Aquarell.'}}]})+'\n\ndata: [DONE]\n\n',content_type='text/event-stream',headers=headers)
            elif 'HÖRSPIELMODUS' in body.get('messages',[{}])[0].get('content',''):
                continuation='weiter' in body['messages'][-1]['content'].lower()
                lines=[
                    {'speaker':'Erzähler','text':'Das Fenster klapperte.'},
                    {'speaker':'Victoria','gender':'f','age':'jung','voice':'Leda','emotion':'erstaunt','text':'Hast du das gehört?'},
                    {'speaker':'Boris','gender':'m','age':'reif','voice':'Algenib','emotion':'flüsternd','text':'Das kam vom Dach.'},
                ] if not continuation else [
                    {'speaker':'Victoria','voice':'Zephyr','emotion':'besorgt','text':'Ich gehe nachsehen.'},
                    {'speaker':'Boris','voice':'Puck','emotion':'bestimmt','text':'Warte, ich komme mit.'},
                ]
                script='```buddy-voices\n'+'\n'.join(json.dumps(line) for line in lines)+'\n```'
                route.fulfill(body=''.join('data: '+json.dumps({'choices':[{'delta':{'content':part}}]})+'\n\n' for part in (script[:8],script[8:68],script[68:]))+'data: [DONE]\n\n',content_type='text/event-stream',headers=headers)
            else:
                route.fulfill(body='data: '+json.dumps({'choices':[{'delta':{'content':'Private Antwort: **verstanden**.\n\n```python\nprint(2)\n```'}}]})+'\n\ndata: [DONE]\n\n',content_type='text/event-stream',headers=headers)
        context.route('https://openrouter.ai/api/v1/**',provider)
        context.route('https://eu.openrouter.ai/api/v1/**',provider)
        context.on('page',lambda page:page.on('pageerror',lambda error:errors.append(str(error))))
    first=browser.new_context(viewport={'width':1400,'height':1000},accept_downloads=True)
    second=browser.new_context(viewport={'width':390,'height':844},accept_downloads=True)
    prepare(first);prepare(second)
    a=first.new_page();a.goto(ORIGIN+'/my',wait_until='domcontentloaded')
    PNG=base64.b64decode(a.evaluate("()=>{const c=document.createElement('canvas');c.width=32;c.height=32;const x=c.getContext('2d');x.fillStyle='#6366f1';x.fillRect(0,0,32,32);return c.toDataURL('image/png').split(',')[1];}"))
    a.get_by_role('tab',name='Persönlicher Raum').click()
    a.get_by_label('Name für deine Adresse').fill(SLUG)
    a.get_by_label('Passwort',exact=True).fill(PASSWORD)
    a.get_by_label('Passwort wiederholen').fill(PASSWORD)
    a.get_by_label('Dein API-Key',exact=True).fill(KEY)
    a.get_by_role('checkbox',name='Ich akzeptiere die',exact=False).check()
    a.get_by_role('button',name='Persönlichen Raum verschlüsselt anlegen').click()
    settings=a.get_by_role('dialog',name='Persönliche Einstellungen');settings.wait_for(timeout=30000)
    settings.get_by_role('button',name='Modelle direkt beim Anbieter laden').click()
    expect(settings.get_by_role('button',name='Modelle direkt beim Anbieter laden')).to_be_enabled()
    chat_select=settings.get_by_role('combobox',name='Chat & Bilder verstehen',exact=True)
    groups=chat_select.locator('optgroup').evaluate_all('(groups)=>groups.map(g=>g.label)')
    assert groups.index('Anthropic')<groups.index('Google')<groups.index('OpenAI')<groups.index('Qwen'),groups
    search=settings.get_by_label('Modelle suchen',exact=True)
    search.fill('gemini search')
    choices=settings.get_by_role('listbox',name='Chat & Bilder verstehen Suchergebnisse').get_by_role('option')
    expect(choices.first).to_contain_text('Gemini Search')
    search.fill('openai search')
    choices.first.click()
    expect(chat_select).to_have_value('openai/search')
    search.fill('unfindbaresmodell')
    expect(choices).to_have_count(0)
    expect(chat_select).to_have_value('openai/search')
    search.fill('')
    print('PASS alphabetic vendor groups, prefix-ranked search and direct search-result selection',flush=True)
    thinking=settings.get_by_role('combobox',name='Denkaufwand',exact=True)
    expect(thinking).to_be_disabled()
    chat_select.select_option(LUNA)
    expect(thinking).to_have_value('high')
    settings.get_by_role('button',name='Chatverbindung testen').click()
    expect(settings.get_by_role('status')).to_contain_text('Verbindung erfolgreich')
    assert provider_payloads[-1]['reasoning']=={'effort':'high','exclude':True}
    thinking.select_option('low')
    chat_select.select_option(GEMINI_CHAT)
    expect(thinking).to_have_value('high')
    expect(thinking.locator('option[value="none"]')).to_have_count(0)
    thinking.select_option('medium')
    chat_select.select_option(LUNA)
    expect(thinking).to_have_value('low')
    print('PASS default High reaches the provider; effort options and settings are per chat model',flush=True)
    for role,label in [('chat','Chat & Bilder verstehen'),('image','Bilder erzeugen'),('asr','Spracheingabe · ASR'),('tts','Vorlesen · TTS')]:
        settings.get_by_label(label+' Modell-ID',exact=True).fill('test/'+role)
    for toggle in settings.get_by_role('checkbox',name='Aktiv').all():toggle.check()
    key_field=settings.get_by_label('API-Key',exact=True)
    key_field.fill('sk-or-v1-previous-synthetic-key')
    first.grant_permissions(['clipboard-read','clipboard-write'],origin=ORIGIN)
    a.evaluate("(key)=>navigator.clipboard.writeText('  '+key+String.fromCharCode(10))",KEY)
    key_field.press('End')
    key_field.press('Control+v')
    expect(key_field).to_have_value(KEY)
    expect(settings.get_by_role('textbox',name='Vorlesen · TTS Modell-ID',exact=True)).to_have_value('test/tts')
    settings.get_by_role('button',name='API-Key ersetzen').click()
    expect(key_field).to_have_value('')
    # Some password managers change the DOM without firing an input event.
    key_field.evaluate("(input,key)=>{input.value=key;}",KEY)
    speech_before=len(speech_payloads)
    model_calls_before=len(provider_payloads)
    settings.get_by_role('button',name='Hörprobe abspielen').click()
    expect(settings.locator('[data-speech-playback="done"]')).to_be_visible()
    assert len(speech_payloads)==speech_before+1 and speech_payloads[-1]['model']=='test/tts'
    assert 'Hörprobe' in speech_payloads[-1]['input'] and len(provider_payloads)==model_calls_before
    expect(key_field).to_have_value(KEY)
    settings.get_by_role('button',name='Verschlüsselt speichern').click()
    expect(settings.get_by_text('Einstellungen verschlüsselt gespeichert.',exact=False)).to_be_visible()
    expect(settings).to_be_visible()
    expect(settings.get_by_role('textbox',name='Vorlesen · TTS Modell-ID',exact=True)).to_have_value('test/tts')
    settings.get_by_role('button',name='Einstellungen schließen').click()
    settings.wait_for(state='hidden')
    print('PASS create, browser-only password/key, draft-only audio check and encrypted settings that stay open',flush=True)
    a.get_by_label('Deine Nachricht').fill(PRIVATE)
    a.locator('[data-personal-send]').click()
    a.get_by_text('Private Antwort:',exact=False).first.wait_for()
    a.get_by_role('button',name='Kopieren',exact=True).wait_for()
    a.get_by_role('button',name='Bild erzeugen').click()
    a.get_by_label('Deine Nachricht').fill('Ein Bild zu dieser Geschichte')
    before_image=len(provider_payloads)
    a.locator('[data-personal-send]').click()
    picture=a.locator('img[alt="Bild aus deinem verschlüsselten Verlauf"]')
    try:picture.wait_for()
    except Exception:
        print('IMAGE ERRORS',a.get_by_role('alert').all_text_contents(),provider_calls,flush=True)
        print('IMAGE STATE',a.locator('body').inner_text()[-1800:],flush=True)
        raise
    assert picture.get_attribute('src').startswith('data:image/jpeg;base64,'),'Generated PNG was not normalized to JPEG'
    expect(a.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    img_calls=[payload for payload in provider_payloads[before_image:] if payload.get('modalities')]
    assert len(img_calls)==1, 'Exactly one image should be generated'
    assert 'Ein blauer Roboter am Strand' in json.dumps(img_calls[0])
    expect(a.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    assert a.evaluate('JSON.stringify(localStorage)+JSON.stringify(sessionStorage)') not in [PRIVATE,KEY,PASSWORD]
    stored=a.evaluate('JSON.stringify(localStorage)+JSON.stringify(sessionStorage)')
    assert PRIVATE not in stored and KEY not in stored and PASSWORD not in stored
    print('PASS streaming chat, code box, JPEG image and no plaintext local storage',flush=True)
    a.get_by_role('button',name='💬 Chat',exact=True).click()
    before_asr=provider_calls.count('/api/v1/audio/transcriptions')
    before_messages=a.locator('article').count()
    a.get_by_role('button',name='Sprache aufnehmen',exact=True).click()
    microphone=a.get_by_role('button',name='Aufnahme stoppen',exact=True)
    expect(microphone).to_have_class(__import__('re').compile('bg-red-600'))
    a.wait_for_timeout(300)
    a.get_by_role('button',name='Stopp · Text einfügen',exact=True).click()
    expect(a.get_by_label('Deine Nachricht')).to_have_value('Eine diktierte Nachricht')
    assert a.locator('article').count()==before_messages, 'Stop unexpectedly sent transcript'
    assert provider_calls.count('/api/v1/audio/transcriptions')==before_asr+1
    a.get_by_label('Deine Nachricht').fill('')
    a.get_by_role('button',name='Sprache aufnehmen',exact=True).click()
    a.get_by_role('button',name='Aufnahme verwerfen',exact=True).click()
    a.wait_for_timeout(300)
    assert provider_calls.count('/api/v1/audio/transcriptions')==before_asr+1, 'Discard triggered ASR'
    expect(a.get_by_label('Deine Nachricht')).to_have_value('')
    a.get_by_label('Deine Nachricht').fill('Dazu:')
    a.get_by_role('button',name='Sprache aufnehmen',exact=True).click()
    a.get_by_role('button',name='Aufnahme stoppen',exact=True).wait_for()
    a.wait_for_timeout(300)
    a.get_by_role('button',name='Absenden',exact=True).click()
    a.locator('article').get_by_text('Dazu: Eine diktierte Nachricht',exact=True).wait_for()
    expect(a.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    print('PASS microphone red recording, stop without sending, discard without ASR, send with existing draft',flush=True)
    b=second.new_page();b.goto(ORIGIN+'/'+SLUG,wait_until='domcontentloaded')
    b.get_by_label('Passwort',exact=True).fill('NichtDasPasswort!2026')
    b.get_by_role('button',name='Mit Passwort entsperren').click()
    b.get_by_role('alert').filter(has_text='falsch').wait_for()
    b.get_by_label('Passwort',exact=True).fill(PASSWORD)
    b.get_by_role('button',name='Mit Passwort entsperren').click()
    b.locator('article').get_by_text(PRIVATE,exact=True).wait_for(timeout=30000)
    expect(b.locator('img[alt="Bild aus deinem verschlüsselten Verlauf"]')).to_have_count(1)
    assert b.locator('img[alt="Bild aus deinem verschlüsselten Verlauf"]').get_attribute('src').startswith('data:image/jpeg;base64,')
    print('PASS second clean mobile device, wrong password, restored chat and JPEG',flush=True)
    b.get_by_role('button',name='Neue Unterhaltung').click()
    b.get_by_label('Deine Nachricht').fill('Zweite private Unterhaltung')
    b.locator('[data-personal-send]').click()
    b.get_by_text('Private Antwort:',exact=False).first.wait_for()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    b.get_by_role('button',name='Sperren',exact=False).click()
    b.get_by_label('Passwort',exact=True).wait_for()
    assert b.get_by_text('Zweite private Unterhaltung',exact=True).count()==0
    b.get_by_label('Passwort',exact=True).fill(PASSWORD)
    b.get_by_role('button',name='Mit Passwort entsperren').click()
    b.locator('article').get_by_text('Zweite private Unterhaltung',exact=True).wait_for(timeout=30000)
    expect(b.locator('[data-personal-chat-root]')).to_have_count(2)
    b.get_by_role('navigation',name='Deine Unterhaltungen').get_by_role('button',name=PRIVATE).click()
    b.locator('article').get_by_text(PRIVATE,exact=True).wait_for()
    expect(b.locator('img[alt="Bild aus deinem verschlüsselten Verlauf"]')).to_have_count(1)
    assert server_bodies and provider_calls and not errors,errors
    assert b.evaluate('document.documentElement.scrollWidth<=innerWidth'), 'Personal room overflows the mobile viewport'
    print('PASS multiple conversations, locking/reopening, switching history, direct provider calls and no page errors',flush=True)
    original_count=b.locator('article').count()
    original_id=b.locator('article').nth(0).get_attribute('data-message-id')
    b.locator('article').nth(1).get_by_role('button',name='Neu generieren').click()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    expect(b.locator('article')).to_have_count(2)
    expect(b.locator('[data-personal-chat-count]')).to_have_text('2 Unterhaltungen')
    expect(b.locator('[data-personal-chat-group] summary')).to_have_text('1 Abzweigung')
    last_prompt=json.dumps(provider_payloads[-1]['messages'])
    assert PRIVATE in last_prompt and 'Dazu:' not in last_prompt and 'Private Antwort' not in last_prompt,'Regeneration leaked future/old response or duplicated prompt'
    b.locator('article').first.get_by_role('button',name='Bearbeiten').click()
    expect(b.get_by_label('Nachricht bearbeiten')).to_have_value(PRIVATE)
    b.get_by_label('Nachricht bearbeiten').fill(PRIVATE+' bearbeitet')
    b.get_by_role('button',name='Speichern & neu generieren').click()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    expect(b.locator('article')).to_have_count(2)
    expect(b.locator('article').first).to_contain_text(PRIVATE+' bearbeitet')
    assert b.locator('article').first.get_attribute('data-message-id')!=original_id
    expect(b.locator('[data-personal-chat-root]')).to_have_count(2)
    expect(b.locator('[data-personal-chat-group] summary')).to_have_text('2 Abzweigungen')
    b.get_by_role('button',name='Zum Ausgangsverlauf').click()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    expect(b.locator('article')).to_have_count(2)
    expect(b.locator('article').first).not_to_contain_text('bearbeitet')
    b.get_by_role('button',name='Zum Ausgangsverlauf').click()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    expect(b.locator('article')).to_have_count(original_count)
    assert b.locator('article').first.get_attribute('data-message-id')==original_id
    b.locator('article').nth(3).get_by_role('button',name='Neu generieren').click()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    expect(b.locator('article')).to_have_count(4)
    assert next(payload for payload in reversed(provider_payloads) if payload.get('modalities'))['model']=='test/image','Image regeneration incorrectly used the chat composer mode'
    expect(b.locator('img[alt="Bild aus deinem verschlüsselten Verlauf"]')).to_have_count(1)
    b.get_by_role('button',name='Zum Ausgangsverlauf').click()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    before_branch_calls=len(provider_payloads)
    b.locator('article').nth(3).get_by_role('button',name='Ab hier abzweigen').click()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    expect(b.locator('article')).to_have_count(4)
    expect(b.locator('img[alt="Bild aus deinem verschlüsselten Verlauf"]')).to_have_count(1)
    assert len(provider_payloads)==before_branch_calls,'Branching itself should not call a provider'
    b.get_by_label('Deine Nachricht').fill('Eine Fortsetzung im Zweig')
    b.locator('[data-personal-send]').click()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    expect(b.locator('[data-personal-chat-root]')).to_have_count(2)
    expect(b.locator('[data-personal-chat-group] summary')).to_have_text('4 Abzweigungen')
    print('PASS regenerate/edit create nested branches, omit future context, preserve original; explicit branch keeps image without inference',flush=True)
    b.get_by_role('button',name='Zum Ausgangsverlauf').click()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    b.once('dialog',lambda dialog:dialog.accept())
    b.get_by_role('button',name='Löschen',exact=True).click()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    expect(b.locator('article')).to_have_count(6)
    expect(b.locator('img[alt="Bild aus deinem verschlüsselten Verlauf"]')).to_have_count(1)
    b.get_by_role('button',name='Sperren',exact=False).click()
    b.get_by_label('Passwort',exact=True).fill(PASSWORD)
    b.get_by_role('button',name='Mit Passwort entsperren').click()
    b.locator('article').get_by_text(PRIVATE,exact=True).wait_for(timeout=30000)
    expect(b.locator('img[alt="Bild aus deinem verschlüsselten Verlauf"]')).to_have_count(1)
    expect(b.locator('[data-personal-chat-root]')).to_have_count(4)
    assert not errors,errors
    assert b.evaluate('document.documentElement.scrollWidth<=innerWidth')
    print('PASS deleting original retains shared branch JPEG, encrypted branches restore after lock/reload, mobile layout intact',flush=True)
    b.get_by_role('button',name='Einstellungen',exact=False).click()
    settings=b.get_by_role('dialog',name='Persönliche Einstellungen')
    chat_model=settings.get_by_role('combobox',name='Chat & Bilder verstehen',exact=True)
    expect(chat_model.locator(f'option[value="{LUNA}"]')).to_have_count(1)
    chat_model.select_option(LUNA)
    expect(settings.get_by_role('combobox',name='Denkaufwand',exact=True)).to_have_value('low')
    chat_model.select_option(GEMINI_CHAT)
    expect(settings.get_by_role('combobox',name='Denkaufwand',exact=True)).to_have_value('medium')
    chat_model.select_option('test/chat')
    speech_picker=settings.get_by_role('combobox',name='Vorlesen · TTS',exact=True)
    expect(speech_picker.locator(f'option[value="{GEMINI}"]')).to_have_count(1)
    speech_picker.select_option(GEMINI)
    settings.get_by_role('checkbox',name='Geschichten als Hörspiel schreiben').check()
    settings.get_by_role('button',name='Verschlüsselt speichern').click()
    expect(settings.get_by_text('Einstellungen verschlüsselt gespeichert.',exact=False)).to_be_visible()
    settings.get_by_role('button',name='Einstellungen schließen').click()
    settings.wait_for(state='hidden')
    b.get_by_role('button',name='Neue Unterhaltung').click()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    b.get_by_label('Deine Nachricht').fill('Schreibe eine Hörspiel-Szene')
    b.locator('[data-personal-send]').click()
    expect(b.locator('[data-personal-speech-scene]')).to_have_count(1)
    expect(b.get_by_role('button',name='Hörspiel anhören')).to_be_enabled()
    assert 'buddy-voices' not in b.locator('.chat-history').inner_text()
    assert 'Leda' not in b.locator('.chat-history').inner_text()
    b.get_by_text('Hörspiel-Besetzung',exact=False).click()
    victoria=b.get_by_role('combobox',name='Stimme für Victoria')
    expect(victoria.locator('option[value=""]')).to_contain_text('Leda')
    victoria.select_option('Kore')
    expect(victoria).to_be_enabled()
    b.get_by_label('Deine Nachricht').fill('Erzähl weiter')
    b.locator('[data-personal-send]').click()
    expect(b.locator('[data-personal-speech-scene]')).to_have_count(2)
    expect(b.get_by_role('button',name='Hörspiel anhören').first).to_be_enabled()
    system=provider_payloads[-1]['messages'][0]['content']
    assert '"speaker":"Victoria","voice":"Kore"' in system
    before_speech=len(speech_payloads)
    b.get_by_role('button',name='Hörspiel anhören').first.click()
    expect(b.locator('[data-speech-playback="done"]')).to_be_visible()
    assert len(speech_payloads)==before_speech+2
    assert speech_payloads[-2]['input'][1]['voice']=='Kore'
    assert speech_payloads[-2]['input'][1]['text']=='Hast du das gehört?'
    assert 'genuine surprise' in speech_payloads[-2]['input'][1]['instructions']
    b.get_by_role('button',name='Sperren',exact=False).click()
    b.get_by_label('Passwort',exact=True).fill(PASSWORD)
    b.get_by_role('button',name='Mit Passwort entsperren').click()
    expect(b.locator('[data-personal-speech-scene]')).to_have_count(2,timeout=30000)
    b.get_by_text('Hörspiel-Besetzung',exact=False).click()
    expect(b.get_by_role('combobox',name='Stimme für Victoria')).to_have_value('Kore')
    print('PASS provider speech catalog, multi-turn scene, manually recast an earlier scene, playback and encrypted restore',flush=True)
    b.get_by_role('button',name='Neue Unterhaltung').click()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    b.locator('input[type=file][multiple]').set_input_files([
        {'name':'Victoria.jpg','mimeType':'image/png','buffer':PNG},
        {'name':'weltregeln.txt','mimeType':'text/plain','buffer':FILE_SECRET.encode()},
        {'name':'werkstatt.pdf','mimeType':'application/pdf','buffer':PDF_BYTES},
    ])
    expect(b.get_by_label('Datei entfernen',exact=True)).to_have_count(2)
    b.get_by_label('Deine Nachricht').fill('Archivanfang: Hier sind Victoria und ihre Unterlagen.')
    b.locator('[data-personal-send]').click()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled(timeout=30000)
    expect(b.get_by_text('Victoria wartet im roten Mantel an der Tür.',exact=True)).to_be_visible()
    expect(b.get_by_text('Weltregeln über Silber und Nebel.',exact=True)).to_be_visible()
    expect(b.get_by_text('Dieses PDF enthält den Plan der Werkstatt.',exact=True)).to_be_visible()
    with b.expect_download() as item:b.get_by_role('button',name='werkstatt.pdf').click()
    assert open(item.value.path(),'rb').read()==PDF_BYTES
    picture=b.locator('article').first.locator('img').get_attribute('src')
    b.get_by_label('Deine Nachricht').fill('Was steht in weltregeln.txt?')
    b.locator('[data-personal-send]').click()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    assert FILE_SECRET in json.dumps(provider_payloads[-1],ensure_ascii=False)
    assert 'file_data' not in json.dumps(provider_payloads[-1]), 'The unrelated PDF was sent to the model'
    b.get_by_label('Deine Nachricht').fill('Nur eine Testfrage ohne Anhänge')
    b.locator('[data-personal-send]').click()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    assert all(part not in json.dumps(provider_payloads[-1],ensure_ascii=False) for part in ['file_data',FILE_SECRET,picture]), 'Unrelated originals were sent to the model'
    b.get_by_label('Deine Nachricht').fill('Schreibe die Geschichte am Leuchtturm weiter, dann generiere dazu ein Bild.')
    count=len(provider_payloads)
    b.locator('[data-personal-send]').click()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled(timeout=30000)
    after=provider_payloads[count:]
    phases=['bild' if p.get('modalities') else 'szene' if 'Erfülle zuerst den Text- oder Erzählteil' in p['messages'][0]['content'] else 'planung' if 'exakte Bild-ID' in p['messages'][0]['content'] else 'other' for p in after]
    assert phases.index('szene') < phases.index('planung') < phases.index('bild'), phases
    image_call=next(p for p in after if p.get('modalities'))
    assert [x['image_url']['url'] for x in image_call['messages'][0]['content'] if x['type']=='image_url']==[picture]
    assert b.locator('article').last.locator('img').count()==1
    b.get_by_label('Deine Nachricht').fill('Schreibe am Leuchtturm weiter, dann generiere ein Bild dazu. SIM_BILD_FEHLER')
    b.locator('[data-personal-send]').click()
    expect(b.get_by_role('alert')).to_contain_text('Der Text wurde gespeichert')
    expect(b.locator('article').last).to_contain_text(NEW_SCENE)
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    original_pictures=b.locator('article img').evaluate_all('(images)=>images.map(img=>img.src)')
    assert len(original_pictures)==2
    count_chip=b.locator('header [data-personal-token-estimate]')
    full_tokens=int(re.search(r'≈ ([\d.]+) Tokens',count_chip.inner_text())[1].replace('.',''))
    assert full_tokens > 0
    before_compaction=len(provider_payloads)
    b.get_by_label('Deine Nachricht').fill('Komprimiere den Verlauf, behalte 2.000 Tokens und achte auf Nebel.')
    b.locator('[data-personal-send]').click()
    confirm=b.get_by_role('region',name='Kontextkomprimierung bestätigen')
    expect(confirm).to_be_visible()
    expect(confirm.get_by_role('combobox',name='Unverändert behalten')).to_have_value('2000')
    assert len(provider_payloads)==before_compaction,'Compaction ran without confirmation'
    confirm.get_by_role('combobox',name='Unverändert behalten').select_option('0')
    confirm.get_by_role('combobox',name='Modell für diesen Lauf').select_option(GEMINI_CHAT)
    confirm.get_by_role('checkbox',name='Als neue Abzweigung speichern',exact=False).uncheck()
    confirm.get_by_role('button',name='Zusammenfassen und anwenden').click()
    expect(b.get_by_text('Kompakter Kontext aktiv')).to_be_visible()
    expect(b.locator('[data-personal-timeline] li')).to_have_text([
        'Victoria trägt Rot.', 'Victoria hat einen silbernen Schlüssel.', 'Silber reagiert auf Nebel.',
    ])
    assert 'Gedankentest' not in b.locator('[data-personal-timeline]').inner_text()
    expect(b.locator('article').first).not_to_be_visible()
    gallery=b.get_by_role('region',name='Anhänge aus dem komprimierten Verlauf')
    expect(gallery.locator('img')).to_have_count(2)
    assert gallery.locator('img').evaluate_all('(images)=>images.map(img=>img.src)') == original_pictures
    expect(gallery.get_by_role('button',name='werkstatt.pdf')).to_be_visible()
    expect(gallery.get_by_role('checkbox',name='Als Bildreferenz verwenden')).to_have_count(2)
    gallery.get_by_role('checkbox',name='Als Bildreferenz verwenden').first.check()
    gallery.get_by_role('checkbox',name='Als Bildreferenz verwenden').first.uncheck()
    token_values=re.findall(r'≈ ([\d.]+)',count_chip.inner_text())
    assert len(token_values)==2
    context_tokens, archive_tokens=(int(value.replace('.','')) for value in token_values)
    assert context_tokens < archive_tokens == full_tokens
    b.get_by_role('button',name='Originalverlauf anzeigen',exact=False).click()
    expect(gallery).to_have_count(0)
    expect(b.locator('article').first.get_by_text('Archivanfang: Hier sind Victoria und ihre Unterlagen.')).to_be_visible()
    b.get_by_label('Deine Nachricht').fill('Eine Frage nach der Verdichtung')
    b.locator('[data-personal-send]').click()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    context=json.dumps(provider_payloads[-1],ensure_ascii=False)
    assert 'Archivanfang:' not in context and 'Victoria trägt Rot' in context
    assert 'Gedankentest' not in context and provider_payloads[-1]['model']=='test/chat'
    b.get_by_role('button',name='Sperren',exact=False).click()
    b.get_by_label('Passwort',exact=True).fill(PASSWORD)
    b.get_by_role('button',name='Mit Passwort entsperren').click()
    expect(b.get_by_text('Kompakter Kontext aktiv')).to_be_visible(timeout=30000)
    expect(gallery.locator('img')).to_have_count(2)
    assert 'Tokens im Kontext' in count_chip.inner_text()
    b.get_by_role('button',name='Originalverlauf anzeigen',exact=False).click()
    expect(b.get_by_text('Dieses PDF enthält den Plan der Werkstatt.',exact=True)).to_be_visible()
    b.get_by_role('button',name='Vollständigen Kontext wieder verwenden').click()
    expect(b.get_by_text('Kompakter Kontext aktiv')).to_have_count(0)
    b.get_by_label('Deine Nachricht').fill('Eine Frage mit vollständigem Kontext')
    b.locator('[data-personal-send]').click()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    assert 'Archivanfang:' in json.dumps(provider_payloads[-1],ensure_ascii=False)
    print('PASS encrypted captions and documents, selective retrieval, story-before-image, preserved story on error, confirmed and reversible context compaction',flush=True)
    family=b.locator('[data-personal-chat-group]').filter(has_text='Archivanfang:')
    family.get_by_role('button',name='Unterhaltung umbenennen').click()
    family.get_by_role('textbox',name='Neuer Name').fill('Victorias Logbuch')
    family.get_by_role('button',name='Namen speichern').click()
    family=b.locator('[data-personal-chat-group]').filter(has_text='Victorias Logbuch')
    expect(family.locator('[data-personal-chat-root]')).to_have_text('Victorias Logbuch')
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    b.locator('article').last.get_by_role('button',name='Ab hier abzweigen').click()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    family.get_by_role('button',name='Abzweigung 1 umbenennen').click()
    family.get_by_role('textbox',name='Neuer Name').fill('Alternative am Hafen')
    family.get_by_role('button',name='Namen speichern').click()
    expect(family.get_by_role('button',name='1. Alternative am Hafen',exact=False)).to_be_visible()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    b.get_by_label('Deine Nachricht').fill('Ein neuer Satz in der Alternative')
    b.locator('[data-personal-send]').click()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    expect(family.get_by_role('button',name='1. Alternative am Hafen',exact=False)).to_be_visible()
    b.get_by_role('button',name='Sperren',exact=False).click()
    b.get_by_label('Passwort',exact=True).fill(PASSWORD)
    b.get_by_role('button',name='Mit Passwort entsperren').click()
    expect(family.get_by_role('button',name='1. Alternative am Hafen',exact=False)).to_be_visible(timeout=30000)
    expect(family.locator('[data-personal-chat-root]')).to_have_text('Victorias Logbuch')
    print('PASS inline root and branch renaming survives a new turn and encrypted reload',flush=True)
    b.get_by_role('button',name='Neue Unterhaltung').click()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    expect(b.locator('header [data-personal-token-estimate]')).to_have_text('≈ 0 Tokens')
    start_prompt='Startprompt privat: blaue Magie hat genau drei Regeln.'
    late_prompt='Unveränderter aktueller Satz über die drei Regeln. '*120
    for text in (start_prompt, 'Ältere Szene im Schloss. '*8, late_prompt):
        b.get_by_label('Deine Nachricht').fill(text)
        b.locator('[data-personal-send]').click()
        expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    roots=b.locator('[data-personal-chat-root]').count()
    b.get_by_role('button',name='Kontext komprimieren',exact=True).click()
    confirm=b.get_by_role('region',name='Kontextkomprimierung bestätigen')
    confirm.get_by_role('combobox',name='Unverändert behalten').select_option('1000')
    confirm.get_by_role('combobox',name='Modell für diesen Lauf').select_option(GEMINI_CHAT)
    expect(confirm.get_by_role('checkbox',name='Als neue Abzweigung speichern',exact=False)).to_be_checked()
    confirm.get_by_role('checkbox',name='Erste Nachricht als Startprompt unverändert behalten').check()
    before=len(provider_payloads)
    confirm.get_by_role('button',name='Zusammenfassen und anwenden').click()
    expect(b.locator('[data-personal-timeline]')).to_be_visible()
    compression_payload=json.dumps(provider_payloads[before],ensure_ascii=False)
    assert start_prompt not in compression_payload and 'Unveränderter aktueller Satz' not in compression_payload
    expect(b.locator('[data-personal-chat-root]')).to_have_count(roots)
    expect(b.get_by_role('navigation',name='Pfad zu dieser Abzweigung').get_by_text('Kompakt · letzte 1.000 Tokens', exact=True)).to_be_visible()
    expect(b.locator('article').first.get_by_text(start_prompt,exact=True)).to_be_visible()
    expect(b.locator('article').nth(-2).get_by_text('Unveränderter aktueller Satz',exact=False)).to_be_visible()
    start_before_timeline=b.locator('.chat-history').evaluate("(root)=>root.querySelector('article').compareDocumentPosition(root.querySelector('[data-personal-timeline]')) & Node.DOCUMENT_POSITION_FOLLOWING")
    assert start_before_timeline
    expect(b.get_by_role('button',name='Zum Ausgangsverlauf')).to_be_enabled()
    b.get_by_role('button',name='Zum Ausgangsverlauf').click()
    expect(b.locator('[data-personal-timeline]')).to_have_count(0)
    expect(b.get_by_text('Ältere Szene im Schloss.',exact=False)).to_be_visible()
    print('PASS compaction branch preserves the opening and latest whole messages and leaves its original unchanged',flush=True)
    assert b.locator('nav [data-personal-token-estimate]').count() >= b.locator('[data-personal-chat-root]').count()
    print('PASS uploaded and generated images survive in the compact gallery, downloadable PDFs, local full/context estimates, and encrypted reload',flush=True)
    count=len(provider_payloads)
    all_ids=b.locator('article').evaluate_all("(rows)=>rows.map(row=>row.dataset.messageId)")
    before_count=b.locator('[data-personal-chat-root]').count()
    before_variants=b.locator('[data-branch-depth]').count()
    first=b.locator('article').nth(0)
    first.get_by_role('button',name='Bearbeiten').click()
    expect(first.get_by_role('button',name='Speichern & neu generieren')).to_be_visible()
    first.get_by_label('Nachricht bearbeiten').fill('Änderung an meinem Prompt ohne neue Anfrage.')
    first.get_by_role('button',name='Speichern',exact=True).click()
    expect(first.get_by_text('Änderung an meinem Prompt ohne neue Anfrage.')).to_be_visible()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    second_message=b.locator('article').nth(1)
    second_message.get_by_role('button',name='Bearbeiten').click()
    expect(second_message.get_by_role('button',name='Speichern & neu generieren')).to_have_count(0)
    second_message.get_by_label('Nachricht bearbeiten').fill('Manuell angepasste Buddy-Antwort.')
    second_message.get_by_role('button',name='Speichern',exact=True).click()
    expect(second_message.get_by_text('Manuell angepasste Buddy-Antwort.')).to_be_visible()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    assert len(provider_payloads)==count
    expect(b.locator('[data-personal-chat-root]')).to_have_count(before_count)
    expect(b.locator('[data-branch-depth]')).to_have_count(before_variants)
    assert b.locator('article').evaluate_all("(rows)=>rows.map(row=>row.dataset.messageId)")==all_ids
    b.get_by_label('Deine Nachricht').fill('Prüfe den manuell geänderten Kontext.')
    b.locator('[data-personal-send]').click()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    stored_history=json.dumps(provider_payloads[-1],ensure_ascii=False)
    assert 'Änderung an meinem Prompt ohne neue Anfrage.' in stored_history
    assert 'Manuell angepasste Buddy-Antwort.' in stored_history
    count=len(provider_payloads)
    second_message.get_by_role('button',name='Ab hier abzweigen').click()
    expect(b.locator('article')).to_have_count(2)
    expect(b.get_by_role('navigation',name='Pfad zu dieser Abzweigung')).to_contain_text('Original')
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    b.locator('article').first.get_by_role('button',name='Ab hier abzweigen').click()
    expect(b.locator('article')).to_have_count(1)
    expect(b.get_by_role('navigation',name='Pfad zu dieser Abzweigung').locator('li')).to_have_count(3)
    expect(b.locator('[data-personal-branch-outline] [data-branch-depth="2"] button[aria-current="true"]')).to_be_visible()
    assert len(provider_payloads)==count
    print('PASS text-only saves for both roles keep IDs, send no request, and manual branches from both roles expose their full path',flush=True)
    exported_thought="[033] MODEL EXPORTED THOUGHT | 2026-11-22T22:43:02.631Z\nAnalyzing the Prompt's Core\nNot part of the story."
    imported_title='Import mit altem Gedankenblock'
    b.locator('input[accept=".json,application/json"]').set_input_files({
        'name':'compacted-export.json','mimeType':'application/json','buffer':json.dumps({
            'format':'bud-e-personal-chat','version':1,'title':imported_title,'images':{},'files':{},
            'chat':{'id':'old','messages':[
                {'id':'m1','role':'user','images':[],'text':'Der ursprüngliche Startprompt bleibt.'},
                {'id':'m2','role':'assistant','images':[],'text':'Das Hafenlicht geht an.'},
                {'id':'m3','role':'assistant','images':[],'text':exported_thought},
                {'id':'m4','role':'assistant','images':[],'text':exported_thought},
                {'id':'m5','role':'assistant','images':[],'text':'Die letzte echte Antwort bleibt.'},
            ],'compaction':{'from':'m2','through':'m3','keep':1000,'summary':'','entries':[
                {'source':2,'text':'Das Hafenlicht geht an.'},
                {'source':2,'text':exported_thought},
                {'source':3,'text':'Dieser importierte Modellgedanke soll nicht erscheinen.'},
            ]}}
        },ensure_ascii=False).encode('utf-8')
    })
    timeline=b.locator('[data-personal-timeline]')
    expect(timeline.get_by_role('listitem')).to_have_count(1)
    expect(timeline).to_contain_text('Das Hafenlicht geht an.')
    expect(b.locator('.chat-history')).not_to_contain_text('MODEL EXPORTED THOUGHT')
    expect(b.get_by_text('Der ursprüngliche Startprompt bleibt.',exact=True)).to_be_visible()
    expect(b.get_by_text('Die letzte echte Antwort bleibt.',exact=True)).to_be_visible()
    b.get_by_label('Deine Nachricht').fill('Verwende die gespeicherten Stichpunkte.')
    b.locator('[data-personal-send]').click()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    request=json.dumps(provider_payloads[-1],ensure_ascii=False)
    assert 'Das Hafenlicht geht an.' in request and 'Die letzte echte Antwort bleibt.' in request
    assert 'MODEL EXPORTED THOUGHT' not in request and 'Analyzing the Prompt' not in request
    print('PASS an existing compact chat hides exported thoughts in bullets and retained messages without losing the start or final story response',flush=True)
    history=b.locator('.chat-history')
    history.evaluate("(node)=>{node.style.maxHeight='120px';node.style.minHeight='0';node.scrollTop=0;}")
    b.get_by_role('button',name='Zur neuesten Nachricht').click()
    b.wait_for_function("()=>{const n=document.querySelector('.chat-history');return n.scrollTop>0 && n.scrollHeight-n.scrollTop-n.clientHeight<3}")
    print('PASS one click scrolls only the private history to its newest message',flush=True)
    toggle=b.get_by_role('button',name='Klammertext überspringen')
    expect(toggle).to_have_attribute('aria-pressed','false')
    toggle.click()
    b.get_by_label('Deine Nachricht').fill('TEST VORLESEN MIT KLAMMERN')
    b.locator('[data-personal-send]').click()
    answer=b.locator('article').last
    expect(answer).to_contain_text('{leise und langsam}')
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    assert 'Vorleseformat:' in provider_payloads[-1]['messages'][0]['content']
    answer.get_by_role('button',name='Vorlesen',exact=False).click()
    expect(b.locator('[data-speech-playback="done"]')).to_be_visible()
    assert speech_payloads[-1]['input']=='Die Tür geht auf. Jetzt kommt die nächste Zeile.'
    toggle.click()
    expect(b.get_by_role('button',name='Audio schließen')).to_be_hidden()
    answer.get_by_role('button',name='Vorlesen',exact=False).click()
    expect(b.locator('[data-speech-playback="done"]')).to_be_visible()
    assert '{leise und langsam}' in speech_payloads[-1]['input']
    toggle.click()
    print('PASS brace notes remain visible and only the speech changes; the chat prompt enables optional asides',flush=True)
    b.get_by_role('button',name='Sperren und abmelden').click()
    check=b.get_by_label('Auf diesem Gerät angemeldet bleiben',exact=False)
    expect(check).not_to_be_checked()
    check.check()
    b.get_by_label('Passwort',exact=True).fill(PASSWORD)
    b.get_by_role('button',name='Mit Passwort entsperren').click()
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    browser_cookie=next(cookie for cookie in second.cookies(ORIGIN) if cookie['name']=='__Host-bude-personal')
    assert browser_cookie['httpOnly'] and browser_cookie['secure'] and 89<=(browser_cookie['expires']-time.time())/86400<=90
    b.reload(wait_until='domcontentloaded')
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    expect(toggle).to_have_attribute('aria-pressed','true')
    b.goto(ORIGIN+'/my',wait_until='domcontentloaded')
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    assert b.url==ORIGIN+'/'+SLUG
    b.get_by_label('Deine Nachricht').fill('TEST LANGE VORLESEANTWORT')
    b.locator('[data-personal-send]').click()
    expect(b.locator('article').last).to_contain_text('Abschnitt 32')
    expect(b.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    b.evaluate("""(fixtures) => {
      const real=window.fetch, realStart=AudioBufferSourceNode.prototype.start;
      const probe=window.speechProbe={active:0, peak:0, completed:[], started:[], attempts:{}, atFirst:[]};
      const recorded=[];
      window.recordSpeech = async () => {
        const end=recorded.at(-1).end;
        const render=new OfflineAudioContext(1,Math.ceil(end*24000),24000);
        for (const {buffer,start} of recorded) {
          const node=render.createBufferSource();
          node.buffer=buffer;
          node.connect(render.destination);
          realStart.call(node,start);
        }
        const samples=(await render.startRendering()).getChannelData(0);
        const bytes=new Uint8Array(samples.length*2);
        const view=new DataView(bytes.buffer);
        for (let i=0;i<samples.length;i++) {
          view.setInt16(2*i,Math.max(-32768,Math.min(32767,Math.round(samples[i]*32768))),true);
        }
        let binary='';
        for (let i=0;i<bytes.length;i+=16384) {
          binary+=String.fromCharCode(...bytes.subarray(i,i+16384));
        }
        return btoa(binary);
      };
      AudioBufferSourceNode.prototype.start=function(...args) {
        const id=Math.round(this.buffer.getChannelData(0)[0]*100);
        if (!probe.started.length) probe.atFirst=probe.completed.slice();
        probe.started.push(id);
        if (fixtures.length && id <= fixtures.length) {
          const start=args[0];
          const base=recorded[0]?.base ?? start;
          recorded.push({buffer:this.buffer,base,start:start-base,end:start-base+this.buffer.duration});
        }
        return realStart.apply(this,args);
      };
      window.fetch = async (url, init) => {
        if (!String(url).includes('/audio/speech')) return real(url,init);
        const input=JSON.parse(init.body).input;
        const id=Number(input.match(/^Abschnitt (\d+)/)[1]);
        probe.attempts[id]=(probe.attempts[id]||0)+1;
        const first=probe.attempts[id]===1;
        if (id===2 && first) return new Response('{}',{status:429, headers:{'retry-after':'0.1'}});
        probe.active++; probe.peak=Math.max(probe.active,probe.peak);
        const samples=fixtures[id-1] ? new Int16Array(Uint8Array.from(atob(fixtures[id-1]),c=>c.charCodeAt(0)).buffer)
          : new Int16Array(id===1? 4000 : 450);
        samples[0]=Math.round(id*327.68);
        const bytes=new Uint8Array(samples.buffer);
        return new Response(new ReadableStream({
          start(controller) {
            setTimeout(()=>{
              // Deliberately split in the middle of an int16 sample.
              if (!(id===7 && first)) controller.enqueue(bytes.subarray(0, bytes.length-1));
              setTimeout(()=>{
                probe.active--;
                if (id===3 && first) {
                  controller.error(new Error('simulated network disconnect'));
                  return;
                }
                if (!(first && [5,7].includes(id))) {
                  controller.enqueue(bytes.subarray(bytes.length-1));
                  probe.completed.push(id);
                }
                controller.close();
              },id===1?280:10);
            },id===1?25 : (id%3)*30+10);
          }
        }),{headers:{'content-type':'audio/pcm;rate=24000;channels=1'}});
      };
    }""",[marker_pcm(word) for word in SPEECH_MARKERS] if ASR_DIR else [])
    b.locator('article').last.get_by_role('button',name='Vorlesen',exact=False).click()
    expect(b.locator('[data-speech-playback="done"]')).to_be_visible(timeout=45000)
    probe=b.evaluate('window.speechProbe')
    assert probe['peak']==3 and 1 in probe['atFirst'] and len(probe['atFirst']) < 32,probe
    assert probe['completed'] != list(range(1,33)),probe
    assert all(probe['attempts'][str(i)]==(2 if i in [2,3,5,7] else 1) for i in range(1,33)),probe
    assert probe['started']==list(range(1,33)),probe
    if ASR_DIR:
        rendered=base64.b64decode(b.evaluate('window.recordSpeech()'))
        with wave.open(str(Path(ASR_DIR)/'browser-playback.wav'),'wb') as recording:
            recording.setnchannels(1)
            recording.setsampwidth(2)
            recording.setframerate(24000)
            recording.writeframes(rendered)
    print('PASS Web Audio plays all 32 complete sections once and in order; recovers HTTP 429, disconnect, incomplete sample, and empty audio',flush=True)
    b.evaluate("""() => {
      const real=window.fetch;
      window.fetch=async (url,init) => {
        if (!String(url).endsWith('/chat/completions') || JSON.parse(init.body).messages.at(-1).content!=='TEST TAB SCHLIESSEN') return real(url,init);
        const packet={choices:[{delta:{content:'Diese halbe Antwort muss nach dem Schließen erhalten bleiben.'}}]};
        return new Response(new ReadableStream({start(controller) {
          controller.enqueue(new TextEncoder().encode('data: '+JSON.stringify(packet)+'\n\n'));
          // Keep it open, exactly as if the provider were still thinking.
        }}),{headers:{'content-type':'text/event-stream'}});
      };
    }""".replace("+'\n\n'", "+'\\n\\n'"))
    b.get_by_label('Deine Nachricht').fill('TEST TAB SCHLIESSEN')
    b.locator('[data-personal-send]').click()
    expect(b.locator('article').last).to_contain_text('Diese halbe Antwort muss nach dem Schließen erhalten bleiben.')
    b.wait_for_timeout(450)
    b.close()
    b=second.new_page()
    b.goto(ORIGIN+'/'+SLUG,wait_until='domcontentloaded')
    expect(b.locator('article').last).to_contain_text('Diese halbe Antwort muss nach dem Schließen erhalten bleiben.')
    expect(b.locator('article').last).to_contain_text('Vor dem Schließen gesicherter Zwischenstand')
    print('PASS closing a tab while the provider is still streaming restores its encrypted partial reply on reopen',flush=True)
    b.get_by_role('button',name='Sperren und abmelden').click()
    expect(b.get_by_role('button',name='Mit Passwort entsperren')).to_be_enabled()
    b.reload(wait_until='domcontentloaded')
    expect(b.get_by_role('button',name='Mit Passwort entsperren')).to_be_enabled()
    assert not any(cookie['name']=='__Host-bude-personal' for cookie in second.cookies(ORIGIN))
    assert PASSWORD not in json.dumps(b.evaluate('()=>({...localStorage,...sessionStorage})'))
    main=second.new_page()
    main.goto(ORIGIN+'/',wait_until='domcontentloaded')
    main.get_by_role('checkbox',name='Ich stimme den Nutzungsbedingungen zu').check()
    main.get_by_role('button',name='Akzeptieren',exact=True).click()
    expect(main.get_by_role('button',name='Klammertext überspringen')).to_have_attribute('aria-pressed','true')
    print('PASS opted-in private room reopens on reload and through /my, logout revokes it, and the main chat shares the speech preference',flush=True)
    a.goto(ORIGIN+'/'+SLUG,wait_until='domcontentloaded')
    a.get_by_label('Passwort',exact=True).fill(PASSWORD)
    a.get_by_role('button',name='Mit Passwort entsperren').click()
    expect(a.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    a.get_by_role('button',name='Neue Unterhaltung').click()
    expect(a.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    a.get_by_role('button',name='Chat',exact=False).filter(has_text='💬').click()
    a.get_by_label('Deine Nachricht').fill(RAW_PICTURE)
    a.locator('[data-personal-send]').click()
    answer=a.locator('.chat-history article').last
    expect(answer.locator('[data-personal-image-missing]')).to_contain_text('Diese Antwort enthält kein Bild.')
    expect(a.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    assert not provider_payloads[-1].get('modalities')
    calls=len(provider_payloads)
    answer.get_by_role('button',name='Bildauftrag vorbereiten',exact=False).click()
    expect(a.get_by_label('Deine Nachricht')).to_have_value('Prompt: '+RAW_PICTURE)
    assert len(provider_payloads)==calls
    a.locator('[data-personal-send]').click()
    latest_image=a.locator('.chat-history article').last.get_by_alt_text('Bild aus deinem verschlüsselten Verlauf')
    expect(latest_image).to_be_visible()
    expect(latest_image).to_have_attribute('loading','eager')
    a.wait_for_function('()=>[...(Array.from(document.querySelectorAll(".chat-history article")).at(-1)?.querySelectorAll("img")??[])].some(image=>image.naturalWidth>0)')
    assert any(call.get('modalities') for call in provider_payloads[calls:])
    expect(a.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    print('PASS text-only image announcements are honest; preparation costs nothing until Send; then the actual image renders',flush=True)
    preview=latest_image.locator('..')
    downloads=[]
    a.on('download',lambda download: downloads.append(download.suggested_filename))
    preview.click()
    viewer=a.locator('dialog[data-personal-image-panel="viewer"]')
    expect(viewer).to_be_visible()
    expect(viewer.get_by_role('img')).to_be_visible()
    assert not downloads,'Clicking an image must not download it'
    bounds=viewer.evaluate('(box)=>({w:box.clientWidth/innerWidth,h:box.clientHeight/innerHeight})')
    assert .78<bounds['w']<.82 and .78<bounds['h']<.82,bounds
    with a.expect_download() as picture_file:
        viewer.get_by_role('link',name='Bild herunterladen',exact=False).click()
    assert picture_file.value.path().read_bytes().startswith(b'\xff\xd8')
    a.keyboard.press('Escape')
    expect(viewer).to_have_count(0)
    a.get_by_role('button',name='Chat',exact=False).filter(has_text='💬').click()
    a.locator('input[type=file][multiple]').set_input_files({'name':'Galerie-Test.png','mimeType':'image/png','buffer':PNG})
    expect(a.get_by_alt_text('Bild zum Senden')).to_be_visible()
    a.get_by_label('Deine Nachricht').fill('Hier ist eine Vorlage für das Papierboot.')
    a.locator('[data-personal-send]').click()
    expect(a.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    gallery_button=a.locator('[data-personal-open-image-gallery]')
    gallery_button.click()
    gallery=a.get_by_role('dialog',name='Bilder aus dieser Unterhaltung')
    cards=gallery.locator('[data-personal-gallery-item]')
    expect(cards).to_have_count(2)
    expect(gallery.get_by_text('Hochgeladen',exact=True)).to_be_visible()
    expect(gallery.get_by_text('Generiert',exact=True)).to_be_visible()
    before_selection=len(provider_payloads)
    for card in cards.all(): card.locator('label img').click()
    expect(gallery.get_by_role('status')).to_have_count(0)
    expect(gallery.get_by_text('2/3 Bildplätze belegt',exact=False)).to_be_visible()
    cards.first.get_by_role('button',name='Groß ansehen').click()
    expect(viewer).to_be_visible()
    viewer.get_by_role('button',name='Zur Galerie').click()
    expect(gallery.get_by_role('checkbox',checked=True)).to_have_count(2)
    gallery.get_by_role('button',name='Fertig').click()
    expect(gallery).to_be_hidden()
    expect(a.locator('[aria-label="Ausgewählte Bildreferenzen"] button')).to_have_count(2)
    assert len(provider_payloads)==before_selection,'Selecting references must not make a model call'
    a.get_by_role('button',name='Bild erzeugen',exact=False).click()
    a.get_by_label('Deine Nachricht').fill('Prompt: Zwei Papierboote auf einem Tisch.')
    a.locator('[data-personal-send]').click()
    expect(a.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    image_call=next(call for call in provider_payloads[before_selection:] if call.get('modalities'))
    assert sum(part['type']=='image_url' for part in image_call['messages'][-1]['content'])==2
    a.get_by_role('button',name='Neue Unterhaltung').click()
    expect(a.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    gallery_button.click()
    expect(cards).to_have_count(0)
    expect(gallery.get_by_text('Hier erscheinen die Bilder',exact=False)).to_be_visible()
    gallery.get_by_role('button',name='Fertig').click()
    print('PASS gallery spans uploaded and generated assets in this chat only; two references reach the model; 80% viewer and explicit JPEG download',flush=True)
    a.emulate_media(reduced_motion='reduce')
    a.get_by_role('button',name='Chat',exact=False).filter(has_text='💬').click()
    a.get_by_label('Deine Nachricht').fill('Dieser Chat soll genügend Platz zum Scrollen haben. '*60)
    a.locator('[data-personal-send]').click()
    expect(a.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    def scrolling_history():
        history=a.locator('.chat-history')
        history.evaluate("(node)=>{node.style.maxHeight='120px';node.style.minHeight='0';node.scrollTop=0;}")
        assert history.evaluate("(node)=>node.scrollHeight > node.clientHeight + 10")
        return history
    def save_auto_scroll(checked):
        a.get_by_role('button',name='Einstellungen',exact=False).click()
        modal=a.get_by_role('dialog',name='Persönliche Einstellungen')
        option=modal.get_by_role('checkbox',name='Nach Antworten automatisch zur neuesten Nachricht springen',exact=False)
        option.set_checked(checked)
        modal.get_by_role('button',name='Verschlüsselt speichern').click()
        expect(modal.get_by_text('Einstellungen verschlüsselt gespeichert.',exact=False)).to_be_visible()
        modal.get_by_role('button',name='Einstellungen schließen').click()
    save_auto_scroll(False)
    a.goto(ORIGIN+'/'+SLUG,wait_until='domcontentloaded')
    a.get_by_label('Passwort',exact=True).fill(PASSWORD)
    a.get_by_role('button',name='Mit Passwort entsperren').click()
    expect(a.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    a.get_by_role('button',name='Einstellungen',exact=False).click()
    modal=a.get_by_role('dialog',name='Persönliche Einstellungen')
    expect(modal.get_by_role('checkbox',name='Nach Antworten automatisch zur neuesten Nachricht springen',exact=False)).not_to_be_checked()
    modal.get_by_role('button',name='Einstellungen schließen').click()
    scroller=scrolling_history()
    a.get_by_label('Deine Nachricht').fill('Kein automatischer Sprung für diese Antwort.')
    a.locator('[data-personal-send]').click()
    expect(a.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    assert scroller.evaluate('(node)=>node.scrollTop')==0
    a.get_by_role('button',name='Zur neuesten Nachricht').click()
    assert scroller.evaluate('(node)=>node.scrollHeight-node.scrollTop-node.clientHeight')<=2
    save_auto_scroll(True)
    scroller=scrolling_history()
    a.get_by_label('Deine Nachricht').fill('Diese Antwort soll jetzt automatisch nach unten scrollen.')
    a.locator('[data-personal-send]').click()
    expect(a.get_by_role('button',name='Neue Unterhaltung')).to_be_enabled()
    a.wait_for_function("()=>{const n=document.querySelector('.chat-history');return n.scrollTop>0 && n.scrollHeight-n.scrollTop-n.clientHeight<3}")
    print('PASS automatic scrolling on/off, encrypted persistence after reload, manual jump works when off',flush=True)
    checks=[]
    def reject_google_key(route):
        headers={'access-control-allow-origin':ORIGIN,'access-control-allow-methods':'GET, OPTIONS',
                 'access-control-allow-headers':'x-goog-api-key'}
        if route.request.method=='OPTIONS':
            route.fulfill(status=204,headers=headers)
        else:
            checks.append(route.request.method)
            route.fulfill(status=400,headers=headers,json={'error':{'message':'API key not valid.',
                'details':[{'reason':'API_KEY_INVALID'}]}})
    a.context.route('https://generativelanguage.googleapis.com/v1beta/models?**',reject_google_key)
    a.get_by_role('button',name='Einstellungen',exact=False).click()
    settings=a.get_by_role('dialog',name='Persönliche Einstellungen')
    settings.locator('select').first.select_option('google')
    settings.get_by_label('API-Key',exact=True).fill('invalid-synthetic-google-key')
    settings.get_by_role('textbox',name='Chat & Bilder verstehen Modell-ID',exact=True).fill('gemini-4-hydrogen')
    bodies=len(server_bodies)
    settings.get_by_role('button',name='Verschlüsselt speichern').click()
    expect(settings.get_by_role('alert')).to_contain_text('Google akzeptiert diesen API-Key nicht.')
    expect(settings.get_by_role('status')).to_contain_text('noch nicht gespeichert')
    assert len(server_bodies)==bodies and checks==['GET']
    print('PASS invalid Google replacement is rejected before the UI sends any encrypted save',flush=True)
    a.screenshot(path='/tmp/bude-personal-desktop.png',full_page=True)
    b.screenshot(path='/tmp/bude-personal-mobile.png',full_page=True)
    browser.close()
