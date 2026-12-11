# Защита лабораторной №5. Victoria21883

Для демонстрации нужны репозиторий проекта, два публичных HTTPS-адреса из Render и минимум два успешных релиза для показа отката. [GitHub Actions](https://github.com/Victoria21883/fastapi-auth-task5/actions) · [Настройка окружений](docs/LAB5.md)

## 1. Сделать push

В локальном клоне выполните `git switch main` и `git pull --ff-only`. Добавьте в README небольшое изменение, сохраните его и выполните:

```bash
git add README.md
git commit -m "Document the release check"
git push origin main
git rev-parse HEAD
```

В GitHub Actions откройте запуск нового коммита. Скажите, что событие `push` запустило pipeline и SHA из терминала связывает код, тесты и деплой.

## 2. Показать сборку и юнит-тесты

Раскройте **Build and unit tests**. Покажите сборку двух Docker-образов и число прошедших тестов из лога. Объясните, что на этом этапе проверяются JWT, пароли и логика выпуска.

## 3. Показать деплой на staging

Раскройте **Deploy to public staging**. Покажите тестовый адрес и SHA в строке `Deploying … to staging at …`. Workflow ждёт `HTTP smoke checks passed for …` перед интеграцией.

## 4. Показать интеграционные проверки

Откройте **Integration tests against staging**. Покажите тестовый адрес в строке `Testing … at …` и результат HTTP-тестов. Расскажите про регистрацию `201`, вход и защищённый запрос `200`, отказ без JWT `401`, ротацию refresh и выход `204`. Следом покажите результаты регрессии и метрики staging.

## 5. Показать production и мониторинг

В **Deploy and verify production** найдите SHA. Он совпадает с тем, что был на staging. Подставьте фактические адреса из Render и выполните:

```bash
curl -i https://ВАШ-STAGING.onrender.com/health
curl -i https://ВАШ-PRODUCTION.onrender.com/health
curl https://ВАШ-PRODUCTION.onrender.com/metrics
```

В PowerShell используйте `curl.exe`. Покажите `200`, `status: ok` и один SHA в обоих заголовках `X-App-Revision`. В метриках покажите счётчик `5xx` и откройте **Metrics** в Render, чтобы показать CPU и память. Скажите, что при провале интеграции production не запускается.

## 6. Показать откат

Выберите ранее подтверждённый SHA из истории Victoria21883. В **Actions → Lab 5 CI/CD → Run workflow** передайте его в `rollback_sha` для ветки `main`. После зелёного задания отката вновь откройте production `/health` и покажите восстановленный SHA. Объясните, что Redis и PostgreSQL остаются подключёнными, а код возвращается к предыдущему проверенному коммиту.
