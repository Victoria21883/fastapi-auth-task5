# Соответствие Task4.docx

Выбран вариант **10**. Остальные дополнительные варианты не входят в объём реализации.

| Требование | Реализация |
|---|---|
| Регистрация, вход, обновление, выход | `auth_api.py`: register, login, refresh, logout |
| Защищённый маршрут через middleware | `JWTAccessMiddleware`, `/api/private/me` и `/api/private/data` |
| Access JWT 15 минут, HS256, секрет окружения | `jwt_security.py`: ACCESS_TTL, create_access, jwt.decode; `config.py`: JWT_SECRET |
| ID, имя, роли и type=access в payload | sub/name/roles/type при создании и проверке |
| Случайный refresh на 7 дней, только при входе/обновлении | random_token, REFRESH_TTL, pair; register/reset не выдают токены |
| Имя и bcrypt-пароль пользователя | Register.name/password; Users.create_local; hash_password |
| Не возвращать пароль | public_user использует белый список; ошибки валидации очищены |
| В БД SHA-256 refresh и срок | refresh_hash, refresh_expires |
| Один refresh; новый вход заменяет старый | Users.issue_refresh обновляет одну строку пользователя |
| Обновление сразу деактивирует предыдущий refresh | Атомарный Users.rotate_refresh с условным UPDATE |
| Повторный/истёкший refresh даёт 401 | REFRESH_INVALID, проверка текущего хеша и срока |
| Выход удаляет refresh-хеш | Users.clear_refresh |
| Middleware проверяет наличие, HS256, срок и тип | JWTAccessMiddleware |
| Различать истечение access | TOKEN_EXPIRED отдельно от TOKEN_INVALID/TOKEN_REVOKED |
| Вариант 10: код сброса с ограниченным сроком | RESET_TTL=600; письмо через SMTP/Mailpit; в БД хеш |
| Вариант 10: код принимается один раз | Users.reset_password: условный UPDATE с удалением кода в той же транзакции |

Дополнительно сброс пароля отзывает refresh и старые access через token_version. OAuth-пользователи предыдущего задания сохранены как внешние учётные записи без локального пароля; обязательный пароль применяется к новой локальной регистрации.
