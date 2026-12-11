# Task4: запуск с публичным доменом и HTTPS

Ниже пример для одного Linux-сервера: Docker Compose слушает `127.0.0.1:8000`, Nginx на том же сервере завершает TLS. Замените `auth.example.com` своим доменом.

## 1. DNS, доступ и сертификат

1. Направьте DNS A/AAAA домена на сервер. Не публикуйте AAAA, если IPv6 на сервере не настроен.
2. Разрешите входящие 80/443. Redis 6379 и порт приложения 8000 не открывайте в интернет.
3. Установите Nginx и получите действующий TLS-сертификат для домена принятым в вашей инфраструктуре способом, например ACME-клиентом. Настройте автоматическое продление.
4. Не переносите локальные Client Secret в публичный репозиторий. Предпочтительны отдельные OAuth-приложения для разработки и production.

## 2. Переменные приложения

В `.env`:

```dotenv
BASE_URL=https://auth.example.com
COOKIE_SECURE=true
SESSION_TTL=3600
REDIS_URL=redis://redis:6379/0
DATABASE_PATH=/data/users.db
```

Не забудьте сгенерированный `JWT_SECRET`: он обязателен для Task4. Для реальной доставки кодов сброса задайте внешний SMTP (`SMTP_HOST`, `SMTP_PORT`, `SMTP_STARTTLS=true`, логин/пароль, `MAIL_FROM`). Клиент SMTP поддерживает STARTTLS, но не implicit TLS/SMTPS на порту 465.

Mailpit предназначен для локальной разработки: не публикуйте UI с кодами сброса в интернете. В production удалите сервис mailpit и его depends_on из Compose, если он больше не нужен.

Также внесите настоящие Client ID/Secret всех трёх production-приложений. Не добавляйте путь в `BASE_URL`: размещение в подпапке этим примером не поддерживается.

## 3. Callback URL

Зарегистрируйте в соответствующих кабинетах:

| Провайдер | URI |
|---|---|
| Google | `https://auth.example.com/auth/google/callback` |
| GitHub | `https://auth.example.com/auth/github/callback` |
| Discord | `https://auth.example.com/auth/discord/callback` |

Homepage URL — `https://auth.example.com`. Для Google проверьте настройки публичной аудитории, брендинга и требования к публикации. Для каждого окружения используйте его собственные ключи.

## 4. Пример Nginx

Это конфигурационный пример, Nginx и сертификаты в Compose не включены. Замените пути сертификатов на существующие в вашей системе.

```nginx
server {
    listen 80;
    server_name auth.example.com;
    return 301 https://auth.example.com$request_uri;
}

server {
    listen 443 ssl;
    server_name auth.example.com;

    ssl_certificate /etc/letsencrypt/live/auth.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/auth.example.com/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;

    # Callback содержит одноразовый code: не пишем query string в access log.
    # При необходимости включите отдельный формат с $uri вместо $request_uri/$request.
    access_log off;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_read_timeout 30s;
    }
}
```

Проверьте конфигурацию (`nginx -t`) и примените её штатным способом. Для ACME HTTP challenge настройте исключение или воспользуйтесь режимом, который поддерживает ваш ACME-клиент.

В приложении callback строится только из фиксированного `BASE_URL`, а не из входящих Host/X-Forwarded заголовков. Uvicorn запускается с `--no-proxy-headers`; для этой конфигурации доверять forwarded headers не требуется. Nginx должен передавать настоящий Host, который проверяет TrustedHostMiddleware.

Пересоздайте приложение:

```bash
docker compose up -d --build --force-recreate app
```

## 5. Проверка

1. Откройте `https://auth.example.com/health`: `{"status":"ok"}`.
2. Проверьте вход, профиль и выход через каждый провайдер.
3. Проверьте cookie `oauth_session`: HttpOnly, Secure, SameSite=Lax, Path=/.
4. После выхода повторное открытие `/api/me` должно дать 401.
5. Не логируйте callback query, Authorization, cookie, тела token-запросов и секреты в прокси, APM и отладчиках.
6. Проверьте правила сетевого доступа и исходящие HTTPS-соединения к Google, GitHub, Discord.

## 6. Данные и эксплуатация

- Перезапуск `app` сохраняет сессии, пока работает Redis. Перезапуск Redis завершает их: persistence намеренно выключен.
- SQLite находится в volume `users_data`. Настройте резервное копирование через SQLite backup API или копируйте данные при остановленном приложении; не копируйте один users.db из работающей WAL-базы.
- Не используйте эту SQLite-конфигурацию с общим volume на нескольких хостах. Для масштабирования переходите на PostgreSQL и систему миграций.
- Redis в примере доверяет изолированной Docker-сети. Для общей инфраструктуры используйте отдельную сеть, ACL/пароль, TLS и соответствующий `rediss://` URL.
- Завершение сессии приложения не отзывает выданные разрешения у провайдера. Само приложение не хранит полученные OAuth-токены.
- Ограничение частоты запросов, мониторинг и политика хранения пользовательских данных добавляются по требованиям среды.

## Особенности JWT и сброса

JWT-ключ храните в секрете: HS256 использует общий симметричный ключ. Замена ключа делает все старые access недействительными, однако refresh остаются в БД; для полного аварийного отзыва потребуется также удалить refresh-хеши или реализовать управляемый отзыв. Обычный сброс пароля уже удаляет refresh и меняет token_version конкретного пользователя.

Запрос сброса ограничен по request.client.host. При текущем --no-proxy-headers за Nginx адресом будет прокси, поэтому лимит может стать общим для клиентов. Перед production настройте лимиты на доверенном reverse proxy или корректную обработку IP только от доверенного прокси. Не доверяйте произвольному X-Forwarded-For.

Фоновая отправка SMTP не является надёжной очередью. Для production добавьте outbox/worker, повторные попытки и наблюдение за доставкой. Не логируйте тела JSON-запросов с паролями/refresh/reset и заголовок Authorization.
