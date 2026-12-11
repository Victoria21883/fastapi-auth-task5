import base64
import hashlib
import json
import re
import time
from urllib.parse import parse_qs, urlencode, urlsplit

import fakeredis.aioredis
import httpx
import pytest
import respx
from fastapi import Request
from fastapi.testclient import TestClient
from joserfc import jwt
from joserfc.jwk import RSAKey
from redis.exceptions import ConnectionError

from app.config import Settings
from app.main import create_app
from app.sessions import COOKIE, key


@pytest.fixture
def setup(tmp_path):
    settings = Settings(_env_file=None, base_url='http://testserver',
                        database_path=str(tmp_path / 'users.db'),
                        google_client_id='google-id', google_client_secret='google-secret',
                        github_client_id='github-id', github_client_secret='github-secret',
                        discord_client_id='discord-id', discord_client_secret='discord-secret')
    redis = fakeredis.aioredis.FakeRedis()
    app = create_app(settings, redis)
    with TestClient(app, follow_redirects=False) as client:
        yield client, app


def start(client, provider):
    response = client.get(f'/auth/{provider}/login')
    assert response.status_code == 302
    params = parse_qs(urlsplit(response.headers['location']).query)
    assert params['redirect_uri'] == [f'http://testserver/auth/{provider}/callback']
    assert params['code_challenge_method'] == ['S256']
    return params


def complete(client, provider, params, **extra):
    query = {'code': 'test-code', 'state': params['state'][0]}
    if provider == 'discord':
        query['iss'] = 'https://discord.com'
    query.update(extra)
    return client.get(f'/auth/{provider}/callback?' + urlencode(query))


def mock_provider(router, provider, params, *, google_changes=None, bad_signature=False):
    tokens = {
        'github': 'https://github.com/login/oauth/access_token',
        'discord': 'https://discord.com/api/oauth2/token',
        'google': 'https://oauth2.googleapis.com/token',
    }
    token = {'access_token': 'secret-access-token', 'token_type': 'Bearer', 'expires_in': 3600}
    if provider == 'google':
        signing = router.signing_key
        claims = {'iss': 'https://accounts.google.com', 'aud': 'google-id', 'sub': '42',
                  'iat': int(time.time()), 'exp': int(time.time()) + 600,
                  'nonce': params['nonce'][0], 'name': 'Test User',
                  'email': 'same@example.com', 'email_verified': True}
        claims.update(google_changes or {})
        token['id_token'] = jwt.encode({'alg': 'RS256', 'kid': 'test-key'}, claims, signing)
        public = RSAKey.generate_key(2048, parameters={'kid': 'test-key'}) if bad_signature else signing
        router.get('https://www.googleapis.com/oauth2/v3/certs').respond(json={'keys': [public.as_dict(private=False)]})
    def exchange(request):
        body = parse_qs(request.content.decode())
        assert request.headers['content-type'].startswith('application/x-www-form-urlencoded')
        assert body['code'] == ['test-code']
        verifier = body['code_verifier'][0]
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
        assert challenge == params['code_challenge'][0]
        assert body['redirect_uri'] == [f'http://testserver/auth/{provider}/callback']
        return httpx.Response(200, json=token)
    route = router.post(tokens[provider]).mock(side_effect=exchange)
    if provider == 'github':
        router.get('https://api.github.com/user').respond(json={'id': 42, 'login': 'tester', 'name': 'Test User'})
        router.get('https://api.github.com/user/emails').respond(json=[{'email': 'same@example.com', 'primary': True, 'verified': True}])
    elif provider == 'discord':
        router.get('https://discord.com/api/v10/users/@me').respond(json={'id': '42', 'username': 'tester', 'global_name': 'Test User', 'email': 'same@example.com', 'verified': True})
    return route


@pytest.fixture
def network():
    with respx.mock(assert_all_called=False) as router:
        router.signing_key = RSAKey.generate_key(2048, parameters={'kid': 'test-key'})
        router.get('https://accounts.google.com/.well-known/openid-configuration').respond(json={
            'issuer': 'https://accounts.google.com',
            'authorization_endpoint': 'https://accounts.google.com/o/oauth2/v2/auth',
            'token_endpoint': 'https://oauth2.googleapis.com/token',
            'jwks_uri': 'https://www.googleapis.com/oauth2/v3/certs',
            'id_token_signing_alg_values_supported': ['RS256'],
        })
        yield router


