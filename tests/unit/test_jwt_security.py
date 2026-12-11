import jwt
import pytest

from app.config import Settings
from app.jwt_security import ACCESS_TTL, check_password, create_access, hash_password


def test_access_claims(monkeypatch):
    now = 1_800_000_000
    monkeypatch.setattr('app.jwt_security.time.time', lambda: now)
    settings = Settings(_env_file=None)
    user = {'id': 42, 'name': 'Alice', 'roles': '["user"]', 'token_version': 3}
    token = create_access(user, settings)
    claims = jwt.decode(token, settings.jwt_secret, algorithms=['HS256'],
                        audience=settings.jwt_audience, issuer=settings.jwt_issuer,
                        options={'verify_exp': False, 'verify_iat': False})
    assert claims['sub'] == '42'
    assert claims['iat'] == now
    assert claims['exp'] == now + ACCESS_TTL
    assert claims['type'] == 'access'
    assert claims['roles'] == ['user']
    assert claims['ver'] == 3


def test_password_hash_round_trip():
    password = 'Test-password-123!'
    hashed = hash_password(password)
    assert hashed != password
    assert check_password(password, hashed)
    assert not check_password('wrong', hashed)
    assert not check_password(password, None)


def test_reject_invalid_database_scheme():
    with pytest.raises(ValueError, match='DATABASE_URL'):
        Settings(_env_file=None, database_url='mysql://localhost/users')
