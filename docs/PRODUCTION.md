# Запуск с публичным доменом и HTTPS

Деплой учебных окружений на Render описан в [LAB5.md](LAB5.md).

Ниже пример для одного Linux-сервера: Docker Compose слушает `127.0.0.1:8000`, Nginx на том же сервере завершает TLS. Замените `auth.example.com` своим доменом.

## 1. DNS, доступ и сертификат

1. Направьте DNS A/AAAA домена на сервер. Не публикуйте AAAA, если IPv6 на сервере не настроен.
2. Разрешите входящие 80/443. Redis 6379 и порт приложения 8000 не открывайте в интернет.
3. Установите Nginx и получите действующий TLS-сертификат для домена принятым в вашей инфраструктуре способом, например ACME-клиентом. Настройте автоматическое продление.

## 2. Переменные приложения

В `.env`:

```dotenv
BASE_URL=https://auth.example.com
COOKIE_SECURE=true
REDIS_URL=redis://redis:6379/0
DATABASE_PATH=/data/users.db
```

Не забудьте сгенерированный `JWT_SECRET`: он обязателен для Task4. Для реальной доставки кодов сброса задайте внешний SMTP (`SMTP_HOST`, `SMTP_PORT`, `SMTP_STARTTLS=true`, логин/пароль, `MAIL_FROM`). Клиент SMTP поддерживает STARTTLS, но не implicit TLS/SMTPS на порту 465.

Mailpit предназначен для локальной разработки: не публикуйте UI с кодами сброса в интернете. В production удалите сервис mailpit и его depends_on из Compose, если он больше не нужен.

В `BASE_URL` укажите только HTTPS-адрес без пути.

## 3. Пример Nginx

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

Nginx передаёт Host, который проверяет TrustedHostMiddleware. Uvicorn запускается с `--no-proxy-headers`.

Пересоздайте приложение:

```bash
docker compose up -d --build --force-recreate app
```

## 4. Проверка

1. Откройте `/health` и проверьте поле `status` со значением `ok`.
2. Создайте аккаунт через `/register`, войдите на `/login`, проверьте профиль и выйдите через кнопку **Выйти**.
3. Запрос к `/api/private/me` без заголовка Authorization должен вернуть HTTP 401.

## 5. Данные и эксплуатация

- SQLite находится в volume `users_data`. Настройте резервное копирование через SQLite backup API или копируйте данные при остановленном приложении; не копируйте один users.db из работающей WAL-базы.
- Не используйте эту SQLite-конфигурацию с общим volume на нескольких хостах. Для масштабирования переходите на PostgreSQL и систему миграций.
- Redis в примере доверяет изолированной Docker-сети. Для общей инфраструктуры используйте отдельную сеть, ACL/пароль, TLS и соответствующий `rediss://` URL.
- Ограничение частоты запросов, мониторинг и политика хранения пользовательских данных добавляются по требованиям среды.

## Особенности JWT и сброса

JWT-ключ храните в секрете: HS256 использует общий симметричный ключ. Замена ключа делает все старые access недействительными, однако refresh остаются в БД; для полного аварийного отзыва потребуется также удалить refresh-хеши или реализовать управляемый отзыв. Обычный сброс пароля уже удаляет refresh и меняет token_version конкретного пользователя.

Запрос сброса ограничен по request.client.host. При текущем --no-proxy-headers за Nginx адресом будет прокси, поэтому лимит может стать общим для клиентов. Перед production настройте лимиты на доверенном reverse proxy или корректную обработку IP только от доверенного прокси. Не доверяйте произвольному X-Forwarded-For.

Фоновая отправка SMTP не является надёжной очередью. Для production добавьте outbox/worker, повторные попытки и наблюдение за доставкой. Не логируйте тела JSON-запросов с паролями/refresh/reset и заголовок Authorization.
