"""Evidence gates, provenance graph, source-version invalidation, and brief revisions."""
import difflib
import json
import re
from collections import defaultdict

from .store import digest, ident, now


def normalized(value):
    return re.sub(r'\s+', ' ', value.casefold()).strip().rstrip('.;')


def accept_extraction(store, source, extraction):
    accepted, rejected = [], []
    for claim in extraction.claims:
        start = source['content'].find(claim.quote)
        if start < 0:
            rejected.append({'key': claim.key, 'reason': 'Quote is not an exact substring of the captured source'})
            continue
        # Prevent unsupported values hiding behind unrelated real quotations.
        if normalized(claim.value) not in normalized(claim.quote):
            rejected.append({'key': claim.key, 'reason': 'Proposed value does not occur in the quoted evidence'})
            continue
        key = re.sub(r'[^a-z0-9_]+', '_', claim.key.lower()).strip('_')[:100]
        if not key:
            rejected.append({'key': claim.key, 'reason': 'Empty normalized claim key'})
            continue
        assertion_id = ident()
        with store.db() as db:
            db.execute('INSERT OR IGNORE INTO assertions VALUES (?,?,?,?,?,?,?,?,?)',
                       (assertion_id, source['story_id'], source['id'], key, claim.label, claim.value,
                        claim.quote, start, start + len(claim.quote)))
        accepted.append({'key': key, 'quote': claim.quote})
    with store.db() as db:
        db.execute('UPDATE sources SET processed=1 WHERE id=?', (source['id'],))
        for question in extraction.open_questions:
            if 8 <= len(question) <= 500:
                db.execute('INSERT OR IGNORE INTO questions VALUES (?,?,?,?)',
                           (ident(), source['story_id'], question, now()))
    return {'accepted': accepted, 'rejected': rejected}


def dossier(store, story_id):
    story = store.story(story_id)
    all_sources = store.rows('SELECT * FROM sources WHERE story_id=? ORDER BY captured_at', (story_id,))
    latest = {s['url']: s for s in all_sources}
    by_id = {s['id']: s for s in all_sources}

    def lineage(source):
        seen = set()
        current = source
        while current.get('upstream_url') and current['upstream_url'] not in seen:
            target = current['upstream_url']
            seen.add(target)
            if target not in latest:
                return target
            current = latest[target]
        return current['url']

    # Identical captured text is one evidence family even if served at several URLs.
    hash_roots = {}
    roots = {}
    for source in latest.values():
        root = lineage(source)
        roots[source['id']] = hash_roots.setdefault(source['content_hash'], root)

    def stale_reason(source):
        if latest[source['url']]['id'] != source['id']:
            return 'superseded source version'
        seen, current = set(), source
        while current.get('upstream_url') and current['upstream_url'] not in seen:
            target = current['upstream_url']
            seen.add(target)
            parent = latest.get(target)
            if not parent:
                break
            if parent['revision'] > 1 and parent['captured_at'] > source['captured_at']:
                return 'upstream source changed; this derivative needs rechecking'
            current = parent
        return None

    grouped = defaultdict(list)
    historical = []
    for assertion in store.rows('SELECT * FROM assertions WHERE story_id=?', (story_id,)):
        source = by_id[assertion['source_id']]
        reason = stale_reason(source)
        assertion.update(source_title=source['title'], publisher=source['publisher'],
                         url=source['url'], revision=source['revision'],
                         published_at=source['published_at'], captured_at=source['captured_at'],
                         primary_source=bool(source['primary_source']),
                         origin=roots.get(source['id'], lineage(source)), stale_reason=reason)
        if reason:
            historical.append(assertion)
        else:
            grouped[assertion['claim_key']].append(assertion)
    claims = []
    all_keys = set(grouped) | {a['claim_key'] for a in historical}
    for key in sorted(all_keys):
        assertions = grouped.get(key, [])
        old = [a for a in historical if a['claim_key'] == key]
        values = defaultdict(list)
        for assertion in assertions:
            values[normalized(assertion['value'])].append(assertion)
        origins = {a['origin'] for a in assertions}
        if not assertions:
            status = 'needs_research'
        elif len(values) > 1:
            status = 'conflicting'
        elif len(origins) > 1:
            status = 'multiple_origins'
        else:
            status = 'attributed'
        exemplar = (assertions or old)[0]
        claims.append({'key': key, 'label': exemplar['label'], 'status': status,
                       'independent_origin_count': len(origins),
                       'assertions': assertions, 'historical_assertions': old})
    source_views = []
    for source in all_sources:
        source_views.append({**source, 'stale_reason': stale_reason(source), 'origin': lineage(source),
                             'current': latest[source['url']]['id'] == source['id']})
    revisions = store.rows('SELECT * FROM revisions WHERE story_id=? ORDER BY created_at DESC', (story_id,))
    for revision in revisions:
        revision['body'] = json.loads(revision['body'])
        revision['approval'] = store.one('SELECT * FROM approvals WHERE revision_id=?', (revision['id'],))
    fingerprint = digest(json.dumps([(s['id'], s['processed']) for s in latest.values()], sort_keys=True))
    return {'story': story, 'claims': claims, 'sources': source_views,
            'questions': store.rows('SELECT * FROM questions WHERE story_id=? ORDER BY created_at', (story_id,)),
            'revisions': revisions, 'fingerprint': fingerprint,
            'brief_stale': bool(revisions and revisions[0]['input_fingerprint'] != fingerprint),
            'metrics': {'sources': len(latest), 'snapshots': len(all_sources), 'claims': len(claims),
                        'conflicts': sum(c['status'] == 'conflicting' for c in claims),
                        'needs_research': sum(c['status'] == 'needs_research' for c in claims)}}


