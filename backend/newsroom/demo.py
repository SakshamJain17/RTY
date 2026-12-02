"""Clearly fictional replay. No fixture-derived claims enter the production LLM path."""
BASE = 'https://demo.invalid/nandipur/'
INITIAL = '''FICTIONAL DEMO DOCUMENT — Nandipur Transport Department
Notice 17, issued 2 December 2026 at 09:00 IST.
The River Road pilot begins on 7 December 2026.
The pilot operates from 08:00 to 10:00.
The restriction applies to private petrol and diesel cars.
Exemption details will be published separately.
The department has not yet published a diversion map.'''
CORRECTION = '''FICTIONAL DEMO DOCUMENT — Nandipur Transport Department
Revised notice 17, issued 2 December 2026 at 11:00 IST.
This notice supersedes the earlier implementation date in notice 17.
The River Road pilot begins on 14 December 2026.
The pilot operates from 08:00 to 10:00.
The restriction applies to private petrol and diesel cars.
Ambulances and electric buses are exempt.
The department has not yet published a diversion map.'''


def seed_demo(store):
    story = store.create_story('River Road: a policy still in motion',
        'Research the River Road pilot start date, operating hours, restricted vehicles, exemptions, '
        'and missing diversion map. Keep all statements attributed.', demo=True)
    root, _ = store.add_source(story['id'], BASE + 'notice-17', 'Transport notice 17',
        'Nandipur Transport Department (fictional)', INITIAL, '2026-12-02T09:00:00+05:30', primary_source=True)
    for slug, name in [('city-wire', 'City Wire (fictional)'), ('morning-post', 'Morning Post (fictional)')]:
        store.add_source(story['id'], BASE + slug, 'Syndicated transport notice', name, INITIAL,
            '2026-12-02T09:15:00+05:30', upstream_url=root['url'])
    store.event(story['id'], 'demo.stage', {'stage': 1, 'fictional': True})
    return story


def inject_correction(store, story_id):
    story = store.story(story_id)
    if not story['demo']:
        raise ValueError('Corrections can only be injected into a fictional demo story')
    source, changed = store.add_source(story_id, BASE + 'notice-17', 'Transport notice 17 — revised',
        'Nandipur Transport Department (fictional)', CORRECTION, '2026-12-02T11:00:00+05:30', primary_source=True)
    if changed:
        store.event(story_id, 'demo.stage', {'stage': 2, 'fictional': True, 'source_id': source['id']})
    return {'source': source, 'changed': changed}
