"""User storage shared by OAuth identities and local password accounts."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path


class AccountExists(Exception):
    """The username or email is already in use."""


class Users:
    def __init__(self, path: str):
        self.path = path

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self):
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('''CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                provider TEXT NOT NULL,
                subject TEXT NOT NULL,
                name TEXT NOT NULL,
                email TEXT,
                email_verified INTEGER,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(provider, subject)
            )''')
            # Additive migration from the previous OAuth assignment; preserve users.
            columns = {row['name'] for row in db.execute('PRAGMA table_info(users)')}
            additions = {
                'username': 'TEXT', 'password_hash': 'TEXT',
                'roles': '''TEXT NOT NULL DEFAULT '["user"]' ''',
                'refresh_hash': 'TEXT', 'refresh_expires': 'INTEGER',
                'reset_hash': 'TEXT', 'reset_expires': 'INTEGER',
                'reset_requested_at': 'INTEGER',
                'token_version': 'INTEGER NOT NULL DEFAULT 0',
            }
            for name, definition in additions.items():
                if name not in columns:
                    db.execute(f'ALTER TABLE users ADD COLUMN {name} {definition}')
            db.execute('CREATE UNIQUE INDEX IF NOT EXISTS users_username ON users(username) WHERE username IS NOT NULL')
            db.execute('CREATE UNIQUE INDEX IF NOT EXISTS users_local_email ON users(email COLLATE NOCASE) WHERE username IS NOT NULL')
            db.execute('CREATE UNIQUE INDEX IF NOT EXISTS users_refresh ON users(refresh_hash) WHERE refresh_hash IS NOT NULL')
            db.execute('CREATE UNIQUE INDEX IF NOT EXISTS users_reset ON users(reset_hash) WHERE reset_hash IS NOT NULL')

    def upsert(self, profile: dict) -> int:
        verified = profile['email_verified']
        with self.connect() as db:
            row = db.execute('''INSERT INTO users(provider, subject, name, email, email_verified)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(provider, subject) DO UPDATE SET
                name=excluded.name, email=excluded.email,
                email_verified=excluded.email_verified, updated_at=CURRENT_TIMESTAMP
                RETURNING id''', (profile['provider'], profile['subject'], profile['name'],
                                  profile['email'], int(bool(verified)) if verified is not None else None)).fetchone()
            return row['id']

    def get(self, user_id: int):
        with self.connect() as db:
            row = db.execute('SELECT * FROM users WHERE id=?', (user_id,)).fetchone()
            return dict(row) if row else None

    def create_local(self, username, name, email, password_hash):
        with self.connect() as db:
            row = db.execute('''INSERT INTO users
                (provider,subject,username,name,email,password_hash)
                VALUES ('local',?,?,?,?,?) ON CONFLICT DO NOTHING RETURNING *''',
                (username, username, name, email, password_hash)).fetchone()
            if row is None:
                raise AccountExists
            return dict(row)

    def by_username(self, username):
        with self.connect() as db:
            row = db.execute('SELECT * FROM users WHERE username=?', (username,)).fetchone()
            return dict(row) if row else None

    def issue_refresh(self, user_id, expected_password_hash, digest, expires):
        # A simultaneous password reset must win over an old password check.
        with self.connect() as db:
            row = db.execute('''UPDATE users SET refresh_hash=?, refresh_expires=?
                WHERE id=? AND password_hash=? RETURNING *''',
                (digest, expires, user_id, expected_password_hash)).fetchone()
            return dict(row) if row else None

    def rotate_refresh(self, old_digest, new_digest, expires, now):
        # A single conditional UPDATE makes concurrent use of one refresh single-use.
        with self.connect() as db:
            row = db.execute('''UPDATE users SET refresh_hash=?, refresh_expires=?
                WHERE refresh_hash=? AND refresh_expires>? AND password_hash IS NOT NULL
                RETURNING *''', (new_digest, expires, old_digest, now)).fetchone()
            return dict(row) if row else None

    def clear_refresh(self, user_id):
        with self.connect() as db:
            db.execute('UPDATE users SET refresh_hash=NULL,refresh_expires=NULL WHERE id=?', (user_id,))

    def issue_reset(self, email, digest, expires, now):
        with self.connect() as db:
            row = db.execute('''UPDATE users SET reset_hash=?, reset_expires=?,reset_requested_at=?
                WHERE email=? COLLATE NOCASE AND password_hash IS NOT NULL
                AND (reset_requested_at IS NULL OR reset_requested_at<=?) RETURNING *''',
                (digest, expires, now, email, now - 60)).fetchone()
            return dict(row) if row else None

    def cancel_reset(self, digest):
        with self.connect() as db:
            db.execute('''UPDATE users SET reset_hash=NULL,reset_expires=NULL,
                reset_requested_at=NULL WHERE reset_hash=?''', (digest,))

    def reset_password(self, digest, password_hash, now):
        # Consume the code, change the password and revoke tokens in ONE transaction.
        with self.connect() as db:
            row = db.execute('''UPDATE users SET password_hash=?,reset_hash=NULL,
                reset_expires=NULL,reset_requested_at=NULL,refresh_hash=NULL,refresh_expires=NULL,
                token_version=token_version+1,updated_at=CURRENT_TIMESTAMP
                WHERE reset_hash=? AND reset_expires>? AND password_hash IS NOT NULL
                RETURNING id''', (password_hash, digest, now)).fetchone()
            return row['id'] if row else None


class PostgresConnection:
    def __init__(self, connection):
        self.connection = connection

    def execute(self, sql, params=()):
        # Storage queries use qmark placeholders and a case-insensitive email comparison.
        sql = sql.replace('email=? COLLATE NOCASE', 'lower(email)=lower(?)')
        return self.connection.execute(sql.replace('?', '%s'), params)


class PostgresUsers(Users):
    def __init__(self, url: str):
        self.url = url

    @contextmanager
    def connect(self):
        import psycopg
        from psycopg.rows import dict_row

        with psycopg.connect(self.url, row_factory=dict_row, connect_timeout=5) as connection:
            yield PostgresConnection(connection)

    def initialize(self):
        with self.connect() as db:
            # Hold the lock until commit so that overlapping deploys serialize schema creation.
            db.execute("SELECT pg_advisory_xact_lock(hashtext('fastapi-auth.users'))")
            db.execute('''CREATE TABLE IF NOT EXISTS users (
                id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                provider TEXT NOT NULL,
                subject TEXT NOT NULL,
                name TEXT NOT NULL,
                email TEXT,
                email_verified INTEGER,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                username TEXT UNIQUE,
                password_hash TEXT,
                roles TEXT NOT NULL DEFAULT '["user"]',
                refresh_hash TEXT UNIQUE,
                refresh_expires BIGINT,
                reset_hash TEXT UNIQUE,
                reset_expires BIGINT,
                reset_requested_at BIGINT,
                token_version INTEGER NOT NULL DEFAULT 0,
                UNIQUE(provider, subject)
            )''')
            db.execute('CREATE UNIQUE INDEX IF NOT EXISTS users_local_email '
                       'ON users(lower(email)) WHERE username IS NOT NULL')
