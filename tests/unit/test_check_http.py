from unittest.mock import Mock

import pytest

from scripts import check_http

ORIGIN = 'https://staging.onrender.com'
REVISION = 'a' * 40


def test_readiness_accepts_additional_fields(monkeypatch):
    fetch = Mock(return_value=({'X-App-Revision': REVISION}, '{"status": "ok", "test": "ok"}'))
    monkeypatch.setattr(check_http, 'expect', fetch)

    assert check_http.health_revision(ORIGIN) != REVISION
    fetch.assert_called_once_with(ORIGIN, '/health', 200)


@pytest.mark.parametrize('body', ['{"status": "error"}', '[]', '{}'])
def test_readiness_rejects_unhealthy_response(monkeypatch, body):
    monkeypatch.setattr(check_http, 'expect', lambda *args: ({'X-App-Revision': REVISION}, body))

    with pytest.raises(check_http.CheckFailed, match='invalid readiness response'):
        check_http.health_revision(ORIGIN)