@pytest.mark.parametrize('provider', ['google', 'github', 'discord'])
def test_full_login_logout(setup, network, provider):
    client, app = setup
    assert client.get('/good').status_code == 401
    assert client.get('/api/me').status_code == 401
    params = start(client, provider)
    before = client.cookies[COOKIE]
    assert len(before) == 43
    token_route = mock_provider(network, provider, params)
    response = complete(client, provider, params)
    assert response.status_code == 303
    assert response.headers['location'] == '/good'
    after = client.cookies[COOKIE]
    assert before != after
    profile = client.get('/api/me').json()
    assert profile['provider'] == provider and profile['subject'] == '42'
    assert profile['email'] == 'same@example.com'
    page = client.get('/good')
    assert page.status_code == 200 and 'Test User' in page.text
    assert 'secret-access-token' not in page.text
    csrf = re.search(r'name="csrf" value="([^"]+)"', page.text)[1]
    # GET logout only confirms; it does not mutate the session.
    assert client.get('/logout').status_code == 200
    assert client.get('/api/me').status_code == 200
    assert client.post('/logout', data={'csrf': 'bad'}).status_code == 403
    assert client.post('/logout', data={'csrf': csrf}).status_code == 303
    assert client.get('/api/me').status_code == 401
    # A stolen old cookie no longer works after rotation or logout.
    for sid in (before, after):
        client.cookies.set(COOKIE, sid)
        assert client.get('/api/me').status_code == 401
    client.cookies.clear()
    assert complete(client, provider, params).headers['location'] == '/failed'
    assert token_route.call_count == 1
    # Repeat login updates the same record, rather than creating a duplicate.
    params2 = start(client, provider)
    mock_provider(network, provider, params2)
    assert complete(client, provider, params2).headers['location'] == '/good'
    assert client.get('/api/me').json()['id'] == profile['id']


@pytest.mark.parametrize('provider', ['google', 'github', 'discord'])
@pytest.mark.parametrize('mode', ['wrong_state', 'cancel', 'no_cookie'])
def test_reject_bad_callback(setup, network, provider, mode):
    client, _ = setup
    params = start(client, provider)
    if mode == 'no_cookie':
        client.cookies.clear()
    extra = {'state': 'forged'} if mode == 'wrong_state' else {'error': 'access_denied'} if mode == 'cancel' else {}
    response = complete(client, provider, params, **extra)
    assert response.headers['location'] == '/failed'
    assert client.get('/api/me').status_code == 401
    assert not any(call.request.method == 'POST' for call in network.calls)


@pytest.mark.parametrize('changes', [
    {'nonce': 'wrong'}, {'aud': 'wrong'}, {'iss': 'https://evil.example'},
    {'exp': int(time.time()) - 600}, {'sub': ''},
])
def test_google_rejects_invalid_claims(setup, network, changes):
    client, _ = setup
    params = start(client, 'google')
    mock_provider(network, 'google', params, google_changes=changes)
    assert complete(client, 'google', params).headers['location'] == '/failed'
    assert client.get('/api/me').status_code == 401


def test_google_rejects_signature(setup, network):
    client, _ = setup
    params = start(client, 'google')
    mock_provider(network, 'google', params, bad_signature=True)
    assert complete(client, 'google', params).headers['location'] == '/failed'


@pytest.mark.parametrize('issuer', ['', 'https://evil.example'])
def test_discord_checks_issuer(setup, network, issuer):
    client, _ = setup
    params = start(client, 'discord')
    assert complete(client, 'discord', params, iss=issuer).headers['location'] == '/failed'
    assert not any(call.request.method == 'POST' for call in network.calls)


def test_providers_do_not_merge_by_email(setup, network):
    client, _ = setup
    ids = []
    for provider in ('github', 'discord'):
        params = start(client, provider)
        mock_provider(network, provider, params)
        complete(client, provider, params)
        ids.append(client.get('/api/me').json()['id'])
    assert len(set(ids)) == 2


def test_private_or_missing_email_is_optional(setup, network):
    client, _ = setup
    params = start(client, 'github')
    mock_provider(network, 'github', params)
    network.get('https://api.github.com/user/emails').respond(json=[])
    complete(client, 'github', params)
    assert client.get('/api/me').json()['email'] is None


