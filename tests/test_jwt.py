import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import bcrypt
import fakeredis.aioredis
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import Request
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import Users
from app.jwt_security import ACCESS_TTL, REFRESH_TTL, RESET_TTL, digest
from app.main import create_app

PASSWORD = 'Correct-password-123!'
NEW_PASSWORD = 'Changed-password-456!'


class Mailbox:
    def __init__(self):
        self.messages = []

    def send(self, recipient, code):
        self.messages.append((recipient, code))


@pytest.fixture
def api(tmp_path):
    settings = Settings(_env_file=None, base_url='http://testserver',
                        database_path=str(tmp_path / 'users.db'))
    mailbox = Mailbox()
    app = create_app(settings, fakeredis.aioredis.FakeRedis(), mailbox)
    with TestClient(app, follow_redirects=False) as client:
        yield client, app, mailbox


def register(client, username='alice', email='alice@example.com', **extra):
    return client.post('/api/auth/register', json={
        'username': username, 'name': 'Alice', 'email': email,
        'password': PASSWORD, **extra})


def login(client, password=PASSWORD):
    return client.post('/api/auth/login', json={'username': 'alice', 'password': password})


def auth(token):
    return {'Authorization': 'Bearer ' + token}


def registered(api):
    client, app, mailbox = api
    response = register(client)
    assert response.status_code == 201
    return client, app, mailbox


def logged_in(api):
    client, app, mailbox = registered(api)
    response = login(client)
    assert response.status_code == 200
    return client, app, mailbox, response.json()


def reset_request(client, email='alice@example.com'):
    return client.post('/api/auth/password/reset/request', json={'email': email})


def reset_confirm(client, code, password=NEW_PASSWORD):
    return client.post('/api/auth/password/reset/confirm', json={'code': code, 'new_password': password})


def assert_no_secrets(value):
    text = json.dumps(value)
    for field in ('password_hash', 'refresh_hash', 'refresh_expires', 'reset_hash', 'reset_expires',
                  'reset_requested_at', 'token_version'):
        assert field not in text
    assert PASSWORD not in text


def test_registration_hash_and_no_automatic_login(api):
    client, app, _ = registered(api)
    user = app.state.users.by_username('alice')
    assert bcrypt.checkpw(PASSWORD.encode(), user['password_hash'].encode())
    assert user['password_hash'] != PASSWORD
    assert user['refresh_hash'] is None
    response = client.get('/api/private/me')
    assert response.status_code == 401
    assert response.json()['detail']['code'] == 'TOKEN_MISSING'
    response = client.post('/api/auth/register', json={'username':'bob','name':'Bob',
        'email':'bob@example.com','password':PASSWORD})
    assert_no_secrets(response.json())
    assert 'access_token' not in response.json()


def test_pair_payload_and_only_refresh_hash_stored(api):
    client, app, _, pair = logged_in(api)
    claims = jwt.decode(pair['access_token'], app.state.settings.jwt_secret,
        algorithms=['HS256'], audience=app.state.settings.jwt_audience,
        issuer=app.state.settings.jwt_issuer)
    assert jwt.get_unverified_header(pair['access_token'])['alg'] == 'HS256'
    assert claims['name'] == 'Alice' and claims['roles'] == ['user']
    assert claims['type'] == 'access'
    assert claims['exp'] - claims['iat'] == 900
    assert 'password' not in claims and 'refresh_token' not in claims
    user = app.state.users.by_username('alice')
    assert user['refresh_hash'] == digest(pair['refresh_token'])
    assert user['refresh_hash'] != pair['refresh_token']
    assert len(pair['refresh_token']) == 43
    assert REFRESH_TTL - 3 <= user['refresh_expires'] - time.time() <= REFRESH_TTL
    response = client.get('/api/private/me', headers=auth(pair['access_token']))
    assert response.status_code == 200
    assert response.json()['username'] == 'alice'
    assert_no_secrets(response.json())
    assert client.get('/api/private/data', headers=auth(pair['access_token'])).json()['protected']
    # OAuth cookie auth does not accidentally satisfy Bearer JWT auth or vice versa.
    assert client.get('/good', headers=auth(pair['access_token'])).status_code == 401


@pytest.mark.parametrize('username,email', [('alice', 'other@example.com'), ('bob', 'ALICE@example.com')])
def test_unique_username_and_email(api, username, email):
    client, _, _ = registered(api)
    assert register(client, username=username, email=email).status_code == 409


@pytest.mark.parametrize('extra', [
    {'password':'short'}, {'password':'я' * 37}, {'password':'abc\x00defgh'},
    {'name':'   '}, {'roles':['admin']}, {'username':'bad user'}, {'email':'invalid'},
])
def test_registration_input_and_no_echo_of_password(api, extra):
    client, _, _ = api
    response = register(client, **extra)
    assert response.status_code == 422
    assert PASSWORD not in response.text
    assert all('input' not in error for error in response.json()['detail'])


