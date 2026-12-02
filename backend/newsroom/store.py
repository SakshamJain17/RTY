"""Transactional SQLite persistence. Source versions and audit events are immutable."""
import hashlib
import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


def now():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')


def ident():
    return uuid.uuid4().hex[:16]


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


class Store:
    def __init__(self, path):
        self.path = str(path)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        with self.db() as db:
            db.executescript('''
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS stories (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, objective TEXT NOT NULL,
                    created_at TEXT NOT NULL, demo INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS sources (
                    id TEXT PRIMARY KEY, story_id TEXT NOT NULL REFERENCES stories(id),
                    url TEXT NOT NULL, title TEXT NOT NULL, publisher TEXT NOT NULL,
                    published_at TEXT, captured_at TEXT NOT NULL, content TEXT NOT NULL,
                    content_hash TEXT NOT NULL, revision INTEGER NOT NULL,
                    upstream_url TEXT, primary_source INTEGER NOT NULL DEFAULT 0,
                    processed INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(story_id,url,revision));
                CREATE TABLE IF NOT EXISTS assertions (
                    id TEXT PRIMARY KEY, story_id TEXT NOT NULL REFERENCES stories(id),
                    source_id TEXT NOT NULL REFERENCES sources(id), claim_key TEXT NOT NULL,
                    label TEXT NOT NULL, value TEXT NOT NULL, quote TEXT NOT NULL,
                    start INTEGER NOT NULL, end INTEGER NOT NULL,
                    UNIQUE(source_id,claim_key,value));
                CREATE TABLE IF NOT EXISTS questions (
                    id TEXT PRIMARY KEY, story_id TEXT NOT NULL REFERENCES stories(id),
                    question TEXT NOT NULL, created_at TEXT NOT NULL,
                    UNIQUE(story_id,question));
                CREATE TABLE IF NOT EXISTS revisions (
                    id TEXT PRIMARY KEY, story_id TEXT NOT NULL REFERENCES stories(id),
                    created_at TEXT NOT NULL, body TEXT NOT NULL, input_fingerprint TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, story_id TEXT NOT NULL REFERENCES stories(id),
                    status TEXT NOT NULL, config TEXT NOT NULL, checkpoint TEXT NOT NULL,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, error TEXT);
                CREATE TABLE IF NOT EXISTS events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, story_id TEXT NOT NULL,
                    job_id TEXT, kind TEXT NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL,
                    prev_hash TEXT NOT NULL, event_hash TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS approvals (
                    revision_id TEXT PRIMARY KEY REFERENCES revisions(id), editor TEXT NOT NULL,
                    created_at TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS sources_story ON sources(story_id,captured_at);
                CREATE INDEX IF NOT EXISTS assertions_story ON assertions(story_id,claim_key);
                CREATE INDEX IF NOT EXISTS events_story ON events(story_id,seq);
            ''')

    @contextmanager
    def db(self):
        # Short transactions only; no network or model call holds a DB lock.
        with self.lock:
            db = sqlite3.connect(self.path, timeout=10)
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys=ON')
            try:
                yield db
                db.commit()
            except Exception:
                db.rollback()
                raise
            finally:
                db.close()

    def rows(self, sql, args=()):
        with self.db() as db:
            return [dict(row) for row in db.execute(sql, args)]

    def one(self, sql, args=()):
        rows = self.rows(sql, args)
        return rows[0] if rows else None

    def story(self, story_id):
        row = self.one('SELECT * FROM stories WHERE id=?', (story_id,))
        if not row:
            raise KeyError('Story not found')
        return row

    def create_story(self, title, objective, demo=False):
        story_id = ident()
        with self.db() as db:
            db.execute('INSERT INTO stories VALUES (?,?,?,?,?)',
                       (story_id, title, objective, now(), int(demo)))
        self.event(story_id, 'story.created', {'title': title})
        return self.story(story_id)

    def event(self, story_id, kind, payload, job_id=None):
        with self.db() as db:
            last = db.execute('SELECT event_hash FROM events WHERE story_id=? ORDER BY seq DESC LIMIT 1',
                              (story_id,)).fetchone()
            prev = last[0] if last else ''
            at = now()
            encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False)
            h = digest(json.dumps([prev, story_id, job_id, kind, encoded, at], ensure_ascii=False))
            db.execute('INSERT INTO events(story_id,job_id,kind,payload,created_at,prev_hash,event_hash) '
                       'VALUES (?,?,?,?,?,?,?)', (story_id, job_id, kind, encoded, at, prev, h))

    def add_source(self, story_id, url, title, publisher, content, published_at=None,
                   upstream_url=None, primary_source=False):
        self.story(story_id)
        h = digest(content)
        with self.db() as db:
            last = db.execute('SELECT * FROM sources WHERE story_id=? AND url=? ORDER BY revision DESC LIMIT 1',
                              (story_id, url)).fetchone()
            if last and last['content_hash'] == h:
                return dict(last), False
            revision = last['revision'] + 1 if last else 1
            row = dict(id=ident(), story_id=story_id, url=url, title=title, publisher=publisher,
                       published_at=published_at, captured_at=now(), content=content, content_hash=h,
                       revision=revision, upstream_url=upstream_url,
                       primary_source=int(primary_source), processed=0)
            columns = ','.join(row)
            db.execute(f"INSERT INTO sources ({columns}) VALUES ({','.join('?' for _ in row)})", tuple(row.values()))
        self.event(story_id, 'source.updated' if last else 'source.added',
                   {'source_id': row['id'], 'url': url, 'revision': revision,
                    'previous_source_id': last['id'] if last else None,
                    'content_hash': h})
        return row, True

    def latest_sources(self, story_id):
        return self.rows('''SELECT s.* FROM sources s WHERE story_id=? AND revision=(
            SELECT MAX(revision) FROM sources n WHERE n.story_id=s.story_id AND n.url=s.url)
            ORDER BY captured_at''', (story_id,))

    def active_job(self, story_id):
        return self.one("SELECT * FROM jobs WHERE story_id=? AND status IN ('queued','running','paused') "
                        'ORDER BY created_at DESC LIMIT 1', (story_id,))

    def create_job(self, story_id, config):
        self.story(story_id)
        with self.db() as db:
            active = db.execute("SELECT id FROM jobs WHERE story_id=? AND status IN ('queued','running','paused')",
                                (story_id,)).fetchone()
            if active:
                raise ValueError('This story already has an active job; resume or cancel it first.')
            job_id = ident()
            checkpoint = dict(model_calls=0, tool_calls=0, tokens=0, failures=[], searched=[],
                              candidates=[], fetched=[], attempted_sources=[], elapsed_seconds=0)
            db.execute('INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?)',
                       (job_id, story_id, 'queued', json.dumps(config), json.dumps(checkpoint), now(), now(), None))
        self.event(story_id, 'job.queued', config, job_id)
        return self.one('SELECT * FROM jobs WHERE id=?', (job_id,))

    def update_job(self, job_id, **fields):
        if set(fields) - {'status', 'checkpoint', 'error'}:
            raise ValueError('Invalid job update')
        fields['updated_at'] = now()
        with self.db() as db:
            db.execute('UPDATE jobs SET ' + ','.join(f'{key}=?' for key in fields) + ' WHERE id=?',
                       (*fields.values(), job_id))

    def verify_audit(self, story_id):
        prev = ''
        events = self.rows('SELECT * FROM events WHERE story_id=? ORDER BY seq', (story_id,))
        for event in events:
            expected = digest(json.dumps([prev, story_id, event['job_id'], event['kind'],
                                          event['payload'], event['created_at']], ensure_ascii=False))
            if event['prev_hash'] != prev or event['event_hash'] != expected:
                return {'valid': False, 'failed_seq': event['seq']}
            prev = event['event_hash']
        return {'valid': True, 'events': len(events), 'head': prev,
                'note': 'Local hash chain, not externally anchored or tamper-proof.'}