def test_profile_html_escaped(setup, network):
    client, _ = setup
    params = start(client, 'github')
    mock_provider(network, 'github', params)
    network.get('https://api.github.com/user').respond(json={'id': 42, 'name': '<script>alert(1)</script>'})
    complete(client, 'github', params)
    page = client.get('/good')
    assert '<script>' not in page.text
    assert '&lt;script&gt;' in page.text


def test_provider_failure(setup, network):
    client, _ = setup
    params = start(client, 'github')
    network.post('https://github.com/login/oauth/access_token').respond(500)
    assert complete(client, 'github', params).headers['location'] == '/failed'


def test_health_templates_and_headers(setup):
    client, _ = setup
    health = client.get('/health')
    assert health.status_code == 200
    assert health.json()['status'] == 'ok'
    page = client.get('/')
    assert page.status_code == 200 and 'Discord' in page.text
    assert page.headers['cache-control'] == 'no-store'
    assert page.headers['referrer-policy'] == 'no-referrer'
    assert client.get('/static/style.css').status_code == 200
    assert client.get('/auth/nope/login').status_code == 404
    assert client.get('/failed').status_code == 400
    assert client.get('/', headers={'Host': 'evil.example'}).status_code == 400


def test_disabled_provider(tmp_path):
    settings = Settings(_env_file=None, base_url='http://testserver', database_path=str(tmp_path / 'users.db'))
    with TestClient(create_app(settings, fakeredis.aioredis.FakeRedis())) as client:
        assert client.get('/auth/github/login').status_code == 503
        assert 'Не настроен' in client.get('/').text


def test_redis_failure_fails_closed(setup, monkeypatch):
    client, app = setup
    async def unavailable(*args, **kwargs):
        raise ConnectionError('down')
    monkeypatch.setattr(app.state.redis, 'get', unavailable)
    client.cookies.set(COOKIE, 'a' * 43)
    assert client.get('/api/me').status_code == 503


@pytest.mark.parametrize('kwargs', [
    {'base_url': 'https://example.com', 'cookie_secure': False},
    {'base_url': 'http://example.com'}, {'base_url': 'http://localhost:8000/path'},
    {'github_client_id': 'only-id'}, {'session_ttl': 0},
])
def test_config_validation(kwargs):
    with pytest.raises(ValueError):
        Settings(_env_file=None, **kwargs)


def test_expired_state_rejected(setup, network):
    client, app = setup
    params = start(client, 'github')
    redis = app.state.redis
    session_key = key(client.cookies[COOKIE])
    data = json.loads(client.portal.call(redis.get, session_key))
    data[f"_state_github_{params['state'][0]}"]['exp'] = time.time() - 1
    client.portal.call(redis.set, session_key, json.dumps(data))
    assert complete(client, 'github', params).headers['location'] == '/failed'
    assert not any(call.request.method == 'POST' for call in network.calls)


def test_no_tokens_persisted_and_ttl(setup, network):
    client, app = setup
    params = start(client, 'discord')
    mock_provider(network, 'discord', params)
    response = complete(client, 'discord', params)
    session_key = key(client.cookies[COOKIE])
    data = json.loads(client.portal.call(app.state.redis.get, session_key))
    assert set(data) == {'user_id', 'csrf'}
    assert 3590 <= client.portal.call(app.state.redis.ttl, session_key) <= 3600
    cookie = response.headers['set-cookie']
    assert 'HttpOnly' in cookie and 'SameSite=lax' in cookie
    assert 'secret-access-token' not in json.dumps(data)
    # Simulate server expiration, keeping the browser cookie.
    client.portal.call(app.state.redis.delete, session_key)
    assert client.get('/api/me').status_code == 401


def test_google_discovery_failure(setup, network):
    client, _ = setup
    network.get('https://accounts.google.com/.well-known/openid-configuration').respond(503)
    assert client.get('/auth/google/login').headers['location'] == '/failed'


def test_concurrent_revocation_cannot_resurrect_session(setup, network):
    client, app = setup
    params = start(client, 'github')
    mock_provider(network, 'github', params)
    complete(client, 'github', params)
    sid = client.cookies[COOKIE]
    # Revoke while a second request is about to save a mutation.
    @app.get('/test-race')
    async def race(request: Request):
        await app.state.redis.delete(key(sid))
        request.session['changed'] = True
        return {'ok': True}
    assert client.get('/test-race').status_code == 409
    assert client.portal.call(app.state.redis.get, key(sid)) is None
    assert client.get('/api/me').status_code == 401
