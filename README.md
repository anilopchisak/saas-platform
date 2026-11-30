# Учебная SaaS-платформа на Flask

Лабораторная работа, вариант 12. Tenants управляет организациями. Subscriptions хранит тарифы и подписки.
Usage учитывает вызовы API, ведёт историю и выдаёт сводку по квоте. PostgreSQL хранит данные каждого сервиса в отдельной базе.
Compose создаёт базы и роли при первом запуске, а Alembic применяет миграции всех трёх сервисов
перед запуском их HTTP-серверов.

## Схема сервисов

```text
Клиент -> Tenants       -> tenants_db
Клиент -> Subscriptions -> subscriptions_db
Клиент -> Usage         -> usage_db

Subscriptions -> Tenants        проверка организации при оформлении
Usage         -> Tenants        проверка статуса организации
Usage         -> Subscriptions  получение периода и квоты
```

Стрелки между сервисами обозначают HTTP. Сервисы подключаются к своим базам
под отдельными ролями PostgreSQL.

## Запуск

```sh
docker compose up --build
```

Сервисы доступны на `127.0.0.1` и портах `8001` (Tenants), `8002`
(Subscriptions), `8003` (Usage). Базовые настройки заданы в Compose. Чтобы
изменить учебные параметры, скопируйте `.env.example` в `.env` до первого запуска.
Инициализация PostgreSQL использует настройки при создании тома. При повторном
запуске данные сохраняются, а Alembic применяет только новые миграции.

### Swagger UI

