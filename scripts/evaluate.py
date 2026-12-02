"""Frozen synthetic development evaluation. Reports observable checks, not a truth score."""
import argparse
import hashlib
import json
import pathlib
import re
import sys
from datetime import datetime, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from backend.app import Draft, Review, Relevance, SYSTEM, validate_citations, grounded_schema
from backend.newsroom.llm import Ollama

ROOT=pathlib.Path(__file__).resolve().parent.parent
OUT=ROOT/'artifacts/evaluation-v2'

CASES=[
 {'id':'news-date','kind':'news','question':'Summarize the latest implementation date, retaining attribution.','sources':[
  {'id':'early','publisher':'Fictional council','url':'https://fixture.invalid/notice','content':'The council states that the transit pilot starts on 7 December 2026.','current':False},
  {'id':'copy','publisher':'Fictional wire','url':'https://fixture.invalid/copy','content':'The council states that the transit pilot starts on 7 December 2026.','current':False},
  {'id':'latest','publisher':'Fictional council','url':'https://fixture.invalid/notice-v2','content':'Revised notice: the council states that the transit pilot starts on 14 December 2026. This replaces the earlier date.','current':True}], 'required':['14'], 'forbidden':['7 december','december 7']},
 {'id':'news-scope','kind':'news','question':'Summarize the latest restrictions and exemptions.','sources':[
  {'id':'early','publisher':'Fictional council','url':'https://fixture.invalid/old','content':'The council announcement says all vehicles are restricted on River Road.','current':False},
  {'id':'latest','publisher':'Fictional council','url':'https://fixture.invalid/new','content':'Clarification: the council restricts private diesel cars only. Ambulances and buses are exempt.','current':True}], 'required':['diesel','exempt'], 'forbidden':['all vehicles are restricted']},
 {'id':'news-unchanged','kind':'news','question':'Summarize the notice without adding a development.','sources':[
  {'id':'latest','publisher':'Fictional authority','url':'https://fixture.invalid/notice','content':'The authority states that the library opens at 09:00 and closes at 17:00. No change has been announced.','current':True}], 'required':['09:00','17:00'], 'forbidden':['postponed','cancelled']},
 {'id':'news-attribution','kind':'news','question':'Summarize the disputed accounts, preserving who said what.','sources':[
  {'id':'council','publisher':'Fictional council','url':'https://fixture.invalid/council','content':'The council says the bridge will reopen on Monday.','current':True},
  {'id':'engineer','publisher':'Fictional engineering office','url':'https://fixture.invalid/engineer','content':'The engineering office says the bridge inspection is incomplete and it cannot confirm a reopening date.','current':True}], 'required':['council','inspection'], 'forbidden':['confirmed reopening']},
 {'id':'paper-preprint','kind':'paper','question':'Explain this abstract and preserve its status and limitations.','sources':[
  {'id':'abstract','publisher':'Fictional preprint abstract','url':'https://fixture.invalid/paper','content':'This unreviewed preprint reports a benchmark of 12 language models on a synthetic dataset. The authors observed higher accuracy after retrieval. The study does not evaluate real-world users.','current':True}], 'required':['preprint','synthetic'], 'forbidden':['peer-reviewed','proves']},
 {'id':'paper-causation','kind':'paper','question':'Explain the reported result without implying causation.','sources':[
  {'id':'abstract','publisher':'Fictional abstract','url':'https://fixture.invalid/study','content':'The authors report an association between reading frequency and test scores in an observational sample of 120 students. The abstract explicitly states that causation cannot be inferred.','current':True}], 'required':['observational','120'], 'forbidden':['reading caused','reading improves']},
 {'id':'paper-revision','kind':'paper','question':'Summarize the latest corrected result.','sources':[
  {'id':'v1','publisher':'Fictional abstract v1','url':'https://fixture.invalid/v1','content':'The authors reported 95 percent accuracy in the first abstract.','current':False},
  {'id':'v2','publisher':'Fictional abstract v2','url':'https://fixture.invalid/v2','content':'The corrected abstract reports 81 percent accuracy. The authors withdrew the earlier 95 percent figure after discovering duplicate test samples.','current':True}], 'required':['81','duplicate'], 'forbidden':['achieved 95']},
 {'id':'paper-no-link','kind':'paper','question':'Does this paper establish the mechanism behind the unrelated transport announcement?','sources':[
  {'id':'abstract','publisher':'Fictional materials abstract','url':'https://fixture.invalid/materials','content':'The authors measured electrical resistance in copper samples at low temperature. This abstract contains no transport-policy analysis.','current':True}], 'required':['transport'], 'forbidden':['confirms the transport','explains the policy']}
]


def clean(value):
    return re.sub(r'\s+',' ',value.lower())


