from os import getenv
from urllib.parse import urlsplit
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', extra='ignore', hide_input_in_errors=True)
    base_url: str = Field(default_factory=lambda: getenv('RENDER_EXTERNAL_URL', 'http://localhost:8000'))
    app_revision: str = Field(default_factory=lambda: getenv('RENDER_GIT_COMMIT', ''))
    redis_url: str = 'redis://redis:6379/0'
    database_path: str = '/data/users.db'
    database_url: str = ''
    password_reset_enabled: bool = True
    cookie_secure: bool = False
    session_ttl: int = 3600
    google_client_id: str = ''
    google_client_secret: str = ''
    github_client_id: str = ''
    github_client_secret: str = ''
    discord_client_id: str = ''
    discord_client_secret: str = ''
    jwt_secret: str = ''
    jwt_issuer: str = 'fastapi-auth-task4'
    jwt_audience: str = 'fastapi-auth-api'
    smtp_host: str = 'mailpit'
    smtp_port: int = 1025
    smtp_username: str = ''
    smtp_password: str = ''
    smtp_starttls: bool = False
    mail_from: str = 'no-reply@example.test'

    @model_validator(mode='after')
    def validate_config(self):
        if len(self.jwt_secret.encode()) < 32 or self.jwt_secret.startswith('replace-'):
            raise ValueError('JWT_SECRET must be a generated secret of at least 32 bytes; run scripts/init_env.py')
        if not self.jwt_issuer or not self.jwt_audience:
            raise ValueError('JWT_ISSUER and JWT_AUDIENCE must not be empty')
        self.base_url = self.base_url.rstrip('/')
        url = urlsplit(self.base_url)
        if url.scheme not in ('http', 'https') or not url.hostname or url.path or url.query or url.fragment or url.username:
            raise ValueError('BASE_URL must be an absolute origin without path, credentials, query or fragment')
        if url.scheme == 'https' and not self.cookie_secure:
            raise ValueError('HTTPS requires COOKIE_SECURE=true')
        if url.scheme == 'http' and (self.cookie_secure or url.hostname not in ('localhost', '127.0.0.1', '[::1]', '::1', 'testserver')):
            raise ValueError('HTTP allowed only for local development, with COOKIE_SECURE=false')
        if self.database_url and urlsplit(self.database_url).scheme not in ('postgresql', 'postgres'):
            raise ValueError('DATABASE_URL must use PostgreSQL')
        if self.session_ttl < 60:
            raise ValueError('SESSION_TTL must be >= 60')
        for name in ('google', 'github', 'discord'):
            if bool(getattr(self, f'{name}_client_id')) != bool(getattr(self, f'{name}_client_secret')):
                raise ValueError(f'{name}: set both CLIENT_ID and CLIENT_SECRET, or neither')
        return self

    def enabled(self, provider: str) -> bool:
        return bool(getattr(self, f'{provider}_client_id'))
