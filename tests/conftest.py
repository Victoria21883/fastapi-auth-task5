import pytest


@pytest.fixture(autouse=True)
def isolated_network(monkeypatch):
    monkeypatch.setenv('JWT_SECRET', 'test-only-secret-not-for-production-12345678901234567890')
    # Do not inherit the host machine's proxy during tests.
    for name in ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'http_proxy', 'https_proxy', 'all_proxy'):
        monkeypatch.delenv(name, raising=False)
