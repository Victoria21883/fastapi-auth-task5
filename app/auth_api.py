import logging
import time
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from starlette.concurrency import run_in_threadpool

from app.db import AccountExists
from app.jwt_security import (REFRESH_TTL, RESET_TTL, check_password, digest,
                              hash_password, pair, public_user, random_token)

logger = logging.getLogger(__name__)
router = APIRouter()


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', hide_input_in_errors=True)


class Register(Input):
    username: Annotated[str, Field(min_length=3, max_length=64, pattern=r'^[a-zA-Z0-9_.-]+$')]
    name: Annotated[str, Field(min_length=1, max_length=100)]
    email: EmailStr
    password: Annotated[str, Field(min_length=8, max_length=72)]

    @field_validator('username')
    @classmethod
    def normalize_username(cls, value):
        return value.lower()

    @field_validator('name')
    @classmethod
    def valid_name(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('Имя не должно быть пустым')
        return value

    @field_validator('password')
    @classmethod
    def valid_password(cls, value):
        if len(value.encode()) > 72 or '\x00' in value:
            raise ValueError('Пароль: максимум 72 UTF-8 байта, без NUL')
        return value


class Login(Input):
    username: Annotated[str, Field(min_length=1, max_length=64)]
    password: Annotated[str, Field(min_length=1, max_length=72)]
    _password = field_validator('password')(Register.valid_password.__func__)


class Refresh(Input):
    refresh_token: Annotated[str, Field(min_length=43, max_length=43, pattern=r'^[A-Za-z0-9_-]+$')]


class ResetRequest(Input):
    email: EmailStr


class ResetConfirm(Input):
    code: Annotated[str, Field(min_length=43, max_length=43, pattern=r'^[A-Za-z0-9_-]+$')]
    new_password: Annotated[str, Field(min_length=8, max_length=72)]
    _password = field_validator('new_password')(Register.valid_password.__func__)


def fail(code, message, status=401):
    raise HTTPException(status, {'code': code, 'message': message},
                        headers={'WWW-Authenticate': 'Bearer'} if status == 401 else None)


@router.post('/api/auth/register', status_code=201)
async def register(body: Register, request: Request):
    hashed = await run_in_threadpool(hash_password, body.password)
    try:
        user = await run_in_threadpool(request.app.state.users.create_local,
            body.username, body.name, str(body.email), hashed)
    except AccountExists:
        fail('ACCOUNT_EXISTS', 'Имя пользователя или email уже заняты', 409)
    # The registration endpoint does not issue a token pair.
    return public_user(user)


@router.post('/api/auth/login')
async def login(body: Login, request: Request):
    users = request.app.state.users
    user = await run_in_threadpool(users.by_username, body.username.lower())
    valid = await run_in_threadpool(check_password, body.password,
                                    user['password_hash'] if user else None)
    if not valid:
        fail('INVALID_CREDENTIALS', 'Неверное имя пользователя или пароль')
    refresh = random_token()
    user = await run_in_threadpool(users.issue_refresh, user['id'], user['password_hash'],
                                  digest(refresh), int(time.time()) + REFRESH_TTL)
    if not user:
        fail('INVALID_CREDENTIALS', 'Учётные данные изменились; выполните вход заново')
    return pair(user, refresh, request.app.state.settings)


@router.post('/api/auth/refresh')
async def refresh(body: Refresh, request: Request):
    replacement = random_token()
    now = int(time.time())
    user = await run_in_threadpool(request.app.state.users.rotate_refresh,
        digest(body.refresh_token), digest(replacement), now + REFRESH_TTL, now)
    if not user:
        fail('REFRESH_INVALID', 'Refresh-токен истёк, использован или отозван; выполните новый вход')
    return pair(user, replacement, request.app.state.settings)


@router.post('/api/auth/password/reset/request', status_code=202)
async def request_reset(body: ResetRequest, request: Request, background: BackgroundTasks):
    if not request.app.state.settings.password_reset_enabled:
        fail('RESET_UNAVAILABLE', 'Сброс пароля недоступен в этом окружении', 503)
    # Limit the request endpoint independently of account existence.
    # No forwarded headers are trusted: configure a trusted proxy before using client IP at scale.
    redis = request.app.state.redis
    client = request.client.host if request.client else 'unknown'
    window = int(time.time()) // 60
    rate_key = f'reset-rate:{digest(client)}:{window}'
    async with redis.pipeline(transaction=True) as pipe:
        pipe.incr(rate_key)
        pipe.expire(rate_key, 120)
        count, _ = await pipe.execute()
    if count > 10:
        fail('RATE_LIMITED', 'Слишком много запросов; повторите через минуту', 429)
    code = random_token()
    user = await run_in_threadpool(request.app.state.users.issue_reset,
        str(body.email), digest(code), int(time.time()) + RESET_TTL, int(time.time()))
    if user:
        async def deliver():
            try:
                await run_in_threadpool(request.app.state.mailer.send, user['email'], code)
            except Exception:
                # No recipient, reset code or SMTP details in logs or HTTP responses.
                await run_in_threadpool(request.app.state.users.cancel_reset, digest(code))
                logger.error('Password reset email delivery failed')
        # Start delivery after sending the same 202 response for all accounts.
        background.add_task(deliver)
    return {'message': 'Если аккаунт существует, письмо с кодом будет отправлено. Повторный запрос доступен через минуту.'}


@router.post('/api/auth/password/reset/confirm')
async def confirm_reset(body: ResetConfirm, request: Request):
    if not request.app.state.settings.password_reset_enabled:
        fail('RESET_UNAVAILABLE', 'Сброс пароля недоступен в этом окружении', 503)
    hashed = await run_in_threadpool(hash_password, body.new_password)
    user_id = await run_in_threadpool(request.app.state.users.reset_password,
                                     digest(body.code), hashed, int(time.time()))
    if user_id is None:
        fail('RESET_CODE_INVALID', 'Код недействителен, истёк или уже использован')
    return {'message': 'Пароль изменён. Войдите с новым паролем.'}


@router.get('/api/private/me')
async def jwt_me(request: Request):
    # Auth is deliberately enforced by JWTAccessMiddleware, not Depends.
    return request.state.jwt_user


@router.get('/api/private/data')
async def private_data(request: Request):
    return {'message': f"Привет, {request.state.jwt_user['name']}!", 'protected': True}


@router.post('/api/private/logout', status_code=204)
async def logout(request: Request):
    await run_in_threadpool(request.app.state.users.clear_refresh, request.state.jwt_user['id'])
    # An already issued access JWT stays valid until exp, unless reset revokes its version.
    return None
