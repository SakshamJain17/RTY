"""Local-only REST API, durable worker lifecycle, event stream, and judge dashboard."""
import asyncio
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .demo import inject_correction, seed_demo
from .engine import Engine
from .evidence import dossier, export_markdown
from .store import Store, now
from .tools import MAX_BYTES, extract_document, fetch_document, read_feed

ROOT = Path(__file__).resolve().parent.parent


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class StoryInput(StrictModel):
    title: str = Field(min_length=3, max_length=200)
    objective: str = Field(min_length=10, max_length=1500)


class SourceInput(StrictModel):
    url: str = Field(min_length=5, max_length=2000)
    title: str = Field(min_length=2, max_length=300)
    publisher: str = Field(min_length=2, max_length=200)
    content: str = Field(min_length=30, max_length=60000)
    published_at: str | None = Field(default=None, max_length=80)
    upstream_url: str | None = Field(default=None, max_length=2000)
    primary_source: bool = False


class URLInput(StrictModel):
    url: str = Field(min_length=8, max_length=2000)


class JobInput(StrictModel):
    max_model_calls: int = Field(default=18, ge=2, le=60)
    max_tool_calls: int = Field(default=12, ge=1, le=40)
    max_seconds: int = Field(default=300, ge=10, le=1800)
    discovery: bool = False
    max_searches: int = Field(default=2, ge=0, le=5)
    max_fetches: int = Field(default=3, ge=0, le=10)
    refresh_sources: bool = False
    language: str = Field(default='en', pattern=r'^(en|en-hi)$')


class ApprovalInput(StrictModel):
    editor: str = Field(min_length=2, max_length=100)


