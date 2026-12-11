# Лабораторная №5. Два окружения на Render

FastAPI использует SQLite в локальном Compose и PostgreSQL на Render. CI/CD запускается из репозитория `Victoria21883/fastapi-auth-task5`. Staging и production — два отдельных веб-сервиса, каждый со своим публичным HTTPS-адресом, ключом JWT и базой PostgreSQL.

## Порядок выпуска из main

| Задание GitHub Actions | Что проверяется |
| --- | --- |
| Build and unit tests | Docker собирает образы. Pytest запускает юнит-тесты. |
| Deploy to public staging | Render получает SHA коммита. GitHub Actions проверяет `/health` и сверяет `X-App-Revision` на staging. |
| Integration tests against staging | HTTP-тесты проверяют регистрацию, вход, защищённый маршрут, ротацию refresh и выход на публичном staging. Затем идут регрессионные тесты и сбор метрик. |
| Deploy and verify production | После зелёной интеграции Render получает тот же SHA для production. GitHub Actions проверяет готовность, версию, JWT-маршрут и метрики. |

На pull request и в других ветках выполняются сборка и локальные тесты. Провал staging или интеграции блокирует выкладку в production.

## 1. Создать хранилища

В [Render Dashboard](https://dashboard.render.com/) откройте рабочее пространство Victoria. Создайте PostgreSQL 17 `victoria21883-lab5-postgres` и Key Value `victoria21883-lab5-redis` в регионе **Frankfurt**. Выберите **Free**. Для связи с веб-сервисами используйте **Internal URL**. Если создаёте production через Blueprint, эти два ресурса описаны в `render.yaml` и создаются вместе с production.

Для staging создайте отдельный проект PostgreSQL на [Neon Free](https://console.neon.tech/), например `victoria21883-lab5-staging`. В окне **Connect** скопируйте строку `postgresql://…` с параметрами TLS. Для учебных окружений один экземпляр Redis использует логические базы `/0` для production и `/1` для staging.

## 2. Создать два Web Service

В Render создайте два Web Service из репозитория `Victoria21883/fastapi-auth-task5`. Для обоих выберите ветку `main`, Docker, регион **Frankfurt**, план **Free**, **Health Check Path** `/health` и **Auto-Deploy → Off**. Имена сервисов — `victoria21883-lab5-staging` и `victoria21883-lab5-production`. Если production уже создан Blueprint, вручную создайте только staging.

| Переменная в Render → Environment | Staging | Production |
| --- | --- | --- |
| `DATABASE_URL` | Строка подключения к отдельной PostgreSQL в Neon | Internal Database URL из Render PostgreSQL |
| `REDIS_URL` | Internal URL Key Value с путём `/1` | Internal URL Key Value с путём `/0` |
| `JWT_SECRET` | Свой случайный ключ через **Generate** | Свой случайный ключ через **Generate** |
| `COOKIE_SECURE` | `true` | `true` |
| `PASSWORD_RESET_ENABLED` | `false` | `false` |

Скопируйте фактические публичные HTTPS-адреса обоих сервисов из Render после **Live**. Сначала проверьте, что `/health` на каждом возвращает HTTP 200 и поле `status` со значением `ok`.

## 3. Подключить GitHub Actions

В обоих Web Service откройте **Settings → Deploy → Deploy Hook**. Добавьте адреса и секреты уровня репозитория в **Settings → Secrets and variables → Actions**. [Настройки репозитория](https://github.com/Victoria21883/fastapi-auth-task5/settings/secrets/actions)

| Вкладка | Имя | Значение |
| --- | --- | --- |
| Variables | `STAGING_URL` | Публичный HTTPS-адрес staging без пути |
| Variables | `PRODUCTION_URL` | Публичный HTTPS-адрес production без пути |
| Secrets | `RENDER_STAGING_DEPLOY_HOOK` | Deploy Hook из настроек staging |
| Secrets | `RENDER_DEPLOY_HOOK` | Deploy Hook из настроек production |

Подключения к базам и JWT-ключи остаются в Render, Deploy Hooks — в секретах GitHub. После настройки сделайте push в `main` либо запустите [Lab 5 CI/CD](https://github.com/Victoria21883/fastapi-auth-task5/actions/workflows/ci-cd.yml) вручную из `main`, оставив `rollback_sha` пустым. После успешного запуска сравните заголовок `X-App-Revision` у обоих `/health`. На `/metrics` видны HTTP-счётчики, а в Render во вкладке **Metrics** — CPU и память.

## 4. Проверить откат

После двух успешных релизов откройте **Actions → Lab 5 CI/CD → Run workflow**. Выберите `main` и передайте полный SHA более раннего успешного релиза в `rollback_sha`. Задание **Roll back production to a known-good revision** проверит по HTTPS, что production обслуживает этот SHA. Откат приложения сохраняет данные PostgreSQL.

## Локальная демонстрация

```bash
python scripts/init_env.py
docker compose up -d --build --wait
docker compose --profile test run --rm tests
```

В Render бесплатные Web Service делят лимит времени работы рабочего пространства и засыпают при простое. Бесплатный Render PostgreSQL действует 30 дней после создания. [Условия Render Free](https://render.com/docs/free)
