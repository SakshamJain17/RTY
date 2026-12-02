import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend import app as api
from backend.newsroom.store import Store


def test_arxiv_metadata_and_pdf_links(monkeypatch):
    atom = b'''<feed xmlns="http://www.w3.org/2005/Atom"><entry>
      <id>http://arxiv.org/abs/2612.00001v2</id><title>A research paper</title>
      <summary>An abstract with qualified findings.</summary><published>2026-12-01</published>
      <author><name>Researcher</name></author></entry></feed>'''
    monkeypatch.setattr(api, 'public_get', lambda url: (atom, '', url))
    monkeypatch.setattr(api, 'last_arxiv', 0)
    paper = api.arxiv_search('research')[0]
    assert paper['publisher'] == 'arXiv'
    assert paper['authors'] == 'Researcher'
    assert 'Abstract only' in paper['access']
    assert api.arxiv_pdf_url(paper['url']) == 'https://arxiv.org/pdf/2612.00001v2'
    assert api.arxiv_pdf_url('https://arxiv.org.evil.test/abs/2612.00001') is None


def test_arxiv_failure_is_disclosed(monkeypatch):
    def unavailable(query):
        raise ValueError('Upstream HTTP 403')
    monkeypatch.setattr(api, 'arxiv_search', unavailable)
    monkeypatch.setattr(api, 'public_get', lambda url: (b'{"results": []}', '', url))
    events = []
    assert api.paper_search('research', lambda message, detail: events.append((message, detail))) == []
    assert events[0][1]['fallback'] == 'OpenAlex'
    assert '403' in events[0][1]['reason']


class LocalTestModel:
    """Isolated test double for control flow. Live inference is checked separately."""
    def call(self, system, payload, schema, timeout=80):
        if issubclass(schema, api.Draft):
            document = payload['documents'][0]
            sentence = next(line for line in document['text'].splitlines() if 'begins on' in line)
            output = api.Draft(headline='Transport department announces pilot date', summary='The department states: '+sentence,
                citations=[api.Citation(source_id=document['source_id'], quote=sentence)], limitations=['Fictional test source.'], questions=['Where is the diversion map?'])
        elif schema is api.Review:
            output = api.Review(supported=True, reason='The test passage supports the draft.')
        elif schema is api.Investigation:
            output = api.Investigation(action='read_saved', query='', reason='The notice answers the question.')
        else:
            raise AssertionError('Unexpected model call')
        return output, {'input_tokens': 10, 'output_tokens': 10}


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    schemas = api.store.rows("SELECT sql FROM sqlite_master WHERE type='table' AND sql IS NOT NULL AND name!='sqlite_sequence'")
    store = Store(tmp_path/'runtime.sqlite3')
    with store.db() as db:
        for row in schemas:
            db.execute(row['sql'].replace('CREATE TABLE ', 'CREATE TABLE IF NOT EXISTS ', 1))
    monkeypatch.setattr(api, 'store', store)
    monkeypatch.setattr(api, 'model', LocalTestModel())
    api.worker_stop.clear()
    client = TestClient(api.app)  # Explicit execution below avoids a concurrent worker in unit tests.
    return client, store


def fixture_story(client):
    response = client.post('/api/demo', json={})
    assert response.status_code == 201, response.text
    replay = response.json()
    jobs = client.get('/api/tasks', params={'topic_id': replay['topic']['id']}).json()
    return replay['story_id'], replay['topic']['id'], jobs[0]['id']


def test_correction_retains_history_and_marks_stale(isolated):
    client, store = isolated
    sid, tid, jid = fixture_story(client)
    api.execute(jid)
    initial = client.get('/api/cards/'+sid).json()
    assert initial['ready'] and initial['origin_count']==1
    assert isinstance(initial['saved'], bool)
    corrected = client.post('/api/cards/'+sid+'/correction',json={}).json()
    assert corrected['stale']
    update = client.post('/api/cards/'+sid+'/research',json={}).json()
    api.execute(update['id'])
    final = client.get('/api/cards/'+sid).json()
    assert final['edition_count']==2 and not final['stale']
    assert '14 December' in final['summary']
    assert '7 December' in final['editions'][1]['body']['summary']


def test_quote_whitespace_maps_back_to_original_span():
    text='The policy starts on Monday.\nThe policy covers buses.'
    doc={'id':'s','content':text,'url':'https://example.org','publisher':'Council'}
    draft=api.Draft(headline='Council policy',summary='The council states a new policy.',citations=[api.Citation(source_id='s',quote=text.replace('\n',' '))],limitations=[],questions=[])
    accepted=api.validate_citations(draft,[doc])[0]
    assert accepted['quote']==text
    assert text[accepted['start']:accepted['end']]==accepted['quote']
    draft.citations[0].quote='The policy starts on Friday.'
    with pytest.raises(ValueError):api.validate_citations(draft,[doc])


def test_unknown_source_id_rejected():
    draft=api.Draft(headline='A story',summary='A report states something happened.',citations=[api.Citation(source_id='fake',quote='The policy covers buses.')],limitations=[],questions=[])
    with pytest.raises(ValueError):api.validate_citations(draft,[])


def test_pause_resume_cancel_and_duplicate_task_guard(isolated):
    client,store=isolated
    sid,tid,jid=fixture_story(client)
    assert client.post('/api/cards/'+sid+'/research',json={}).status_code==400
    assert client.post('/api/tasks/'+jid+'/pause',json={}).json()['status']=='paused'
    assert client.post('/api/tasks/'+jid+'/resume',json={}).json()['status']=='queued'
    assert client.post('/api/tasks/'+jid+'/cancel',json={}).json()['status']=='cancelled'
    assert client.post('/api/tasks/'+jid+'/resume',json={}).status_code==400