@pytest.mark.parametrize('username', ['alice', 'unknown'])
def test_login_failures_are_same(api, username):
    client, _, _ = registered(api)
    response = client.post('/api/auth/login', json={'username': username, 'password':'wrong'})
    assert response.status_code == 401
    assert response.json()['detail']['code'] == 'INVALID_CREDENTIALS'


def test_refresh_rotation_and_login_replace_previous(api):
    client, _, _, pair1 = logged_in(api)
    rotated = client.post('/api/auth/refresh', json={'refresh_token': pair1['refresh_token']})
    assert rotated.status_code == 200
    pair2 = rotated.json()
    assert pair2['refresh_token'] != pair1['refresh_token']
    assert pair2['access_token'] != pair1['access_token']
    assert client.post('/api/auth/refresh', json={'refresh_token': pair1['refresh_token']}).status_code == 401
    assert client.get('/api/private/me', headers=auth(pair2['access_token'])).status_code == 200
    pair3 = login(client).json()
    assert client.post('/api/auth/refresh', json={'refresh_token': pair2['refresh_token']}).status_code == 401
    assert client.post('/api/auth/refresh', json={'refresh_token': pair3['refresh_token']}).status_code == 200


def test_refresh_expired_and_wrong(api):
    client, app, _, pair = logged_in(api)
    with app.state.users.connect() as db:
        db.execute('UPDATE users SET refresh_expires=?', (int(time.time())-1,))
    for value in (pair['refresh_token'], 'x'*43):
        response = client.post('/api/auth/refresh', json={'refresh_token':value})
        assert response.status_code == 401
        assert response.json()['detail']['code'] == 'REFRESH_INVALID'


def test_refresh_race_only_one_winner(api):
    client, app, _, tokens = logged_in(api)
    old = digest(tokens['refresh_token'])
    def rotate(index):
        return app.state.users.rotate_refresh(old, digest(str(index)), int(time.time())+REFRESH_TTL, int(time.time()))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(rotate, [1,2]))
    assert sum(value is not None for value in results) == 1


def test_logout_removes_refresh_keeps_short_lived_access(api):
    client, app, _, tokens = logged_in(api)
    response = client.post('/api/private/logout', headers=auth(tokens['access_token']))
    assert response.status_code == 204 and not response.content
    assert app.state.users.by_username('alice')['refresh_hash'] is None
    assert client.post('/api/auth/refresh', json={'refresh_token': tokens['refresh_token']}).status_code == 401
    assert client.get('/api/private/me', headers=auth(tokens['access_token'])).status_code == 200
    assert client.post('/api/private/logout').status_code == 401


@pytest.mark.parametrize('mode', [
    'expired','none','hs384','rs256','bad_signature','wrong_type','missing_exp',
    'wrong_issuer','wrong_audience','bad_roles','bad_version','bad_ttl','huge_subject',
])
def test_middleware_rejects_invalid_jwt(api, mode):
    client, app, _, tokens = logged_in(api)
    settings = app.state.settings
    claims = jwt.decode(tokens['access_token'], settings.jwt_secret,
        algorithms=['HS256'], audience=settings.jwt_audience)
    algorithm = 'HS256'
    secret = settings.jwt_secret
    if mode == 'expired':
        claims.update(iat=int(time.time())-1800,exp=int(time.time())-900)
    elif mode == 'none':
        algorithm, secret = 'none', None
    elif mode == 'hs384':
        algorithm = 'HS384'
    elif mode == 'rs256':
        algorithm = 'RS256'
        secret = rsa.generate_private_key(public_exponent=65537,key_size=2048)
    elif mode == 'bad_signature':
        secret = 'different-secret-longer-than-thirty-two-bytes'
    elif mode == 'wrong_type':
        claims['type'] = 'refresh'
    elif mode == 'missing_exp':
        del claims['exp']
    elif mode == 'wrong_issuer':
        claims['iss'] = 'another-app'
    elif mode == 'wrong_audience':
        claims['aud'] = 'another-api'
    elif mode == 'bad_roles':
        claims['roles'] = 'admin'
    elif mode == 'bad_version':
        claims['ver'] = 99
    elif mode == 'bad_ttl':
        claims['exp'] += 3600
    elif mode == 'huge_subject':
        claims['sub'] = '9' * 100
    token = jwt.encode(claims, secret, algorithm=algorithm)
    response = client.get('/api/private/me', headers=auth(token))
    assert response.status_code == 401
    code = response.json()['detail']['code']
    assert code == ('TOKEN_EXPIRED' if mode == 'expired' else 'TOKEN_REVOKED' if mode == 'bad_version' else 'TOKEN_INVALID')


def test_middleware_protects_new_routes_and_rejects_refresh_as_bearer(api):
    client, app, _, tokens = logged_in(api)
    @app.get('/api/private/new-route')
    async def new_route(request: Request):
        return {'id':request.state.jwt_user['id']}
    assert client.get('/api/private/new-route').status_code == 401
    assert client.get('/api/private/new-route', headers=auth(tokens['access_token'])).status_code == 200
    assert client.get('/api/private/me', headers=auth(tokens['refresh_token'])).status_code == 401


