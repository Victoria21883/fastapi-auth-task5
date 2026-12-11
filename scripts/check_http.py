"""HTTP checks shared by staging tests and the deployment workflow."""
import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen


class CheckFailed(RuntimeError):
    pass


def request(origin, path, *, payload=None, token=None):
    headers = {'User-Agent': 'fastapi-auth-lab5/1.0'}
    if token:
        headers['Authorization'] = f'Bearer {token}'
    data = None
    if payload is not None:
        headers['Content-Type'] = 'application/json'
        data = json.dumps(payload).encode()
    req = Request(origin.rstrip('/') + path, data=data, headers=headers)
    try:
        response = urlopen(req, timeout=20)
    except HTTPError as exc:
        response = exc
    with response:
        return response.status, response.headers, response.read().decode()


def expect(origin, path, status, **kwargs):
    actual, headers, body = request(origin, path, **kwargs)
    if actual != status:
        raise CheckFailed(f'{path}: expected HTTP {status}, received {actual}')
    return headers, body


def health_revision(origin):
    headers, body = expect(origin, '/health', 200)
    readiness = json.loads(body)
    if not isinstance(readiness, dict) or readiness.get('status') != 'ok':
        raise CheckFailed('/health: invalid readiness response')
    return headers.get('X-App-Revision', '')


def check_release(origin, revision):
    if health_revision(origin) != revision:
        raise CheckFailed('/health: revision has not been deployed')
    _, body = expect(origin, '/api/private/me', 401)
    if json.loads(body)['detail']['code'] != 'TOKEN_MISSING':
        raise CheckFailed('/api/private/me: Bearer guard is unavailable')
    _, metrics = expect(origin, '/metrics', 200)
    if 'auth_http_requests_total{status_group="5xx"} ' not in metrics:
        raise CheckFailed('/metrics: error counter is unavailable')
