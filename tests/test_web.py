import fakeredis.aioredis
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture
def client(tmp_path):
    settings = Settings(
        _env_file=None, base_url='http://testserver',
        database_path=str(tmp_path / 'users.db'), app_revision='test-revision',
    )
    app = create_app(settings=settings, redis_client=fakeredis.aioredis.FakeRedis())
    with TestClient(app) as test_client:
        yield test_client


def test_sign_in_registration_and_profile_pages(client):
    for path, marker in (
        ('/', 'login-form'),
        ('/login', 'login-form'),
        ('/register', 'register-form'),
        ('/profile', 'profile-details'),
    ):
        response = client.get(path)
        assert response.status_code == 200
        assert f'id="{marker}"' in response.text
        assert '/static/auth.js' in response.text
        assert response.headers['cache-control'] == 'no-store'
        assert "default-src 'self'" in response.headers['content-security-policy']
    assert client.get('/static/auth.js').status_code == 200
    assert client.get('/api/private/me').status_code == 401


def test_provider_routes_are_gone(client):
    for path in ('/auth/google/login', '/auth/github/callback', '/auth/discord/login', '/api/me'):
        assert client.get(path).status_code == 404


def test_readiness(client):
    response = client.get('/health')
    assert response.status_code == 200
    assert response.json()['status'] == 'ok'
    assert response.headers['x-app-revision'] == 'test-revision'
