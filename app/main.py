import logging
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from authlib.integrations.base_client.errors import OAuthError
from joserfc.errors import JoseError
from fastapi import Depends, FastAPI, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from httpx import HTTPError
from redis.asyncio import Redis
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.auth_api import router as auth_router
from app.jwt_security import JWTAccessMiddleware, public_user
from app.mailer import ResetMailer
from app.config import Settings
from app.db import PostgresUsers, Users
from app.monitoring import install_metrics
from app.providers import PROVIDERS, create_oauth, get_profile
from app.sessions import ServerSessions

logger = logging.getLogger(__name__)
ROOT = Path(__file__).parent


def create_app(settings=None, redis_client=None, mailer=None):
    settings = settings or Settings()
    users = PostgresUsers(settings.database_url) if settings.database_url else Users(settings.database_path)
    oauth = create_oauth(settings)
    templates = Jinja2Templates(directory=str(ROOT / 'templates'))

    @asynccontextmanager
    async def lifespan(app):
        await run_in_threadpool(users.initialize)
        app.state.redis = redis_client if redis_client is not None else Redis.from_url(settings.redis_url)
        await app.state.redis.ping()
        yield
        await app.state.redis.aclose()

    app = FastAPI(title='Task 5 · JWT + OAuth', lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.settings, app.state.users, app.state.oauth = settings, users, oauth
    app.state.mailer = mailer if mailer is not None else ResetMailer(settings)
    app.include_router(auth_router)
    app.add_middleware(JWTAccessMiddleware)
    app.add_middleware(ServerSessions)
    app.add_middleware(TrustedHostMiddleware,
                       allowed_hosts=[urlsplit(settings.base_url).hostname, '127.0.0.1'])

    @app.middleware('http')
    async def security_headers(request, call_next):
        response = await call_next(request)
        response.headers.update({
            'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer',
            'X-Content-Type-Options': 'nosniff', 'X-Frame-Options': 'DENY',
            'Content-Security-Policy': "default-src 'self'; style-src 'self'; img-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
        })
        if settings.cookie_secure:
            response.headers['Strict-Transport-Security'] = 'max-age=31536000'
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        # FastAPI otherwise echoes offending input, which may be a password/token.
        errors = [{key: error[key] for key in ('type', 'loc', 'msg')}
                  for error in exc.errors()]
        return JSONResponse({'detail': errors}, status_code=422)

    app.mount('/static', StaticFiles(directory=str(ROOT / 'static')), name='static')

    def current_user(request: Request):
        user_id = request.session.get('user_id')
        user = users.get(user_id) if isinstance(user_id, int) else None
        if not user:
            raise HTTPException(401, 'Сначала войдите через Google, GitHub или Discord')
        return public_user(user)

    def remote(provider):
        if provider not in PROVIDERS:
            raise HTTPException(404, 'Неизвестный провайдер')
        if not settings.enabled(provider):
            raise HTTPException(503, 'Провайдер не настроен. Заполните CLIENT_ID и CLIENT_SECRET в .env')
        return oauth.create_client(provider)

    @app.get('/', response_class=HTMLResponse)
    async def home(request: Request):
        user_id = request.session.get('user_id')
        user = await run_in_threadpool(users.get, user_id) if isinstance(user_id, int) else None
        return templates.TemplateResponse(request=request, name='index.html', context={
            'providers': PROVIDERS, 'enabled': {p: settings.enabled(p) for p in PROVIDERS},
            'user': user})

    def check_database():
        with users.connect() as db:
            db.execute('SELECT 1').fetchone()

    @app.get('/health')
    async def health(response: Response):
        try:
            await app.state.redis.ping()
            await run_in_threadpool(check_database)
        except Exception:
            logger.warning('Readiness check failed')
            return JSONResponse({'status': 'unavailable'}, status_code=503)
        if settings.app_revision:
            response.headers['X-App-Revision'] = settings.app_revision
        return {'status': 'ok', 'test': "ok"}

    @app.get('/auth/{provider}/login')
    async def login(provider: str, request: Request):
        client = remote(provider)
        try:
            response = await client.authorize_redirect(request, f'{settings.base_url}/auth/{provider}/callback')
        except (HTTPError, OAuthError):
            logger.warning('OAuth redirect failed: provider=%s', provider)
            request.session.clear()
            return RedirectResponse('/failed', status_code=303)
        for name, pending in request.session.items():
            if name.startswith(f'_state_{provider}_'):
                pending['exp'] = time.time() + 600
        return response

    @app.get('/auth/{provider}/callback')
    async def callback(provider: str, request: Request):
        client = remote(provider)
        state = request.query_params.get('state', '')
        pending = request.session.get(f'_state_{provider}_{state}')
        if not pending or pending.get('exp', 0) <= time.time():
            request.session.clear()
            return RedirectResponse('/failed', status_code=303)
        if provider == 'discord' and request.query_params.get('iss') != 'https://discord.com':
            request.session.clear()
            return RedirectResponse('/failed', status_code=303)
        try:
            token = await client.authorize_access_token(request)
            profile = await get_profile(provider, client, token)
        except (OAuthError, JoseError, HTTPError, ValueError, KeyError, TypeError):
            # Provider error text, codes, credentials and token responses are never logged.
            logger.warning('OAuth sign-in failed: provider=%s', provider)
            request.session.clear()
            return RedirectResponse('/failed', status_code=303)
        user_id = await run_in_threadpool(users.upsert, profile)
        request.session.clear()
        request.session.update(user_id=user_id, csrf=secrets.token_urlsafe(32))
        request.state.rotate_session = True
        return RedirectResponse('/good', status_code=303)

    @app.get('/good', response_class=HTMLResponse)
    async def good(request: Request, user=Depends(current_user)):
        return templates.TemplateResponse(request=request, name='profile.html',
                                          context={'user': user, 'csrf': request.session['csrf']})

    @app.get('/api/me')
    async def me(user=Depends(current_user)):
        return user

    @app.get('/logout', response_class=HTMLResponse)
    async def logout_page(request: Request, user=Depends(current_user)):
        return templates.TemplateResponse(request=request, name='logout.html',
                                          context={'csrf': request.session['csrf']})

    @app.post('/logout')
    async def logout(request: Request, csrf: str = Form(...), user=Depends(current_user)):
        if not secrets.compare_digest(csrf, request.session.get('csrf', '')):
            raise HTTPException(403, 'Неверный CSRF-токен')
        request.session.clear()
        return RedirectResponse('/', status_code=303)

    @app.get('/failed', response_class=HTMLResponse)
    async def failed(request: Request):
        return templates.TemplateResponse(request=request, name='failed.html', status_code=400)

    def openapi():
        if app.openapi_schema is None:
            schema = get_openapi(title=app.title, version=app.version, routes=app.routes)
            schema.setdefault('components', {}).setdefault('securitySchemes', {})['BearerAuth'] = {
                'type': 'http', 'scheme': 'bearer', 'bearerFormat': 'JWT',
                'description': 'Access JWT only; obtain it via POST /api/auth/login',
            }
            for path, operations in schema['paths'].items():
                if path == '/api/private' or path.startswith('/api/private/'):
                    for operation in operations.values():
                        if isinstance(operation, dict):
                            operation['security'] = [{'BearerAuth': []}]
            app.openapi_schema = schema
        return app.openapi_schema

    install_metrics(app)
    app.openapi = openapi
    return app

