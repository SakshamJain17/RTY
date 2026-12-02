import json
import time
from pathlib import Path
import httpx

BASE='http://127.0.0.1:8770/api'

def wait(client, task_id):
    end=time.monotonic()+260
    last=''
    while time.monotonic()<end:
        response=client.get(BASE+'/tasks/'+task_id);response.raise_for_status();task=response.json()
        mark=f'{task["status"]} · {task["state"]["calls"]} calls'
        if mark!=last:print(mark,flush=True);last=mark
        if task['status'] not in ('queued','running'):
            assert task['status']=='completed',task
            return task
        time.sleep(.5)
    raise TimeoutError(task_id)

with httpx.Client(timeout=30) as c:
    replay=c.post(BASE+'/demo',json={});replay.raise_for_status();replay=replay.json()
    sid=replay['story_id'];tid=replay['topic']['id']
    Path('artifacts/live-state.json').write_text(json.dumps(replay))
    tasks=c.get(BASE+'/tasks',params={'topic_id':tid}).json();wait(c,tasks[0]['id'])
    first=c.get(BASE+'/cards/'+sid).json();assert first['ready'] and first['origin_count']==1
    result=c.post(BASE+'/cards/'+sid+'/correction',json={});result.raise_for_status();assert result.json()['stale']
    job=c.post(BASE+'/cards/'+sid+'/research',json={}).json();wait(c,job['id'])
    second=c.get(BASE+'/cards/'+sid).json();assert not second['stale'] and second['edition_count']==2
    assert any(date in second['summary'] for date in ['14 December', 'December 14']),second['summary']
    question=c.post(BASE+'/cards/'+sid+'/research',json={'question':'Which vehicles are exempt according to the saved notice?'}).json();wait(c,question['id'])
    answer=c.get(BASE+'/cards/'+sid).json()['answers'][0]
    assert answer['body']['citations']
    for ext in ['md','json','pdf']:
        response=c.get(BASE+f'/topics/{tid}/export.{ext}');response.raise_for_status()
        Path('artifacts/replay-brief.'+ext).write_bytes(response.content)
    Path('artifacts/live-verification.json').write_text(json.dumps({'passed':True,'story_id':sid,'topic_id':tid,'summary':second['summary'],'answer':answer},indent=2,ensure_ascii=False))
    print('Live demo, correction, follow-up and all exports passed',flush=True)
