"""Promote the tested Git revision to Render and check the public deployment."""
import argparse
import os
import re
import sys
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

from scripts.check_http import CheckFailed, check_release, health_revision

SHA_PATTERN = re.compile(r'[0-9a-f]{40}')


def valid_sha(value):
    return bool(SHA_PATTERN.fullmatch(value))


def previous_revision(origin):
    try:
        revision = health_revision(origin)
    except (OSError, ValueError, CheckFailed):
        return None
    return revision if valid_sha(revision) else None


def parse_hook(hook):
    endpoint = urlsplit(hook)
    if (endpoint.scheme != 'https' or endpoint.netloc != 'api.render.com'
            or not re.fullmatch(r'/deploy/srv-[a-z0-9-]+', endpoint.path)):
        raise CheckFailed('Invalid Render deploy hook URL')
    return endpoint


def trigger_deploy(hook, revision):
    endpoint = parse_hook(hook)
    query = [(key, value) for key, value in parse_qsl(endpoint.query) if key != 'ref']
    query.append(('ref', revision))
    url = urlunsplit(endpoint._replace(query=urlencode(query)))
    try:
        with urlopen(Request(url, method='POST'), timeout=20):
            pass
    except OSError:
        raise CheckFailed('Render deploy hook failed') from None


def wait_for_revision(origin, revision, timeout=480):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            check_release(origin, revision)
            print(f'HTTP smoke checks passed for {revision}', flush=True)
            return
        except (OSError, ValueError, KeyError, CheckFailed):
            time.sleep(8)
    raise CheckFailed(f'Render smoke checks timed out for {revision}')


def promote(origin, hook, revision):
    previous = previous_revision(origin)
    print(f'Deploying {revision}; previous live revision: {previous or "unavailable"}', flush=True)
    trigger_deploy(hook, revision)
    try:
        wait_for_revision(origin, revision)
    except CheckFailed:
        if previous and previous != revision:
            print(f'Requesting rollback to {previous}', flush=True)
            trigger_deploy(hook, previous)
            wait_for_revision(origin, previous)
        else:
            print('No distinct verified revision available for automatic rollback', flush=True)
        raise


def https_origin(value):
    endpoint = urlsplit(value)
    if (endpoint.scheme != 'https' or not endpoint.hostname or endpoint.netloc != endpoint.hostname
            or endpoint.path not in ('', '/') or endpoint.query or endpoint.fragment):
        raise CheckFailed('Set STAGING_URL and PRODUCTION_URL to HTTPS origins without a path or port')
    return f'https://{endpoint.hostname}'


def deploy_staging(origin, hook, production_origin, production_hook, revision):
    origin = https_origin(origin)
    if origin == https_origin(production_origin) or parse_hook(hook).path == parse_hook(production_hook).path:
        raise CheckFailed('Staging and production must use different Render services')
    print(f'Deploying {revision} to staging at {origin}', flush=True)
    trigger_deploy(hook, revision)
    wait_for_revision(origin, revision)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--staging', action='store_true', help='Deploy the revision to staging')
    args = parser.parse_args()
    origin = os.environ.get('PRODUCTION_URL', '').rstrip('/')
    hook = os.environ.get('RENDER_DEPLOY_HOOK', '')
    rollback = os.environ.get('ROLLBACK_SHA', '')
    revision = rollback or os.environ.get('GITHUB_SHA', '')
    if args.staging:
        staging_origin = os.environ.get('STAGING_URL', '')
        staging_hook = os.environ.get('RENDER_STAGING_DEPLOY_HOOK', '')
        if not (staging_origin and staging_hook and origin and hook and valid_sha(revision) and not rollback):
            raise CheckFailed('Set STAGING_URL, RENDER_STAGING_DEPLOY_HOOK, PRODUCTION_URL and RENDER_DEPLOY_HOOK')
        deploy_staging(staging_origin, staging_hook, origin, hook, revision)
        return
    if not (origin.startswith('https://') and hook and valid_sha(revision)):
        raise CheckFailed('Set PRODUCTION_URL and RENDER_DEPLOY_HOOK, and supply a full Git SHA')
    if rollback:
        print(f'Requesting manual rollback to {revision}', flush=True)
        trigger_deploy(hook, revision)
        wait_for_revision(origin, revision)
    else:
        promote(origin, hook, revision)


if __name__ == '__main__':
    try:
        main()
    except CheckFailed as error:
        sys.exit(str(error))
