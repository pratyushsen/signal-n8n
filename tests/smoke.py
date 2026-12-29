"""Use the dashboard's real client API. The workflow must be running."""
import json
from urllib.request import Request,urlopen
from urllib.error import HTTPError
import os
base=os.getenv("SIGNAL_URL","http://127.0.0.1:8780")

def post(route,data):
    req=Request(base+route,json.dumps(data).encode(),{'Origin':base,'Content-Type':'application/json'})
    with urlopen(req,timeout=60) as response:
        return [json.loads(line) for line in response]

def run(person):
    events=post('/run',person)
    assert 'run' in events[-1], events[-1]
    result=events[-1]['run']
    print(person['company'],result['status'],[x['stage'] for x in events[:-1]])
    assert events[0]['stage']=='n8n'
    assert any(x['stage']=='Research' for x in events[:-1])
    return result

people=json.load(urlopen(base+'/contacts'))
happy=run(people[0])
assert happy['status']=='Review' and len(happy['versions'][0]['drafts'])==3
assert happy['ranked'][0]['score']==0.91
for p in people[1:]:
    blocked=run(p)
    assert blocked['status']=='Hold' and blocked['reason'] and not blocked['versions']

change=dict(id=happy['id'],version=1,action='Revise',mode='Shorter',goal=happy['ranked'][1]['goal']['goal_id'])
edited=post('/review',change)[0]
assert len(edited['versions'])==2
email=edited['versions'][-1]['drafts'][0]
decision=dict(id=happy['id'],version=2,action='Approve',index=0,subject=email['subject'],body=email['body'])
try:post('/review',decision)
except HTTPError as error:assert error.code==400
else:raise AssertionError('Approval bypassed confirmation')
assert post('/review',dict(decision,confirmed=True))[0]['status']=='Approved'
print('OK: both branches, revision and approval gate')
