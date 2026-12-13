"""Atomic, per-project storage of the rendered conversation and unsent draft."""
from contextlib import closing
import logging
import os
from pathlib import Path
import sqlite3


class ChatArchive:
    def __init__(self):
        local = Path(os.environ.get('LOCALAPPDATA') or Path.home())
        self.path = local / 'SatelliteStudioV11' / 'chat' / 'transcripts.sqlite3'
        self.rows = {}
        self.drafts = {}
        self.removed = set()

    def _database(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=.2)
        db.execute('CREATE TABLE IF NOT EXISTS messages (project TEXT, id TEXT, role TEXT, text TEXT, '
                   'PRIMARY KEY(project,id))')
        db.execute('CREATE TABLE IF NOT EXISTS drafts (project TEXT PRIMARY KEY, text TEXT)')
        return db

    def is_empty(self, project):
        try:
            with closing(self._database()) as db:
                row = db.execute("SELECT 1 FROM messages WHERE project=? AND role IN "
                                 "('user','Codex','commentary','activity') LIMIT 1", (project,)).fetchone()
                return row is None
        except (sqlite3.Error, OSError):
            return False

    def load(self, project):
        rows, draft = {}, ''
        try:
            with closing(self._database()) as db:
                for uid, role, text in db.execute(
                        'SELECT id,role,text FROM messages WHERE project=? ORDER BY rowid', (project,)):
                    rows[uid] = (role, text)
                result = db.execute('SELECT text FROM drafts WHERE project=?', (project,)).fetchone()
                if result:
                    draft = result[0]
        except (sqlite3.Error, OSError) as exc:
            logging.warning('Could not load chat history: %s', exc)
        for key, uid in self.removed:
            if key == project:
                rows.pop(uid, None)
        for (key, uid), value in self.rows.items():
            if key == project:
                rows[uid] = value
        return rows, self.drafts.get(project, draft)

    def reconcile(self, project, removed, rows):
        for uid in removed:
            self.removed.add((project, uid))
            self.rows.pop((project, uid), None)
        self.rows.update({(project, uid): value for uid, value in rows.items()})
        return self.save()

    def save(self):
        if not self.rows and not self.drafts and not self.removed:
            return True
        try:
            with closing(self._database()) as db, db:
                db.executemany('DELETE FROM messages WHERE project=? AND id=?', self.removed)
                db.executemany('INSERT INTO messages VALUES (?,?,?,?) ON CONFLICT(project,id) '
                               'DO UPDATE SET role=excluded.role,text=excluded.text',
                               [(key, uid, role, text) for (key, uid), (role, text) in self.rows.items()])
                db.executemany('INSERT INTO drafts VALUES (?,?) ON CONFLICT(project) '
                               'DO UPDATE SET text=excluded.text', self.drafts.items())
        except (sqlite3.Error, OSError) as exc:
            logging.warning('Could not save chat history: %s', exc)
            return False
        self.rows.clear()
        self.drafts.clear()
        self.removed.clear()
        return True