def compose(store, story_id, job_id=None):
    data = dossier(store, story_id)
    sections = []
    for claim in data['claims']:
        # Render literal source quotations, never unconstrained model prose as established fact.
        lines = [{'text': f'{a["publisher"]} states: “{a["quote"]}”',
                  'assertion_id': a['id'], 'source_id': a['source_id'],
                  'url': a['url'], 'quote': a['quote'], 'revision': a['revision']}
                 for a in claim['assertions']]
        sections.append({'key': claim['key'], 'heading': claim['label'],
                         'status': claim['status'], 'evidence': lines,
                         'note': ('Conflicting source accounts; editor must resolve.' if claim['status'] == 'conflicting'
                                  else 'Previous evidence is stale; research again.' if not lines
                                  else 'Attributed source claim; not independently established truth.')})
    body = {'title': data['story']['title'], 'sections': sections,
            'questions': [q['question'] for q in data['questions']],
            'editorial_status': 'draft_requires_review',
            'disclosure': 'Fictional recorded scenario.' if data['story']['demo'] else 'Machine-assisted research; editor review required.'}
    previous = data['revisions'][0] if data['revisions'] else None
    if previous and previous['input_fingerprint'] == data['fingerprint']:
        return previous
    old = {s['key']: s for s in previous['body']['sections']} if previous else {}
    new = {s['key']: s for s in sections}
    changed = [key for key in sorted(set(old) | set(new)) if old.get(key) != new.get(key)]
    body['changed_claims'] = changed
    body['diff'] = '\n'.join(difflib.unified_diff(
        json.dumps(previous['body']['sections'] if previous else [], indent=2, ensure_ascii=False).splitlines(),
        json.dumps(sections, indent=2, ensure_ascii=False).splitlines(), fromfile='previous', tofile='current', lineterm=''))
    revision_id = ident()
    with store.db() as db:
        db.execute('INSERT INTO revisions VALUES (?,?,?,?,?)',
                   (revision_id, story_id, now(), json.dumps(body, ensure_ascii=False), data['fingerprint']))
    store.event(story_id, 'brief.revised', {'revision_id': revision_id, 'changed_claims': changed,
                                         'previous_revision_id': previous['id'] if previous else None}, job_id)
    return next(r for r in dossier(store, story_id)['revisions'] if r['id'] == revision_id)


def export_markdown(data):
    lines = [f'# {data["story"]["title"]}', '', 'AAJ TAK · Research draft · Editor review required', '']
    if data['story']['demo']:
        lines += ['**FICTIONAL DEMONSTRATION — not real news.**', '']
    if data['brief_stale']:
        lines += ['**STALE BRIEF: sources changed after the last revision. Run research again.**', '']
    if data['revisions']:
        for section in data['revisions'][0]['body']['sections']:
            lines += [f'## {section["heading"]} [{section["status"]}]', '', section['note'], '']
            for evidence in section['evidence']:
                lines += [evidence['text'], f'Source: {evidence["url"]} · snapshot {evidence["source_id"]}', '']
    lines += ['## Research questions', ''] + ['- ' + q['question'] for q in data['questions']]
    return '\n'.join(lines) + '\n'
