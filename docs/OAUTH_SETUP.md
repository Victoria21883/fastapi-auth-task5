# OAuth-провайдеры в Task4

OAuth-часть сохранена из предыдущего задания. Эти настройки не нужны для проверки JWT и сброса пароля. Создайте `.env` командой `uv run python scripts/init_env.py`, затем внесите OAuth-ключи. После изменений выполните `docker compose up -d --force-recreate app`.

## 3. Callback URL: что и куда копировать

Callback — маршрут вашего приложения, на который провайдер возвращает браузер с одноразовым `code`. Это не адрес самого провайдера и не адрес `/good`.

| Провайдер | Кнопка входа | Redirect / callback URL в кабинете провайдера |
|---|---|---|
| Google | http://localhost:8000/auth/google/login | `http://localhost:8000/auth/google/callback` |
| GitHub | http://localhost:8000/auth/github/login | `http://localhost:8000/auth/github/callback` |
| Discord | http://localhost:8000/auth/discord/login | `http://localhost:8000/auth/discord/callback` |

Используйте одинаковый хост в браузере, `BASE_URL` и настройках провайдера. `localhost` и `127.0.0.1` — разные cookie-хосты. Не добавляйте завершающий `/` к callback URL. Адреса `http://app:8000` и `http://redis:6379` существуют внутри Docker, их нельзя регистрировать как callback для браузера.

Порт браузера по умолчанию — 8000. Если измените его, обновите mapping в `compose.yaml`, `BASE_URL` и все три callback URL. Порт внутри контейнера можно оставить 8000.

## 4. Регистрация OAuth-приложений

Названия пунктов интерфейса кабинетов могут меняться. Ниже указаны поля и значения, на которые опирается код. Ссылки ведут на официальные кабинеты и документацию.

### 4.1. Google

1. Откройте [Google Cloud Console](https://console.cloud.google.com/) и создайте или выберите проект.
2. Откройте **Google Auth Platform**. При первом использовании выполните начальную настройку приложения: название, support email, контакт разработчика.
3. В **Audience** выберите **External**, если вход нужен с обычных Google-аккаунтов. **Internal** применим только для пользователей соответствующей Google Workspace организации.
4. Для режима **Testing** добавьте аккаунты проверки в **Test users**. Используйте их при тестировании.
5. В **Data Access** настройте базовые OpenID-права: `openid`, `email`, `profile`. Приложение не запрашивает Drive, Gmail или Calendar.
6. В **Clients** создайте OAuth-клиент типа **Web application**.
7. В **Authorized redirect URIs** добавьте точно:

   ```text
   http://localhost:8000/auth/google/callback
   ```

8. Сохраните **Client ID** и **Client Secret** в `.env`:

   ```dotenv
   GOOGLE_CLIENT_ID=ваш-id.apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=ваш-client-secret
   ```

9. Пересоздайте `app` и нажмите «Войти через Google».

**Authorized JavaScript origins** для этого серверного потока не используется. Если поле заполнено для других компонентов, origin — `http://localhost:8000`, без пути callback.

Для публикации проверьте Audience, Branding и требования Google к вашему приложению; тестовый режим не предназначен для произвольной публичной аудитории. Исходный Google-секрет из учебного архива не используется. Если он ещё активен, отзовите его у владельца проекта.

Официально: [OAuth для серверных веб-приложений](https://developers.google.com/identity/protocols/oauth2/web-server), [OpenID Connect](https://developers.google.com/identity/openid-connect/openid-connect), [настройка Google Auth Platform](https://developers.google.com/identity/protocols/oauth2/production-readiness/brand-verification).

### 4.2. GitHub

1. Откройте [Developer settings → OAuth Apps](https://github.com/settings/developers).
2. Нажмите **New OAuth App** / **Register a new application**. Нужен тип **OAuth App**.
3. Заполните:

   | Поле | Значение для разработки |
   |---|---|
   | Application name | `FastAPI OAuth Lesson` |
   | Homepage URL | `http://localhost:8000` |
   | Authorization callback URL | `http://localhost:8000/auth/github/callback` |

4. Нажмите **Register application**.
5. Скопируйте **Client ID**. Выпустите **Client Secret** через **Generate a new client secret**, при необходимости подтвердите действие.
6. Запишите:

   ```dotenv
   GITHUB_CLIENT_ID=ваш-client-id
   GITHUB_CLIENT_SECRET=ваш-client-secret
   ```

7. Пересоздайте `app`, нажмите «Войти через GitHub» и подтвердите доступ.

Код запрашивает `read:user user:email`: профиль и email. Репозитории и право записи не запрашиваются. Email берётся из `/user/emails`, только если он основной и подтверждён. При отсутствии такого адреса вход остаётся возможным, в профиле будет «Не предоставлен».

Device Flow этому проекту не нужен. Для локальной и production-среды удобнее завести отдельные OAuth Apps и разные секреты.

Официально: [создание OAuth App](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/creating-an-oauth-app), [Authorization Code Flow и PKCE](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/authorizing-oauth-apps).

### 4.3. Discord

1. Откройте [Discord Developer Portal](https://discord.com/developers/applications).
2. Нажмите **New Application**, задайте название, подтвердите создание.
3. Выберите приложение, откройте **OAuth2**.
4. В разделе **Redirects** нажмите **Add Redirect**, укажите:

   ```text
   http://localhost:8000/auth/discord/callback
   ```

5. Сохраните изменения.
6. Скопируйте **Client ID**. В OAuth2 получите **Client Secret** — при необходимости через **Reset Secret** и подтверждение.
7. Запишите:

   ```dotenv
   DISCORD_CLIENT_ID=ваш-client-id
   DISCORD_CLIENT_SECRET=ваш-client-secret
   ```

8. Пересоздайте `app`, нажмите «Войти через Discord» и подтвердите разрешения.

Используется `identify email`. Не выбирайте `bot`, `guilds` или `applications.commands`. Для этого сценария не требуется добавлять бота на сервер, создавать invite link или использовать Bot Token. Client Secret берётся из OAuth2, а не из раздела Bot. Если доступна настройка **Public Client**, оставьте выключенной: здесь серверный клиент, который хранит секрет.

Ссылку входа приложение формирует самостоятельно: URL Generator не заменяет маршрут `/auth/discord/login`. Discord возвращает профиль через `/users/@me`; email может отсутствовать, признак `verified` показывается отдельно. Callback проверяет `iss=https://discord.com` и `state` до обмена кода.

Официально: [OAuth2 Discord](https://docs.discord.com/developers/topics/oauth2), [исходник официальной документации](https://github.com/discord/discord-api-docs/blob/main/developers/topics/oauth2.mdx).

