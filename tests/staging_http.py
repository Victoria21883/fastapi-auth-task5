"""Integration checks against the already deployed staging service."""
import json
import os
import secrets
import unittest

from scripts.check_http import check_release, expect


class StagingHTTPTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.origin = os.getenv('STAGING_URL', 'http://127.0.0.1:8000')
        cls.revision = os.getenv('APP_REVISION', 'local')

    def call(self, path, status, **kwargs):
        _, body = expect(self.origin, path, status, **kwargs)
        return json.loads(body) if body else None

    def test_release_has_ready_dependencies_and_metrics(self):
        check_release(self.origin, self.revision)

    def test_sign_in_and_profile_pages(self):
        for path, marker in (('/login', 'login-form'), ('/register', 'register-form'),
                             ('/profile', 'profile-details')):
            with self.subTest(path=path):
                _, body = expect(self.origin, path, 200)
                self.assertIn(f'id="{marker}"', body)
        expect(self.origin, '/static/auth.js', 200)

    def test_jwt_account_lifecycle(self):
        check_release(self.origin, self.revision)
        username = 'ci-' + secrets.token_hex(6)
        password = secrets.token_urlsafe(32)
        email = username + '@example.com'
        registration = {'username': username, 'name': 'CI Test', 'email': email, 'password': password}
        response = self.call('/api/auth/register', 201, payload=registration)
        self.assertEqual(response['username'], username)
        self.assertNotIn('password_hash', response)
        self.call('/api/auth/register', 409, payload=registration)
        self.call('/api/auth/register', 409, payload={
            **registration, 'username': username + '-duplicate', 'email': email.upper(),
        })
        self.call('/api/auth/login', 401, payload={'username': username, 'password': 'wrong'})
        tokens = self.call('/api/auth/login', 200, payload={'username': username, 'password': password})
        profile = self.call('/api/private/me', 200, token=tokens['access_token'])
        self.assertEqual(profile['id'], response['id'])
        token = {'refresh_token': tokens['refresh_token']}
        rotated = self.call('/api/auth/refresh', 200, payload=token)
        self.call('/api/auth/refresh', 401, payload=token)
        self.call('/api/private/logout', 204, payload={}, token=rotated['access_token'])
        self.call('/api/auth/refresh', 401, payload={'refresh_token': rotated['refresh_token']})
        self.call('/api/private/data', 200, token=rotated['access_token'])
