from authlib.integrations.starlette_client import OAuth

PROVIDERS = {'google': 'Google', 'github': 'GitHub', 'discord': 'Discord'}


def create_oauth(settings):
    oauth = OAuth()
    configurations = {
        'google': dict(
            server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
            client_kwargs={'scope': 'openid email profile', 'code_challenge_method': 'S256'}),
        'github': dict(
            authorize_url='https://github.com/login/oauth/authorize',
            access_token_url='https://github.com/login/oauth/access_token',
            api_base_url='https://api.github.com/',
            client_kwargs={'scope': 'read:user user:email', 'code_challenge_method': 'S256',
                           'token_endpoint_auth_method': 'client_secret_post'}),
        'discord': dict(
            authorize_url='https://discord.com/oauth2/authorize',
            access_token_url='https://discord.com/api/oauth2/token',
            api_base_url='https://discord.com/api/v10/',
            client_kwargs={'scope': 'identify email', 'code_challenge_method': 'S256',
                           'token_endpoint_auth_method': 'client_secret_post'}),
    }
    for provider, config in configurations.items():
        if settings.enabled(provider):
            oauth.register(provider, client_id=getattr(settings, f'{provider}_client_id'),
                           client_secret=getattr(settings, f'{provider}_client_secret'),
                           **config)
    return oauth


async def get_profile(provider, client, token):
    email = None
    verified = None
    if provider == 'google':
        # Authlib validates the ID token: signature, issuer, audience, expiry, nonce.
        info = token['userinfo']
        subject = info.get('sub')
        name = info.get('name') or info.get('email') or subject
        email = info.get('email')
        verified = info.get('email_verified')
    elif provider == 'github':
        response = await client.get('user', token=token, headers={'Accept': 'application/vnd.github+json'})
        response.raise_for_status()
        info = response.json()
        subject = info.get('id')
        name = info.get('name') or info.get('login') or str(subject)
        response = await client.get('user/emails', token=token)
        response.raise_for_status()
        emails = response.json()
        primary = next((e for e in emails if e.get('primary') and e.get('verified')), None)
        if primary:
            email, verified = primary['email'], True
    else:
        response = await client.get('users/@me', token=token)
        response.raise_for_status()
        info = response.json()
        subject = info.get('id')
        name = info.get('global_name') or info.get('username') or str(subject)
        email, verified = info.get('email'), info.get('verified')
    if subject is None or not str(subject).strip():
        raise ValueError('Provider returned no identity')
    return {'provider': provider, 'subject': str(subject), 'name': str(name),
            'email': email, 'email_verified': verified}