def test_budget_and_idempotent_edition(isolated):
    client,store=isolated
    sid,tid,jid=fixture_story(client)
    api.execute(jid)
    again=client.post('/api/cards/'+sid+'/research',json={'max_calls':1}).json()
    api.execute(again['id'])
    task=client.get('/api/tasks/'+again['id']).json()
    assert task['status']=='completed' and task['state']['calls']==0
    assert client.get('/api/cards/'+sid).json()['edition_count']==1


def test_model_failure_preserves_sources(isolated,monkeypatch):
    client,store=isolated
    sid,tid,jid=fixture_story(client)
    def offline(*args,**kwargs):raise RuntimeError('model offline')
    monkeypatch.setattr(api.model,'call',offline)
    api.execute(jid)
    assert client.get('/api/tasks/'+jid).json()['status']=='failed'
    assert len(client.get('/api/cards/'+sid).json()['sources'])==3


def test_followup_is_persistent(isolated):
    client,store=isolated
    sid,tid,jid=fixture_story(client);api.execute(jid)
    task=client.post('/api/cards/'+sid+'/research',json={'question':'When does the pilot start?'}).json();api.execute(task['id'])
    final=client.get('/api/cards/'+sid).json()
    assert final['answers'][0]['body']['citations']
    assert any(e['kind']=='investigate' for e in client.get('/api/tasks/'+task['id']).json()['events'])


def test_saved_following_and_feedback_filters(isolated):
    client,store=isolated
    sid,tid,jid=fixture_story(client)
    result=client.patch('/api/cards/'+sid,json={'saved':True,'followed':True}).json()
    assert result['saved'] and result['followed']
    assert client.get('/api/feed?saved=true').json()['items']
    client.patch('/api/cards/'+sid,json={'dismissed':True})
    assert not client.get('/api/feed').json()['items']


def test_exports_include_sources_and_stale_label(isolated):
    client,store=isolated
    sid,tid,jid=fixture_story(client);api.execute(jid)
    client.post('/api/cards/'+sid+'/correction',json={})
    markdown=client.get('/api/topics/'+tid+'/export.md')
    assert 'STALE' in markdown.text and 'FICTIONAL' in markdown.text
    pdf=client.get('/api/topics/'+tid+'/export.pdf')
    assert pdf.status_code==200 and pdf.content.startswith(b'%PDF')


def test_cross_origin_and_bad_input(isolated):
    client,store=isolated
    assert client.post('/api/demo',headers={'Origin':'https://unrelated.example'},json={}).status_code==403
    assert client.post('/api/topics',json={'name':''}).status_code==422
    assert client.get('/api/cards/does-not-exist').status_code==404


def test_source_deduplication_groups_exact_copies(isolated):
    client,store=isolated
    profile=client.post('/api/topics',json={'name':'Transport'}).json()
    content='The council states that the transport pilot begins on Monday.'
    ids=[]
    for url in ['https://fixture.invalid/a','https://fixture.invalid/b']:
        result=client.post('/api/topics/'+profile['id']+'/sources',json={'title':'Transport notice','url':url,'publisher':'Fictional council','content':content}).json()
        ids.append(result['id'])
    assert ids[0]==ids[1]
    assert len(client.get('/api/feed').json()['items'])==1
    assert client.get('/api/cards/'+ids[0]).json()['origin_count']==1


def test_restart_and_resume_keeps_completed_evidence(isolated):
    client,store=isolated
    sid,tid,jid=fixture_story(client)
    task=api.task_view(jid)
    state=task['state'];state['calls']=1
    with store.db() as db:
        db.execute("UPDATE tasks SET status='paused',state=? WHERE id=?",(json.dumps(state),jid))
    client.post('/api/tasks/'+jid+'/resume',json={})
    api.execute(jid)
    final=client.get('/api/tasks/'+jid).json()
    assert final['status']=='completed' and final['state']['calls']==3
    assert client.get('/api/cards/'+sid).json()['sources']


def test_schema_constrains_citations_to_captured_passages():
    document={'id':'known-source','publisher':'Council','content':'The library opens on Monday. The library closes at 17:00.'}
    schema,options=api.grounded_schema([document])
    encoded=json.dumps(schema.model_json_schema())
    assert 'known-source' in encoded and 'Monday' in encoded
    assert options[0]['passages'][0]=='The library opens on Monday.'


def test_rejected_draft_is_failed_and_can_be_researched_again(isolated,monkeypatch):
    client,store=isolated
    sid,tid,jid=fixture_story(client)
    original=api.model.call
    def reject(system,payload,schema,timeout=80):
        if schema is api.Review:return api.Review(supported=False,reason='A qualification is missing.'),{'input_tokens':10,'output_tokens':10}
        return original(system,payload,schema,timeout)
    monkeypatch.setattr(api.model,'call',reject)
    api.execute(jid)
    task=client.get('/api/tasks/'+jid).json()
    assert task['status']=='failed'
    assert not client.get('/api/cards/'+sid).json()['ready']
    monkeypatch.setattr(api.model,'call',original)
    resumed=client.post('/api/tasks/'+jid+'/resume',json={}).json()
    assert resumed['state']['cursor']==0
    api.execute(jid)
    assert client.get('/api/tasks/'+jid).json()['status']=='completed'
    assert client.get('/api/cards/'+sid).json()['ready']