def test_reset_complete_one_use_and_revocation(api):
    client, app, mailbox, tokens = logged_in(api)
    response = reset_request(client)
    assert response.status_code == 202 and len(mailbox.messages) == 1
    recipient, code = mailbox.messages[0]
    assert recipient == 'alice@example.com'
    assert code not in response.text
    user = app.state.users.by_username('alice')
    assert user['reset_hash'] == digest(code) and user['reset_hash'] != code
    assert RESET_TTL-3 <= user['reset_expires']-time.time() <= RESET_TTL
    assert reset_confirm(client, code).status_code == 200
    assert reset_confirm(client, code).status_code == 401
    assert login(client).status_code == 401
    assert login(client, NEW_PASSWORD).status_code == 200
    user = app.state.users.by_username('alice')
    assert user['reset_hash'] is None
    assert bcrypt.checkpw(NEW_PASSWORD.encode(), user['password_hash'].encode())
    assert client.post('/api/auth/refresh', json={'refresh_token':tokens['refresh_token']}).status_code == 401
    rejected = client.get('/api/private/me', headers=auth(tokens['access_token']))
    assert rejected.status_code == 401 and rejected.json()['detail']['code'] == 'TOKEN_REVOKED'


def test_reset_expired_or_wrong_does_not_change_password(api):
    client, app, mailbox = registered(api)
    reset_request(client)
    code = mailbox.messages[0][1]
    with app.state.users.connect() as db:
        db.execute('UPDATE users SET reset_expires=?', (int(time.time())-1,))
    assert reset_confirm(client, code).status_code == 401
    assert reset_confirm(client, 'x'*43).status_code == 401
    assert login(client).status_code == 200


def test_reset_uniform_response_and_cooldown(api):
    client, _, mailbox = registered(api)
    unknown = reset_request(client, 'unknown@example.com')
    assert not mailbox.messages
    known = reset_request(client)
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    assert len(mailbox.messages) == 1
    assert reset_request(client).status_code == 202
    assert len(mailbox.messages) == 1


def test_new_reset_replaces_previous(api):
    client, app, mailbox = registered(api)
    reset_request(client)
    old_code = mailbox.messages[-1][1]
    with app.state.users.connect() as db:
        db.execute('UPDATE users SET reset_requested_at=0')
    reset_request(client)
    new_code = mailbox.messages[-1][1]
    assert old_code != new_code
    assert reset_confirm(client, old_code).status_code == 401
    assert reset_confirm(client, new_code).status_code == 200


def test_reset_race_only_one_winner(api):
    client, app, mailbox = registered(api)
    reset_request(client)
    hashed_code = digest(mailbox.messages[0][1])
    def consume(index):
        return app.state.users.reset_password(hashed_code, 'test-hash-'+str(index), int(time.time()))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(consume, [1,2]))
    assert sum(value is not None for value in results) == 1


def test_reset_failed_smtp_does_not_leak_or_leave_valid_code(api):
    client, app, mailbox = registered(api)
    with patch.object(mailbox, 'send', side_effect=RuntimeError('SMTP unavailable')):
        assert reset_request(client).status_code == 202
    assert app.state.users.by_username('alice')['reset_hash'] is None


def test_reset_ip_rate_limit(api):
    client, _, _ = api
    for _ in range(10):
        assert reset_request(client, 'unknown@example.com').status_code == 202
    assert reset_request(client, 'unknown@example.com').status_code == 429


def test_additive_migration_preserves_oauth_users(tmp_path):
    path = str(tmp_path/'old.db')
    with sqlite3.connect(path) as db:
        db.execute('''CREATE TABLE users(id INTEGER PRIMARY KEY,provider TEXT NOT NULL,
            subject TEXT NOT NULL,name TEXT NOT NULL,email TEXT,email_verified INTEGER,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,UNIQUE(provider,subject))''')
        db.execute("INSERT INTO users(provider,subject,name) VALUES ('discord','123','Existing User')")
    users = Users(path)
    users.initialize()
    users.initialize()
    user = users.get(1)
    assert user['name'] == 'Existing User' and user['roles'] == '["user"]'
    assert user['password_hash'] is None


@pytest.mark.parametrize('secret', ['', 'short', 'replace-with-generated-secret'])
def test_weak_secret_configuration_rejected(secret):
    with pytest.raises(ValueError):
        Settings(_env_file=None, jwt_secret=secret)


def test_reset_blocks_login_that_checked_old_password(api):
    client, app, mailbox = registered(api)
    old_user = app.state.users.by_username('alice')
    reset_request(client)
    assert reset_confirm(client, mailbox.messages[0][1]).status_code == 200
    result = app.state.users.issue_refresh(old_user['id'], old_user['password_hash'],
        digest('hypothetical-refresh'), int(time.time())+REFRESH_TTL)
    assert result is None
    assert app.state.users.by_username('alice')['refresh_hash'] is None


def test_openapi_declares_bearer_for_middleware_protected_routes(api):
    client, _, _ = api
    schema = client.get('/openapi.json').json()
    assert schema['paths']['/api/private/me']['get']['security'] == [{'BearerAuth': []}]
    assert 'security' not in schema['paths']['/api/auth/register']['post']
