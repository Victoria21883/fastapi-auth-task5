from unittest.mock import Mock, call

import pytest

from scripts import deploy
from scripts.check_http import CheckFailed

OLD = 'a' * 40
NEW = 'b' * 40
ORIGIN = 'https://example.onrender.com'
HOOK = 'https://api.render.com/deploy/srv-example?key=test'


def test_promote_waits_for_requested_revision(monkeypatch):
    monkeypatch.setattr(deploy, 'previous_revision', lambda origin: OLD)
    trigger = Mock()
    verify = Mock()
    monkeypatch.setattr(deploy, 'trigger_deploy', trigger)
    monkeypatch.setattr(deploy, 'wait_for_revision', verify)

    deploy.promote(ORIGIN, HOOK, NEW)

    trigger.assert_called_once_with(HOOK, NEW)
    verify.assert_called_once_with(ORIGIN, NEW)


def test_failed_smoke_check_rolls_back_and_keeps_workflow_failed(monkeypatch):
    monkeypatch.setattr(deploy, 'previous_revision', lambda origin: OLD)
    trigger = Mock()
    verify = Mock(side_effect=[CheckFailed('Candidate failed'), None])
    monkeypatch.setattr(deploy, 'trigger_deploy', trigger)
    monkeypatch.setattr(deploy, 'wait_for_revision', verify)

    with pytest.raises(CheckFailed, match='Candidate failed'):
        deploy.promote(ORIGIN, HOOK, NEW)

    assert trigger.call_args_list == [call(HOOK, NEW), call(HOOK, OLD)]
    assert verify.call_args_list == [call(ORIGIN, NEW), call(ORIGIN, OLD)]


def test_deploy_hook_sends_exact_commit(monkeypatch):
    opener = Mock()
    opener.return_value.__enter__ = Mock()
    opener.return_value.__exit__ = Mock()
    monkeypatch.setattr(deploy, 'urlopen', opener)

    deploy.trigger_deploy(HOOK + '&ref=invalid', NEW)

    request = opener.call_args.args[0]
    assert request.get_method() == 'POST'
    assert request.full_url == HOOK + '&ref=' + NEW


STAGING_ORIGIN = 'https://staging.onrender.com'
STAGING_HOOK = 'https://api.render.com/deploy/srv-staging?key=test'


def test_staging_deploys_and_waits_for_exact_revision(monkeypatch):
    trigger = Mock()
    verify = Mock()
    monkeypatch.setattr(deploy, 'trigger_deploy', trigger)
    monkeypatch.setattr(deploy, 'wait_for_revision', verify)

    deploy.deploy_staging(STAGING_ORIGIN + '/', STAGING_HOOK, ORIGIN, HOOK, NEW)

    trigger.assert_called_once_with(STAGING_HOOK, NEW)
    verify.assert_called_once_with(STAGING_ORIGIN, NEW)


@pytest.mark.parametrize(('origin', 'hook'), [
    (ORIGIN + '/', STAGING_HOOK),
    (STAGING_ORIGIN, 'https://api.render.com/deploy/srv-example?key=other'),
])
def test_staging_rejects_production_url_or_hook(monkeypatch, origin, hook):
    trigger = Mock()
    monkeypatch.setattr(deploy, 'trigger_deploy', trigger)

    with pytest.raises(CheckFailed, match='different Render services'):
        deploy.deploy_staging(origin, hook, ORIGIN, HOOK, NEW)

    trigger.assert_not_called()
