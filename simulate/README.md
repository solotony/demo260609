# Симулятор метрик

CLI-приложение для тестирования Anomaly Detection Service: загрузка CSV, отправка метрик, отображение аналитики и алертов.

Документация API: [../docs/BEHAVIOR.md](../docs/BEHAVIOR.md), [../docs/EDGE_CASES.md](../docs/EDGE_CASES.md).

## Предварительные требования

1. Запущен API-сервис:

```bash
cd ..
source .venv/bin/activate
uvicorn app.main:app --reload
```

2. Установлены зависимости проекта (`httpx` уже в `requirements.txt`).

## Запуск

```bash
cd ..
python -m simulate.main
```

Опции:

| Флаг | Описание |
|------|----------|
| `--config PATH` | Путь к config.json (по умолчанию `simulate/config.json`) |
| `--base-url URL` | URL API (перекрывает config) |
| `--skip-live` | Только предзагрузка через `/data/batch`, без `/check` |

## Тестовые данные (CSV)

Формат: `метрика1,метрика2,...,метрикаN` — одна строка = один момент времени, timestamp назначает симулятор.

**Sparse CSV:** пустая ячейка = метрика **не отправляется** в этот момент. Пример:

```csv
latency_ms,error_rate,rps
680,0.126,320
680,,
,0.126,
,0.126,320
```

Строка 2 → только `latency_ms`; строка 3 → только `error_rate`; строка 4 → `error_rate` + `rps`.

### Предзагрузка (`/data/batch`)

| Файл | Назначение |
|------|------------|
| `data/preload_fraud-model.csv` | 50 точек стабильных метрик для z-score (window=20) и аналитики |
| `data/preload_recommender.csv` | 50 точек с положительной корреляцией latency ↔ error_rate |
| `data/preload_correlation-demo.csv` | 80 строк sparse-данных: метрики в разное время (exact vs bucket) |

### Живые данные (`/check`)

| Файл | Строка | Срабатывание |
|------|--------|--------------|
| `data/live_fraud-model.csv` | 3 | **z-score** — latency=180 при baseline ~120 |
| | 5 | **threshold lt** — error_rate=0.002 < 0.005 |
| | 7→8 | **rate_of_change** — rps 1500→2400 (+60%) |
| | 9 | **threshold gt** — latency=620 > 500 |
| `data/live_recommender.csv` | 1–5 | Нормальные точки без алертов |
| `data/live_correlation-demo.csv` | — | Продолжение sparse-паттерна для correlation-demo |

### correlation-demo — misaligned timestamps

Отдельный источник `correlation-demo` без правил. Метрики приходят **не одновременно** (sparse CSV). Симулятор вызывает `/analytics/correlations` с `alignment=exact` и `alignment=bucket` — наглядная разница: exact часто даёт мало пар, bucket восстанавливает корреляцию.

### threshold-demo — 3 цикла good → bad

Отдельный источник только с правилом `threshold gt 500` на `latency_ms`.

| Файл | Описание |
|------|----------|
| `data/preload_threshold-demo.csv` | 10 стабильных точек (baseline) |
| `data/live_threshold-demo.csv` | 3 цикла: 3 good → 1 bad (620, 680, 750) → 3 good |

Алерт работает как **триггер**: при плохих данных создаётся запись `open`, при нормализации —
отдельная запись `resolved` (в истории два события на эпизод). В `POST /check` поле `triggered`
возвращается при каждом срабатывании правила, но новый open-алерт создаётся только при открытии
эпизода. Фильтр `GET /alerts?status=open` показывает только активные эпизоды без закрытия.

## Правила (fraud-model)

| Тип | Метрика | Параметры |
|-----|---------|-----------|
| threshold | latency_ms | `gt`, 500 |
| threshold | error_rate | `lt`, 0.005 |
| rate_of_change | rps | max_change 50% |
| z-score | latency_ms | window=20, threshold=3.0 |

## Что выводит симулятор

1. Регистрация sources, metrics, rules
2. Предзагрузка CSV → `POST /data/batch`
3. Живые строки CSV → `POST /check` (с отметкой сработавших правил)
4. `GET /analytics/summary` — агрегаты по бакетам
5. `GET /analytics/correlations` — корреляция Пирсона (`exact` и `bucket` для correlation-demo)
6. `GET /alerts` — открытые алерты
