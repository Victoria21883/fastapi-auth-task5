"""Interactive API demonstration. Never prints access/refresh tokens."""
import argparse
import getpass
import secrets

import httpx

parser = argparse.ArgumentParser()
parser.add_argument('--base-url', default='http://localhost:8000')
parser.add_argument('--jwt-only', action='store_true', help='Skip email and test JWT logout')
args = parser.parse_args()
username = 'demo_' + secrets.token_hex(4)
email = username + '@example.com'
old_password = secrets.token_urlsafe(24)
new_password = secrets.token_urlsafe(24)


def expect(response, expected):
    if response.status_code != expected:
        raise SystemExit(f'Unexpected HTTP {response.status_code}; expected {expected}. Response body hidden.')
    return response.json() if response.content else None


def bearer(pair):
    return {'Authorization': 'Bearer ' + pair['access_token']}


with httpx.Client(base_url=args.base_url, timeout=15) as client:
    expect(client.post('/api/auth/register', json={
        'username':username,'name':'Демонстрация','email':email,'password':old_password}),201)
    print('1. Регистрация: 201. Username:', username, 'Email:', email)
    pair1 = expect(client.post('/api/auth/login',json={'username':username,'password':old_password}),200)
    expect(client.get('/api/private/me', headers=bearer(pair1)),200)
    print('2. Вход и защищённый профиль: 200.')
    pair2 = expect(client.post('/api/auth/refresh',json={'refresh_token':pair1['refresh_token']}),200)
    expect(client.post('/api/auth/refresh',json={'refresh_token':pair1['refresh_token']}),401)
    print('3. Обновление пары: 200; повтор старого refresh: 401.')
    if args.jwt_only:
        expect(client.post('/api/private/logout', headers=bearer(pair2)), 204)
        expect(client.post('/api/auth/refresh', json={'refresh_token': pair2['refresh_token']}), 401)
        print('4. Выход: 204; refresh после выхода: 401.')
        raise SystemExit(0)
    expect(client.post('/api/auth/password/reset/request',json={'email':email}),202)
    print('4. Запрос кода: 202. Откройте Mailpit http://localhost:8025 и письмо для', email)
    code = getpass.getpass('Вставьте одноразовый код из письма (ввод скрыт): ').strip()
    if not code:
        raise SystemExit('Код не введён; демонстрация остановлена.')
    expect(client.post('/api/auth/password/reset/confirm',json={'code':code,'new_password':new_password}),200)
    expect(client.post('/api/auth/password/reset/confirm',json={'code':code,'new_password':new_password}),401)
    expect(client.post('/api/auth/login',json={'username':username,'password':old_password}),401)
    expect(client.post('/api/auth/refresh',json={'refresh_token':pair2['refresh_token']}),401)
    expect(client.get('/api/private/me',headers=bearer(pair2)),401)
    print('5. Сброс: 200. Повтор кода, старый пароль, refresh и access: 401.')
    pair3 = expect(client.post('/api/auth/login',json={'username':username,'password':new_password}),200)
    expect(client.post('/api/private/logout',headers=bearer(pair3)),204)
    expect(client.post('/api/auth/refresh',json={'refresh_token':pair3['refresh_token']}),401)
    print('6. Вход с новым паролем: 200; выход: 204; refresh после выхода: 401.')
    print('Демонстрация завершена. Токены и пароли не выводились.')
