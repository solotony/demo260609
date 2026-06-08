# Anomaly Detection Service

REST API сервис для приёма метрик, детекции аномалий по правилам и аналитики.

Подробнее: [docs/BEHAVIOR.md](docs/BEHAVIOR.md), [docs/EDGE_CASES.md](docs/EDGE_CASES.md).

## Требования

- Python 3.11+

## Установка и запуск

```bash
cd тестовое
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

API документация: http://127.0.0.1:8000/docs

## Сущности

| Сущность | Описание |
|----------|----------|
| Source | Источник метрик (сервис): `fraud-model`, `recommender` |
| Metric | Тип метрики: `latency_ms`, `error_rate`, `rps` |
| DataPoint | Значение метрики с timestamp (unique: source + metric + timestamp) |
| Rule | Правило детекции для пары source + metric |
| Alert | Событие срабатывания: `status` = `open` или `resolved` (event log) |

## Эндпоинты

| Метод | Путь | Описание |
|-------|------|----------|
| POST | `/sources` | Зарегистрировать источник |
| POST | `/metrics` | Зарегистрировать метрику |
| POST | `/data` | Записать одну точку (без детекции) |
| POST | `/data/batch` | Записать до 1000 точек (partial accept) |
| GET | `/data` | Получить точки за период |
| POST | `/rules` | Создать правило |
| GET | `/rules` | Список правил источника |
| POST | `/check` | Проверить точку, upsert + алерты |
| GET | `/alerts` | История алертов |
| GET | `/analytics/summary` | Агрегаты по временным бакетам |
| GET | `/analytics/correlations` | Корреляция Пирсона между 2 метриками (`alignment=exact\|bucket`) |

## Модель алертов

Алерты — **event log**, не mutable state:

1. Аномалия → новая запись `status=open`
2. Нормализация → новая запись `status=resolved` (старая open остаётся в истории)
3. Повторная аномалия → новый open-эпизод

- `GET /alerts?status=open` — только **активные** эпизоды (без последующего resolved)
- `GET /alerts` без фильтра — полная история; поле `active` показывает, актуален ли open
- `POST /check` → `triggered` при каждом срабатывании, но новый open создаётся только при открытии эпизода

## Правила детекции

Сравнения **строгие** (`>`, не `>=`).

### threshold
```json
{"operator": "gt", "value": 500}
```
Алерт если `value > 500` (или `<` для `lt`). Ровно на пороге — не алерт.

### z-score
```json
{"window": 100, "threshold": 3.0}
```
Mean/std по последним N точкам (включая текущую). Алерт если `|value - mean| / std > threshold`.
Пропускается при `< N` точках или `std == 0`. `window > 0`, `threshold > 0`.

### rate_of_change
```json
{"max_change_percent": 50}
```
Алерт если `|current - previous| / previous > 0.5`.
Пропускается если нет previous или `previous == 0`. Ровно 50% — не алерт.

`previous` — предыдущая точка по `(timestamp desc, id desc)`.

## Валидация timestamp

### POST /data
- Точки в любом порядке
- `timestamp > now` → **400** `future_timestamp`
- Duplicate timestamp → ошибка unique constraint (используйте `/check`)

### POST /data/batch
- Невалидные точки игнорируются, валидные сохраняются
- Duplicate timestamp в batch → last-wins
- Ответ **200**: `{accepted, skipped, skipped_details}`

### POST /check
- `timestamp > now` → **400** `future_timestamp`
- `timestamp < last_timestamp` серии → **400** `stale_timestamp`
- `timestamp == last_timestamp` → upsert (идемпотентный retry)
- Naive datetime → UTC

## Коды ошибок

| code | HTTP | Когда |
|------|------|-------|
| `future_timestamp` | 400 | timestamp > now |
| `stale_timestamp` | 400 | timestamp < last (/check) |
| `invalid_time_range` | 400 | from > to |
| `invalid_bucket` | 400 | неверный bucket или N < 1 |
| `invalid_rule_params` | 422 | невалидные params правила |
| `invalid_metrics_count` | 400 | correlations ≠ 2 метрик |
| `source_not_found` | 404 | неизвестный source |
| `metric_not_found` | 404 | неизвестная metric |
| `source_already_exists` | 409 | дубликат source |
| `metric_already_exists` | 409 | дубликат metric |

## Пример сценария

```bash
# 1. Регистрация
curl -X POST http://127.0.0.1:8000/sources -H "Content-Type: application/json" -d '{"name":"fraud-model"}'
curl -X POST http://127.0.0.1:8000/metrics -H "Content-Type: application/json" -d '{"name":"latency_ms"}'

# 2. Правило
curl -X POST http://127.0.0.1:8000/rules -H "Content-Type: application/json" -d '{
  "source": "fraud-model",
  "metric": "latency_ms",
  "type": "threshold",
  "params": {"operator": "gt", "value": 500}
}'

# 3. Проверка точки
curl -X POST http://127.0.0.1:8000/check -H "Content-Type: application/json" -d '{
  "source": "fraud-model",
  "metric": "latency_ms",
  "value": 620,
  "timestamp": "2024-06-01T12:00:00Z"
}'

# 4. Алерты
curl "http://127.0.0.1:8000/alerts?source=fraud-model&status=open"

# 5. Аналитика (после `python -m simulate.main` — from/to из вывода симулятора)
FROM="2026-06-08T14:12:23+00:00"
TO="2026-06-08T23:12:23+00:00"

curl -G "http://127.0.0.1:8000/analytics/summary" \
  --data-urlencode "source=correlation-demo" \
  --data-urlencode "metric=latency_ms" \
  --data-urlencode "from=${FROM}" \
  --data-urlencode "to=${TO}" \
  --data-urlencode "bucket=1h"

# exact (default) — sparse-данные: мало общих timestamp
curl -G "http://127.0.0.1:8000/analytics/correlations" \
  --data-urlencode "source=correlation-demo" \
  --data-urlencode "metrics=latency_ms,error_rate" \
  --data-urlencode "from=${FROM}" \
  --data-urlencode "to=${TO}" \
  --data-urlencode "alignment=exact"

# bucket — авто-подбор бакета (~100 пар), как вызывает симулятор
curl -G "http://127.0.0.1:8000/analytics/correlations" \
  --data-urlencode "source=correlation-demo" \
  --data-urlencode "metrics=latency_ms,error_rate" \
  --data-urlencode "from=${FROM}" \
  --data-urlencode "to=${TO}" \
  --data-urlencode "alignment=bucket" \
  --data-urlencode "target_buckets=100"

# bucket — явный размер вместо auto
curl -G "http://127.0.0.1:8000/analytics/correlations" \
  --data-urlencode "source=correlation-demo" \
  --data-urlencode "metrics=latency_ms,error_rate" \
  --data-urlencode "from=${FROM}" \
  --data-urlencode "to=${TO}" \
  --data-urlencode "alignment=bucket" \
  --data-urlencode "bucket=1h"
```

## Ограничения MVP

- Source/metric должны быть зарегистрированы до записи данных
- Timestamp в UTC; `now()` — серверное UTC-время
- `/data` и `/data/batch` **не запускают** правила — только `/check`
- Z-score использует последние N точек из БД после сохранения текущей
- Корреляция: default `alignment=exact` (точное совпадение timestamp); opt-in `alignment=bucket` с авто-подбором бакета (~100 пар); дубликаты → last-wins
- Analytics summary: пустые бакеты не возвращаются
- Дублирующиеся правила на одну пару source+metric допустимы
- `value` должен быть finite (не NaN/Inf)

## Тесты

```bash
pytest -v
```
