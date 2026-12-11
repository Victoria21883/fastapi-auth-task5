"""Opaque cookie IDs; OAuth state, PKCE verifier and identity stay in Redis."""
import json
import re
import secrets
from hashlib import sha256

from redis.exceptions import RedisError, WatchError
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

COOKIE = 'oauth_session'


def key(sid: str) -> str:
    return 'session:' + sha256(sid.encode()).hexdigest()


class ServerSessions(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        redis = request.app.state.redis
        settings = request.app.state.settings
        sid = request.cookies.get(COOKIE, '')
        sid = sid if re.fullmatch(r'[A-Za-z0-9_-]{43}', sid) else ''
        try:
            original = await redis.get(key(sid)) if sid else None
            session = json.loads(original) if original else {}
            snapshot = json.dumps(session, sort_keys=True)
            request.scope['session'] = session
            request.state.rotate_session = False
            response = await call_next(request)
            data = request.scope['session']
            encoded = json.dumps(data, sort_keys=True)
            changed = encoded != snapshot
            if not changed and not request.state.rotate_session:
                return response
            new_sid = secrets.token_urlsafe(32) if not original or request.state.rotate_session else sid
            async with redis.pipeline(transaction=True) as pipe:
                if original:
                    await pipe.watch(key(sid))
                    if await pipe.get(key(sid)) != original:
                        await pipe.unwatch()
                        return JSONResponse({'detail': 'Session changed. Retry from the home page.'}, status_code=409)
                pipe.multi()
                if original and (not data or request.state.rotate_session):
                    pipe.delete(key(sid))
                if data:
                    ttl = settings.session_ttl if data.get('user_id') else 600
                    pipe.set(key(new_sid), encoded, ex=ttl)
                await pipe.execute()
            if data:
                response.set_cookie(COOKIE, new_sid, max_age=ttl, httponly=True,
                                    secure=settings.cookie_secure, samesite='lax', path='/')
            else:
                response.delete_cookie(COOKIE, path='/', secure=settings.cookie_secure,
                                       httponly=True, samesite='lax')
            return response
        except WatchError:
            return JSONResponse({'detail': 'Session changed. Retry from the home page.'}, status_code=409)
        except RedisError:
            return JSONResponse({'detail': 'Session storage unavailable'}, status_code=503)
