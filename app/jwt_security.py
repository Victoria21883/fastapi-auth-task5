"""Strict HS256 access JWTs. Refresh/reset values are opaque random strings."""
import hashlib
import json
import secrets
import time

import bcrypt
import jwt
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

ACCESS_TTL = 15 * 60
REFRESH_TTL = 7 * 24 * 60 * 60
RESET_TTL = 10 * 60
# Valid bcrypt digest to do equivalent work for an unknown username.
DUMMY_HASH = bcrypt.hashpw(b'not-a-real-password', bcrypt.gensalt(rounds=12))


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def random_token() -> str:
    return secrets.token_urlsafe(32)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12)).decode()


def check_password(password: str, password_hash: str | None) -> bool:
    actual = password_hash.encode() if password_hash else DUMMY_HASH
    valid = bcrypt.checkpw(password.encode(), actual)
    return valid and password_hash is not None


def public_user(user: dict) -> dict:
    # Explicit allowlist: adding DB columns must never leak hashes via an API.
    result = {name: user.get(name) for name in
              ('id', 'provider', 'subject', 'username', 'name', 'email',
               'email_verified', 'created_at', 'updated_at')}
    result['roles'] = json.loads(user['roles'])
    return result


def create_access(user: dict, settings) -> str:
    now = int(time.time())
    return jwt.encode({
        'sub': str(user['id']), 'name': user['name'],
        'roles': json.loads(user['roles']), 'type': 'access',
        'iat': now, 'exp': now + ACCESS_TTL,
        'iss': settings.jwt_issuer, 'aud': settings.jwt_audience,
        'jti': secrets.token_hex(16), 'ver': user['token_version'],
    }, settings.jwt_secret, algorithm='HS256')


def pair(user, refresh, settings):
    return {'access_token': create_access(user, settings), 'refresh_token': refresh,
            'token_type': 'bearer', 'expires_in': ACCESS_TTL,
            'refresh_expires_in': REFRESH_TTL}


def reject(code, message):
    return JSONResponse({'detail': {'code': code, 'message': message}}, status_code=401,
                        headers={'WWW-Authenticate': 'Bearer'})


class JWTAccessMiddleware(BaseHTTPMiddleware):
    """Every /api/private route is protected here, including future subroutes."""
    async def dispatch(self, request, call_next):
        path = request.url.path
        if path != '/api/private' and not path.startswith('/api/private/'):
            return await call_next(request)
        header = request.headers.get('authorization', '')
        parts = header.split()
        if len(parts) != 2 or parts[0].lower() != 'bearer':
            return reject('TOKEN_MISSING', 'Передайте Authorization: Bearer <access_token>')
        settings = request.app.state.settings
        try:
            claims = jwt.decode(
                parts[1], settings.jwt_secret, algorithms=['HS256'],
                issuer=settings.jwt_issuer, audience=settings.jwt_audience,
                options={'require': ['sub', 'name', 'roles', 'type', 'exp', 'iat',
                                     'iss', 'aud', 'jti', 'ver']})
            if (claims['type'] != 'access' or not isinstance(claims['name'], str)
                or not isinstance(claims['roles'], list)
                or not all(isinstance(role, str) for role in claims['roles'])
                or type(claims['ver']) is not int
                or not isinstance(claims['jti'], str)
                or not claims['sub'].isascii() or not claims['sub'].isdigit()
                or len(claims['sub']) > 19 or int(claims['sub']) > 9223372036854775807):
                raise jwt.InvalidTokenError('Invalid claims')
            if type(claims['exp']) is not int or type(claims['iat']) is not int:
                raise jwt.InvalidTokenError('Invalid timestamps')
            if claims['exp'] - claims['iat'] != ACCESS_TTL:
                raise jwt.InvalidTokenError('Unexpected access lifetime')
        except jwt.ExpiredSignatureError:
            return reject('TOKEN_EXPIRED', 'Access-токен истёк; обновите пару токенов')
        except (jwt.InvalidTokenError, ValueError, TypeError, AttributeError):
            return reject('TOKEN_INVALID', 'Недействительный access-токен')
        user = await run_in_threadpool(request.app.state.users.get, int(claims['sub']))
        if not user or user['token_version'] != claims['ver']:
            return reject('TOKEN_REVOKED', 'Токен отозван; выполните новый вход')
        request.state.jwt_user = public_user(user)
        request.state.jwt_claims = claims
        return await call_next(request)