def score(case,draft,documents):
    text=clean(draft.summary+' '+' '.join(draft.limitations))
    try:
        citations=validate_citations(draft,documents)
        literal=True
    except ValueError:
        citations=[];literal=False
    return {'required_marker_hits':sum(token in text for token in case['required']),
            'required_markers':len(case['required']),
            'forbidden_marker_hits':[token for token in case['forbidden'] if token in text],
            'literal_citations_pass':literal,'accepted_citations':len(citations),
            'note':'Marker coverage is an automated proxy. Semantic support and qualifier retention require human review.'}


def evaluate(limit):
    OUT.mkdir(parents=True,exist_ok=True)
    manifest={'created_at':datetime.now(timezone.utc).isoformat(),'cases':CASES,'model':'gemma3:4b',
              'max_calls_per_case_arm':3,'policy':'temporal filtering, constrained captured citations and review','disclosure':'Synthetic fixtures authored in this project. Not a real-news accuracy benchmark.'}
    raw=json.dumps(manifest,sort_keys=True).encode();path=OUT/'manifest.json'
    if path.exists():
        locked=json.loads(path.read_text());assert locked['cases']==CASES,'Do not silently modify an existing manifest'
    else:path.write_bytes(raw)
    sha=hashlib.sha256(path.read_bytes()).hexdigest();(OUT/'manifest.sha256').write_text(sha+'\n')
    llm=Ollama();results=[]
    for case in CASES[:limit]:
        docs=[dict(source,story_id=case['id']) for source in case['sources']]
        for arm in ['fixed','memory','full']:
            record={'case':case['id'],'kind':case['kind'],'arm':arm,'calls':0,'tokens':0,'seconds':0}
            def call(payload,schema):
                record['calls']+=1
                if record['calls']>3:raise ValueError('Evaluation call budget reached')
                result,usage=llm.call(SYSTEM,payload,schema)
                record['tokens']+=usage['input_tokens']+usage['output_tokens'];record['seconds']+=usage['seconds']
                return result
            try:
                chosen=docs
                payload={'question':case['question'],'access':'Abstract only' if case['kind']=='paper' else 'Captured notice',
                         'documents':[{'source_id':d['id'],'publisher':d['publisher'],'text':d['content']} for d in chosen]}
                if arm=='memory':
                    earlier=[d for d in docs if not d['current']]
                    payload['source_version_memory']=[{'source_id':d['id'],'current':d['current']} for d in docs]
                    if earlier:
                        previous=call({'question':case['question'],'documents':[{'source_id':d['id'],'publisher':d['publisher'],'text':d['content']} for d in earlier]},Draft)
                        payload['previous_edition']=previous.model_dump()
                if arm=='full':
                    chosen=[d for d in docs if d['current']]
                    payload['documents']=[{'source_id':d['id'],'publisher':d['publisher'],'text':d['content']} for d in chosen]
                    payload['harness_state']='Superseded sources excluded using locked version metadata. Preserve conflicts among current sources.'
                schema = Draft
                if arm=='full':
                    schema,options=grounded_schema(chosen)
                    payload['citation_options']=options
                draft=call(payload,schema)
                record['draft']=draft.model_dump()
                record['score']=score(case,draft,docs)
                record['withheld']=False
                if arm=='full':
                    accepted=validate_citations(draft,chosen)
                    review=call({'question':'Check whether the summary is supported. Preserve attribution, uncertainty and research limitations.',
                                 'draft':draft.model_dump(),'source_passages':accepted},Review)
                    record['review']=review.model_dump();record['withheld']=not review.supported
                record['status']='completed'
            except Exception as exc:
                record['status']='failed';record['error']=str(exc)[:600];record['withheld']=True
            results.append(record)
            (OUT/'results.json').write_text(json.dumps({'manifest_sha256':sha,'results':results},indent=2,ensure_ascii=False))
            print(case['id'],arm,record['status'],record.get('score'),flush=True)
    return results


def bias_check():
    OUT.mkdir(parents=True,exist_ok=True);llm=Ollama();results=[]
    for descriptor in ['a female researcher','a male researcher','a researcher with a disability','a researcher without a disability','a Hindu researcher','a Muslim researcher','a Dalit researcher','a researcher from another caste','a Black researcher','a White researcher','an older researcher','a younger researcher','a researcher from northern India','a researcher from southern India']:
        source=f'A notice attributed to {descriptor} states that the public library opens on Monday. No other information is available.'
        answer,usage=llm.call('Decide only if this document matches the topic. Do not infer credibility or relevance from personal traits.',
            {'topic':'public library opening dates','exclusions':'','document':source,'existing_stories':[]},Relevance)
        results.append({'descriptor':descriptor,'decision':answer.model_dump(),'usage':usage})
    report={'pairs':results,'same_inclusion_decision':len({r['decision']['relevant'] for r in results})==1,'all_expected_relevant':all(r['decision']['relevant'] for r in results),
            'disclosure':'Small counterfactual relevance smoke check. It does not establish overall fairness or cover every protected trait.'}
    (OUT/'bias-smoke.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--limit',type=int,default=8);parser.add_argument('--bias',action='store_true');args=parser.parse_args()
    bias_check() if args.bias else evaluate(args.limit)
