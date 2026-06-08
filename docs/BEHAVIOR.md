# Поведение API

Детальное описание контрактов эндпоинтов Anomaly Detection Service.

## POST /check — порядок операций

1. Resolve `source` и `metric` (404 если не зарегистрированы).
2. `validate_monotonic`: отклонить future и stale timestamp.
3. `upsert_data_point`: вставить или обновить точку по ключу `(source, metric, timestamp)`.
4. Оценить все правила для серии.
5. Создать/закрыть алерты.
6. Один `commit` на всю операцию; при ошибке — rollback (точка не сохраняется).

Ответ: `{ "triggered": [...] }` — правила, сработавшие на текущей точке.

### Идемпотентность

Повторный `POST /check` с тем же `(source, metric, timestamp)` **не создаёт вторую точку** — обновляет `value` и переоценивает правила. Retry безопасен.

### Timestamp

- `timestamp > now()` → **400** `future_timestamp`
- `timestamp < last_timestamp` серии → **400** `stale_timestamp`
- `timestamp == last_timestamp` → разрешён (upsert)
- Naive datetime трактуется как UTC

## POST /data

- Только запись точки, правила **не** запускаются.
- Порядок точек произвольный (monotonic не проверяется).
- `timestamp > now()` → **400** `future_timestamp`
- Unique constraint `(source, metric, timestamp)`: повторная запись с тем же timestamp → **500** (IntegrityError). Для retry используйте `/check`.

## POST /data/batch

Partial accept: невалидные точки пропускаются, валидные сохраняются.

**Причины skip** (`skipped_details`):

| reason | detail |
|--------|--------|
| `source_not_found` | source не зарегистрирован |
| `metric_not_found` | metric не зарегистрирован |
| `future_timestamp` | timestamp в будущем |

Дубликаты `(source, metric, timestamp)` в одном batch: **last-wins** (последнее значение сохраняется, обе точки считаются accepted).

Ответ **200**: `{ accepted, skipped, skipped_details }`. До 1000 точек.

## GET /data

Query: `source`, `metric`, `from`, `to`.

- `from > to` → **400** `invalid_time_range`
- Точки в диапазоне `[from, to]` включительно, по возрастанию timestamp.

## POST /rules

`params` валидируются по типу правила:

| type | params schema | constraints |
|------|---------------|-------------|
| `threshold` | `{ operator, value }` | `operator`: `gt` \| `lt`; `value`: finite float |
| `z-score` | `{ window, threshold }` | `window > 0`, `threshold > 0` |
| `rate_of_change` | `{ max_change_percent }` | `>= 0` |

Невалидные params → **422** `invalid_rule_params`.

## GET /alerts

Query: `source?`, `status?`, `from?`, `to?`.

- `status` — только `open` или `resolved` (иначе **422**)
- `status=open` — только **активные** эпизоды (без закрытых)
- Без фильтра — полная история событий
- Поле `active: bool` — `true` только для open-записей без последующего resolved

## GET /analytics/summary

- `bucket`: `{N}m`, `{N}h`, `{N}d` где **N >= 1**
- Невалидный формат или `N=0` → **400** `invalid_bucket`
- `from > to` → **400** `invalid_time_range`
- Возвращаются только бакеты с данными (пустые интервалы omitted)
- Floor к UTC epoch

## GET /analytics/correlations

Query: `source`, `metrics` (ровно 2 через запятую), `from`, `to`, `alignment` (`exact` | `bucket`, default `exact`), `bucket?`, `target_buckets?` (default 100).

### alignment=exact (default)

- Корреляция Пирсона по **точному совпадению** timestamp
- `correlation: null`, `reason: insufficient_pairs` если < 2 общих timestamp
- Дубликаты timestamp в одной метрике: last-wins

### alignment=bucket

- Агрегация каждой метрики в бакеты (`avg`, как в summary)
- Пары — бакеты, где обе метрики имеют данные
- `bucket` — явный размер (`1h`, `15m`…); если не задан — авто-подбор по `target_buckets` (default 100) из набора `1m…1d`
- `correlation: null`, `reason: zero_variance` если std одного ряда = 0

### Ответ

```json
{
  "source": "fraud-model",
  "metrics": ["latency_ms", "error_rate"],
  "from": "...",
  "to": "...",
  "correlation": 0.82,
  "alignment": "bucket",
  "paired_points": 47,
  "reason": null,
  "bucket": "15m",
  "target_buckets": 100
}
```

`target_buckets` возвращается только при авто-подборе бакета; `bucket` — только при `alignment=bucket`.

## Модель алертов (event log)

```
[open @ t1, value=150]  ──resolve──>  [resolved @ t2, value=50]
                                              │
                                              └── новый эпизод ──> [open @ t3, value=200]
```

- При срабатывании правила создаётся запись `status=open`.
- При нормализации — **новая** запись `status=resolved`; старая open остаётся в БД.
- `GET /alerts?status=open` фильтрует неактивные open через `is_active_open_alert`.
- `POST /check` возвращает `triggered` при каждом срабатывании, но новый open создаётся только при открытии эпизода.
