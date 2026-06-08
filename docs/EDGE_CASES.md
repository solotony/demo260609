# Edge-cases

Справочник граничных случаев и ожидаемого поведения API.

| # | Сценарий | Поведение |
|---|----------|-----------|
| 1 | Ошибка в `/check` до commit | Rollback: точка и алерты не сохраняются |
| 2 | Битые `params` при `POST /rules` | **422** `invalid_rule_params` |
| 3 | `bucket=0h` / `0m` / `0d` | **400** `invalid_bucket` |
| 4 | `window=0` в z-score rule | **422** `invalid_rule_params` |
| 5 | Retry `/check` с тем же timestamp | Upsert: одна точка, правила переоцениваются |
| 6 | `GET /alerts` без status | Полная история; поле `active` показывает актуальность open-записей |
| 7 | `status=foo` | **422** (validation error) |
| 8 | `from > to` | **400** `invalid_time_range` |
| 9 | Дубликаты timestamp в correlation | Last-wins при построении рядов |
| 20 | Метрики в разное время (exact) | `correlation: null`, `reason: insufficient_pairs` |
| 21 | Метрики в разное время (bucket) | Корреляция по avg в общих бакетах |
| 22 | Константный ряд в correlation | `correlation: null`, `reason: zero_variance` |
| 23 | `alignment=bucket` без `bucket` | Авто-подбор бакета по `target_buckets` (default 100) |
| 10 | `value=NaN` / `Inf` | **422** (validation error) |
| 11 | rate_of_change ровно на пороге (50% при max=50) | **Не алерт** (строго `>`) |
| 12 | threshold: `value == threshold` | **Не алерт** (строго `>` для `gt`) |
| 13 | z-score: `\|z\| == threshold` | **Не алерт** (строго `>`) |
| 14 | z-score: `< N` точек или `std == 0` | Правило пропускается |
| 15 | rate_of_change: нет previous или `previous == 0` | Правило пропускается |
| 16 | Дублирующиеся правила на source+metric | Допустимо: N правил → до N алертов |
| 17 | Batch: два point с одним timestamp | Last-wins, оба counted as accepted |
| 18 | `POST /data` с duplicate timestamp | IntegrityError (используйте `/check` для upsert) |
| 19 | Повреждённый JSON в `rule.params` (БД) | **500** `invalid_rule_params` при `/check` |

## Границы правил (строгое сравнение)

| Правило | Условие алерта |
|---------|----------------|
| threshold `gt` | `value > threshold` |
| threshold `lt` | `value < threshold` |
| z-score | `\|value - mean\| / std > threshold` |
| rate_of_change | `\|current - prev\| / prev > max_change_percent / 100` |

## z-score: окно

- Окно = последние N точек **после** сохранения текущей (текущая включена).
- `previous` для rate_of_change: `(timestamp desc, id desc)`; при равных timestamp — tie-break по `id`.

## Коды ошибок

| code | HTTP | Когда |
|------|------|-------|
| `future_timestamp` | 400 | timestamp > now |
| `stale_timestamp` | 400 | timestamp < last в серии (/check) |
| `invalid_time_range` | 400 | from > to |
| `invalid_bucket` | 400 | неверный bucket или N < 1 |
| `invalid_rule_params` | 422 / 500 | невалидные params (422 при создании, 500 при повреждённых данных в БД) |
| `invalid_metrics_count` | 400 | correlations ≠ 2 метрик |
| `source_not_found` | 404 | неизвестный source |
| `metric_not_found` | 404 | неизвестная metric |
| `source_already_exists` | 409 | дубликат source |
| `metric_already_exists` | 409 | дубликат metric |