- [Tenants](http://127.0.0.1:8001/docs/) - организации.
- [Subscriptions](http://127.0.0.1:8002/docs/) - тарифы и подписки.
- [Usage](http://127.0.0.1:8003/docs/) - события, история и сводка.

Выберите операцию, нажмите **Try it out**, заполните параметры и нажмите
**Execute**. У каждого сервиса исходная спецификация OpenAPI доступна по
`/openapi.json`. Для внутреннего маршрута Subscriptions используйте
**Authorize** и введите значение `SUBSCRIPTIONS_INTERNAL_TOKEN`.

### Переменные окружения

| Переменная | Назначение |
|---|---|
| `TENANTS_PORT`, `SUBSCRIPTIONS_PORT`, `USAGE_PORT` | Порты на компьютере, по умолчанию 8001, 8002 и 8003 |
| `POSTGRES_PASSWORD`, `TENANTS_PASSWORD`, `SUBSCRIPTIONS_PASSWORD`, `USAGE_PASSWORD` | Пароли PostgreSQL для инициализации тома |
| `DATABASE_URL` | Адрес собственной базы каждого сервиса, задан в Compose |
| `TENANTS_SERVICE_URL`, `SUBSCRIPTIONS_SERVICE_URL` | Внутренние адреса сервисов, заданы в Compose |
| `REQUEST_TIMEOUT_SECONDS` | Таймаут HTTP-вызова, по умолчанию 2 секунды |
| `SUBSCRIPTIONS_INTERNAL_TOKEN` | Общий токен Usage и внутреннего маршрута Subscriptions |

### Демонстрация

После запуска сервисов выполните:

```sh
uv sync --locked
uv run --locked python scripts/demo.py
```

Скрипт создаёт две учебные организации, тариф на 1000 вызовов и подписки
с актуальными датами. Затем выполняет два списания на 600 и 300, получает
`409 QUOTA_EXCEEDED` на запрос ещё 200 и повторяет первое событие. Итог
первой организации: расход 900, остаток 100. У второй расход 0 и остаток 1000.
Для нестандартных портов используйте параметры `--tenants-url`,
`--subscriptions-url` и `--usage-url`.

Скрипт выводит `X-Correlation-ID` первого списания. Этот же идентификатор
можно найти в журналах всех трёх сервисов:

```sh
docker compose logs --no-color tenants subscriptions usage | rg 'demo-ИД_ИЗ_ВЫВОДА'
```

Клиент может передать `X-Correlation-ID` длиной до 64 символов. Допустимы
латинские буквы, цифры, точка, дефис и подчёркивание. Первый символ должен
быть буквой или цифрой. Flask создаёт новый ID, если заголовок отсутствует
или не проходит проверку. Журнал содержит метод, шаблон маршрута, HTTP-статус
и время обработки. При отказе зависимости также записываются её имя и код ошибки.

## Пример работы с организациями

```sh
curl http://127.0.0.1:8001/health
curl -i http://127.0.0.1:8001/api/v1/tenants \
  -H 'Content-Type: application/json' \
  -d '{"tenant_slug":"company-test-001","display_name":"Учебная компания"}'
curl http://127.0.0.1:8001/api/v1/tenants
curl http://127.0.0.1:8001/api/v1/tenants/1
curl -X PATCH http://127.0.0.1:8001/api/v1/tenants/1/status \
  -H 'Content-Type: application/json' -d '{"status":"suspended"}'
```

В запросах по ID используйте идентификатор из ответа на создание. По умолчанию
новая организация активна. Поддерживаются `active`, `suspended`, `closed`.
Дубликат кода даёт `409`, неизвестный ID даёт `404`, недопустимый статус даёт `400`.

## Тарифы и подписки

Subscriptions слушает порт 8002. Для оформления укажите ID существующей
организации из Tenants и код тарифа. Используйте даты с часовым поясом,
охватывающие текущее время, если хотите сразу прочитать действующую подписку.

```sh
curl -i http://127.0.0.1:8002/api/v1/plans \
  -H 'Content-Type: application/json' \
  -d '{"code":"TEAM-TEST","name":"Учебный тариф","included_api_calls":1000,"price_minor":199000,"currency":"RUB"}'

# Подставьте актуальные границы периода и ID из Tenants.
curl -i http://127.0.0.1:8002/api/v1/subscriptions \
  -H 'Content-Type: application/json' \
  -d '{"tenant_id":1,"plan_code":"TEAM-TEST","current_period_start":"2026-11-01T00:00:00Z","current_period_end":"2026-12-01T00:00:00Z"}'
```

Тариф читается через `GET /api/v1/plans/{code}`, подписка через
`GET /api/v1/subscriptions/{id}`. Для отмены используйте
`POST /api/v1/subscriptions/{id}/cancel`. Внутренний
`GET /internal/v1/tenants/{tenant_id}/active-subscription` требует
`X-Internal-Token` со значением `SUBSCRIPTIONS_INTERNAL_TOKEN`.
Учебное значение по умолчанию предназначено для локального Compose.

Подписка хранит свою копию квоты. Период включает начало и исключает конец.
Для учёта вызовов подходят `trialing` и `active` в текущем периоде.
`past_due`, отмена и истечение срока исключают подписку из внутренней выдачи.
Отмена завершает действие сразу. Прежний период остаётся закреплён за отменённой
подпиской, а следующий может начинаться ровно в момент окончания предыдущего.
Недоступность Tenants при оформлении даёт `503`, пересечение периодов даёт `409`.

## Учёт вызовов API

Usage слушает порт 8003. Оформите действующую подписку, затем подставьте ID
организации, новый UUID события и время в пределах её расчётного периода.

```sh
curl -i http://127.0.0.1:8003/api/v1/usage-records \
  -H 'Content-Type: application/json' \
  -d '{"usage_id":"59e558c3-403c-451a-a37e-fc3da4d749ec","tenant_id":1,"metric":"api_calls","quantity":25,"occurred_at":"2026-11-30T07:00:00Z"}'
curl -i http://127.0.0.1:8003/api/v1/tenants/1/usage-summary
curl -i 'http://127.0.0.1:8003/api/v1/tenants/1/usage-records?limit=50&offset=0'
curl -i 'http://127.0.0.1:8003/api/v1/usage-records/59e558c3-403c-451a-a37e-fc3da4d749ec?tenant_id=1'
```

Первый успешный запрос возвращает 201, точный повтор возвращает 200 с
исходным результатом. Изменение данных принятого события и превышение квоты
возвращают 409. Недоступность зависимости возвращает 503. При превышении
квоты событие и изменение счётчика откатываются. Для нового списания требуется
активная организация и подписка, разрешающая учёт в текущем периоде.

Сводка относится к действующей подписке и возвращает 404 при её отсутствии.
История доступна после отмены подписки и блокировки организации. Для чтения
записи обязательно передать её `tenant_id`. В этой локальной лабораторной
идентификатор задаёт область выборки. Публичные маршруты предназначены для
локального демонстрационного доступа. Для публичного развёртывания потребуется
аутентификация и проверка доступа пользователя к организации.

## Локальные проверки

```sh
uv sync --locked
source .venv/bin/activate
pytest
ruff check .
```

Модульные тесты используют SQLite в памяти или заглушки. Для интеграционных
проверок запустите Compose c PostgreSQL и выполните:

```sh
SAAS_RUN_INTEGRATION=1 pytest -q -s tests/integration/test_usage_postgres.py
```

Тесты создают учебные записи. Адреса можно переопределить через
`TEST_TENANTS_URL`, `TEST_SUBSCRIPTIONS_URL` и `TEST_USAGE_URL`.
Для остановки сервисов выполните `docker compose down`.

### Полная проверка на отдельном стеке

Этот прогон включает остановку зависимостей и перезапуск PostgreSQL и приложений.
Используйте отдельное имя Compose, чтобы не прерывать текущий стек.

```sh
export SAAS_COMPOSE_PROJECT=saas-platform-check SAAS_RUN_INTEGRATION=1
export TENANTS_PORT=18201 SUBSCRIPTIONS_PORT=18202 USAGE_PORT=18203
export TEST_TENANTS_URL=http://127.0.0.1:18201
export TEST_SUBSCRIPTIONS_URL=http://127.0.0.1:18202
export TEST_USAGE_URL=http://127.0.0.1:18203
docker compose -p "$SAAS_COMPOSE_PROJECT" up --build -d
docker compose -p "$SAAS_COMPOSE_PROJECT" ps -a
uv run --locked pytest -q -s
docker compose -p "$SAAS_COMPOSE_PROJECT" down
```

Перед тестами дождитесь ответов `200` от всех трёх `/health`. Для повторного
запуска с пустой базой выберите новое имя проверочного проекта. На основном
стеке с уже собранными образами можно запустить `docker compose up -d --no-build`.
