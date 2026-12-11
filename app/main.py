import logging
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from redis.asyncio import Redis
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.auth_api import router as auth_router
from app.jwt_security import JWTAccessMiddleware
from app.mailer import ResetMailer
from app.config import Settings
from app.db import PostgresUsers, Users
from app.monitoring import install_metrics

logger = logging.getLogger(__name__)
ROOT = Path(__file__).parent


def create_app(settings=None, redis_client=None, mailer=None):
    settings = settings or Settings()
    users = PostgresUsers(settings.database_url) if settings.database_url else Users(settings.database_path)
    templates = Jinja2Templates(directory=str(ROOT / 'templates'))

    @asynccontextmanager
    async def lifespan(app):
        await run_in_threadpool(users.initialize)
        app.state.redis = redis_client if redis_client is not None else Redis.from_url(settings.redis_url)
        await app.state.redis.ping()
        yield
        await app.state.redis.aclose()

    app = FastAPI(title='Task 5 · JWT', lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.settings, app.state.users = settings, users
    app.state.mailer = mailer if mailer is not None else ResetMailer(settings)
    app.include_router(auth_router)
    app.add_middleware(JWTAccessMiddleware)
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

    @app.get('/', response_class=HTMLResponse, include_in_schema=False)
    @app.get('/login', response_class=HTMLResponse, include_in_schema=False)
    async def login_page(request: Request):
        return templates.TemplateResponse(request=request, name='login.html',
                                          context={'registered': request.query_params.get('registered') == '1'})

    @app.get('/register', response_class=HTMLResponse, include_in_schema=False)
    async def register_page(request: Request):
        return templates.TemplateResponse(request=request, name='register.html')

    @app.get('/profile', response_class=HTMLResponse, include_in_schema=False)
    async def profile_page(request: Request):
        return templates.TemplateResponse(request=request, name='profile.html')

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