def create_app(db_path=None, llm=None, start_worker=True):
    store = Store(db_path or os.getenv('AAJ_DB', str(ROOT / 'data/newsroom.sqlite3')))
    engine = Engine(store, llm)

    @asynccontextmanager
    async def lifespan(app):
        if start_worker:
            engine.start()
        yield
        engine.stop()

    app = FastAPI(title='AAJ TAK · Newsroom Research Harness', version='0.1.0', lifespan=lifespan,
                  description='Independent local prototype. Not affiliated with the Aaj Tak broadcaster.')
    app.state.store = store
    app.state.engine = engine
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost', 'testserver'])

    @app.middleware('http')
    async def local_boundary(request, call_next):
        origin = request.headers.get('origin')
        if origin and urlsplit(origin).netloc != request.headers.get('host'):
            return PlainTextResponse('Cross-origin requests are blocked', status_code=403)
        length = request.headers.get('content-length', '0')
        if not length.isdigit() or int(length) > MAX_BYTES:
            return PlainTextResponse('Request body exceeds 2 MB', status_code=413)
        if request.method in ('POST', 'PUT', 'PATCH'):
            # Enforce the size bound even for chunked requests without Content-Length.
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > MAX_BYTES:
                    return PlainTextResponse('Request body exceeds 2 MB', status_code=413)
            request._body = bytes(body)
        response = await call_next(request)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Content-Security-Policy'] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; "
            "connect-src 'self'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        if request.url.path in ('/docs', '/redoc'):
            response.headers['Content-Security-Policy'] = (
                "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
                "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; img-src 'self' data: https://fastapi.tiangolo.com; "
                "connect-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        return response

    @app.exception_handler(KeyError)
    async def missing(request, exc):
        return PlainTextResponse(str(exc), status_code=404)

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return PlainTextResponse(str(exc), status_code=400)

    @app.get('/api/health')
    def health():
        return {'service': 'AAJ TAK', 'mode': 'local-first', 'model': engine.llm.health(),
                'database': 'ready', 'worker': bool(engine.thread and engine.thread.is_alive()),
                'paid_api_required': False}

    @app.get('/api/stories')
    def stories():
        return store.rows('SELECT * FROM stories ORDER BY created_at DESC')

    @app.post('/api/stories', status_code=201)
    def create_story(body: StoryInput):
        return store.create_story(body.title, body.objective)

    @app.get('/api/stories/{story_id}')
    def get_story(story_id: str):
        data = dossier(store, story_id)
        data['jobs'] = store.rows('SELECT * FROM jobs WHERE story_id=? ORDER BY created_at DESC', (story_id,))
        for job in data['jobs']:
            job['config'], job['checkpoint'] = json.loads(job['config']), json.loads(job['checkpoint'])
        translation = store.one("SELECT payload FROM events WHERE story_id=? AND kind='brief.hindi_draft' ORDER BY seq DESC LIMIT 1",
                                (story_id,))
        data['hindi'] = json.loads(translation['payload']) if translation else None
        return data

    @app.post('/api/stories/{story_id}/sources', status_code=201)
    def add_source(story_id: str, body: SourceInput):
        if urlsplit(body.url).scheme not in ('http', 'https', 'upload'):
            raise ValueError('Source identifier must use http(s) or upload://')
        if body.upstream_url and body.upstream_url == body.url:
            raise ValueError('A source cannot cite itself as its upstream')
        source, changed = store.add_source(story_id, **body.model_dump())
        return {'source': source, 'changed': changed}

    @app.post('/api/stories/{story_id}/fetch', status_code=201)
    def fetch_source(story_id: str, body: URLInput):
        store.story(story_id)
        document = fetch_document(body.url)
        source, changed = store.add_source(story_id, body.url, document['title'],
                                          document['publisher'], document['content'])
        store.event(story_id, 'manual.fetch', {'source_id': source['id'], 'final_url': document['url'],
                                             'robots_status': document['robots_status']})
        return {'source': source, 'changed': changed}

    @app.post('/api/stories/{story_id}/feed')
    def discover_feed(story_id: str, body: URLInput):
        store.story(story_id)
        candidates = read_feed(body.url)
        store.event(story_id, 'feed.discovered', {'url': body.url, 'candidates': candidates})
        return {'candidates': candidates, 'note': 'Discovery links only. Fetch a document before citing its content.'}

    @app.post('/api/stories/{story_id}/documents', status_code=201)
    async def upload_document(story_id: str, request: Request,
                              filename: str = Query(default='document.pdf', max_length=200)):
        store.story(story_id)
        raw = await request.body()
        document = extract_document(raw, request.headers.get('content-type', 'application/pdf'))
        source, changed = store.add_source(story_id, 'upload://' + filename, document['title'],
                                          'Editor-uploaded document', document['content'])
        return {'source': source, 'changed': changed}

    @app.post('/api/stories/{story_id}/jobs', status_code=202)
    def start_job(story_id: str, body: JobInput):
        return engine.enqueue(story_id, body.model_dump())

    @app.get('/api/jobs/{job_id}')
    def get_job(job_id: str):
        job = store.one('SELECT * FROM jobs WHERE id=?', (job_id,))
        if not job:
            raise KeyError('Job not found')
        job['config'], job['checkpoint'] = json.loads(job['config']), json.loads(job['checkpoint'])
        return job

    @app.post('/api/jobs/{job_id}/{operation}')
    def control_job(job_id: str, operation: str):
        job = get_job(job_id)
        if operation == 'pause' and job['status'] in ('queued', 'running'):
            status = 'paused'
        elif operation == 'cancel' and job['status'] in ('queued', 'running', 'paused'):
            status = 'cancelled'
        elif operation == 'resume' and job['status'] in ('paused', 'failed'):
            if engine.current_job == job_id:
                raise ValueError('An in-flight action is still checkpointing. Retry resume in a moment.')
            # Never allow two jobs to mutate the same story concurrently.
            active = store.active_job(job['story_id'])
            if active and active['id'] != job_id:
                raise ValueError('Another job is active for this story')
            state = job['checkpoint']
            pending = {s['id'] for s in store.latest_sources(job['story_id']) if not s['processed']}
            state['attempted_sources'] = [s for s in state['attempted_sources'] if s not in pending]
            store.update_job(job_id, checkpoint=json.dumps(state))
            status = 'queued'
        else:
            raise ValueError(f'Cannot {operation} a {job["status"]} job')
        store.update_job(job_id, status=status, error=None)
        store.event(job['story_id'], 'job.' + operation, {'status': status}, job_id)
        engine.wake.set()
        return get_job(job_id)

    @app.get('/api/stories/{story_id}/events')
    def events(story_id: str, after: int = Query(default=0, ge=0)):
        store.story(story_id)
        rows = store.rows('SELECT * FROM events WHERE story_id=? AND seq>? ORDER BY seq LIMIT 300', (story_id, after))
        for row in rows:
            row['payload'] = json.loads(row['payload'])
        return rows

    @app.get('/api/stories/{story_id}/stream')
    async def stream(story_id: str, request: Request, after: int = 0):
        store.story(story_id)

        async def generate():
            cursor = after
            while not await request.is_disconnected():
                rows = events(story_id, cursor)
                for row in rows:
                    cursor = row['seq']
                    yield f'id: {cursor}\ndata: {json.dumps(row, ensure_ascii=False)}\n\n'
                if not rows:
                    yield ': heartbeat\n\n'
                await asyncio.sleep(0.8)
        return StreamingResponse(generate(), media_type='text/event-stream',
                                 headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})

    @app.get('/api/stories/{story_id}/graph')
    def graph(story_id: str):
        data = dossier(store, story_id)
        nodes, edges = [], []
        for source in data['sources']:
            nodes.append({'id': source['id'], 'type': 'source', 'label': source['title'], 'current': source['current']})
            if source['upstream_url']:
                for parent in data['sources']:
                    if parent['url'] == source['upstream_url'] and parent['current']:
                        edges.append({'from': source['id'], 'to': parent['id'], 'type': 'declared_derivative'})
        for claim in data['claims']:
            nodes.append({'id': claim['key'], 'type': 'claim', 'label': claim['label'], 'status': claim['status']})
            for assertion in claim['assertions'] + claim['historical_assertions']:
                edges.append({'from': assertion['source_id'], 'to': claim['key'],
                              'type': 'historical_evidence' if assertion['stale_reason'] else 'supports_attribution',
                              'assertion_id': assertion['id']})
        return {'nodes': nodes, 'edges': edges}

    @app.get('/api/stories/{story_id}/audit')
    def audit(story_id: str):
        store.story(story_id)
        return store.verify_audit(story_id)

    @app.post('/api/stories/{story_id}/approve')
    def approve(story_id: str, body: ApprovalInput):
        data = dossier(store, story_id)
        if not data['revisions'] or data['brief_stale']:
            raise ValueError('No current briefing to approve; run research first')
        if store.active_job(story_id):
            raise ValueError('Wait for the active research job before approving')
        if any(c['status'] in ('conflicting', 'needs_research') for c in data['claims']):
            raise ValueError('Unresolved conflicts or stale evidence remain')
        if not any(c['assertions'] for c in data['claims']):
            raise ValueError('No grounded claims to review')
        revision_id = data['revisions'][0]['id']
        with store.db() as db:
            db.execute('INSERT OR IGNORE INTO approvals VALUES (?,?,?)', (revision_id, body.editor, now()))
        store.event(story_id, 'brief.editor_approved', {'revision_id': revision_id, 'editor': body.editor})
        return {'revision_id': revision_id, 'status': 'editor_review_recorded',
                'note': 'Local editor acknowledgement. No external publication was performed.'}

    @app.get('/api/stories/{story_id}/export.md')
    def export_md(story_id: str):
        return PlainTextResponse(export_markdown(dossier(store, story_id)), media_type='text/markdown',
                                 headers={'Content-Disposition': 'attachment; filename="aaj-tak-brief.md"'})

    @app.get('/api/stories/{story_id}/export.json')
    def export_json(story_id: str):
        return {'dossier': get_story(story_id),
                'events': [dict(e, payload=json.loads(e['payload'])) for e in store.rows(
                    'SELECT * FROM events WHERE story_id=? ORDER BY seq', (story_id,))],
                'audit': store.verify_audit(story_id)}

    @app.post('/api/demo', status_code=201)
    def demo():
        return seed_demo(store)

    @app.post('/api/stories/{story_id}/demo-correction')
    def correction(story_id: str):
        if store.active_job(story_id):
            raise ValueError('Finish or cancel the current job before introducing the correction')
        return inject_correction(store, story_id)

    @app.get('/')
    def index():
        return FileResponse(ROOT / 'static/index.html')

    app.mount('/static', StaticFiles(directory=ROOT / 'static'), name='static')
    return app


app = create_app()
