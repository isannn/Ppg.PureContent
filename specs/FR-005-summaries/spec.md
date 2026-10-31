# FR-005: LLM-выжимки (map-reduce summaries)

Статус: Approved

## Описание

Summarize-шаг: для items с транскриптом (`status='extracted'`,
chunks есть) строим выжимку через LLM. Провайдер — OpenAI-совместимый
endpoint по env: локальная Ollama (`/v1`) или внешний API — один код
(`LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`).

Map-reduce: transcript-chunks группируются в секции (~12к символов),
каждая секция саммарится (`summaries.level='section'`, seq), затем из
секционных саммари собирается итоговая выжимка item'а
(`level='item'`, seq=0). Resume per-item: секции, уже лежащие в
`summaries`, не пересчитываются — прерванный прогон дозаписывает
недостающие seq.

Результат — конечный продукт каталога для InterviewGrocker /
CurriculumNova (FR-010 export).

## Функциональные требования

- ФТ-1: CLI `python -m purecontent summarize` с фильтрами как у
  extract: `--item ID`, `--source ID`, `--limit N`, `--force`
  (пересчитать все секции и итог item'а, удалив старые строки
  summaries item'а).
- ФТ-2: Выбор items: `status='extracted'`, есть transcript-chunks;
  без `--force` — только items без готового `level='item'` summary
  (resume-семантика: частично саммаренный item досчитывает
  недостающие секции).
- ФТ-3: LLM-провайдер по env:
  - `LLM_BASE_URL` (default `http://localhost:11434/v1`) — OpenAI-
    совместимый `POST /chat/completions`;
  - `LLM_API_KEY` (опционально, bearer);
  - `LLM_MODEL` — обязателен; не задан → чистый отказ команды.
  Ollama и OpenAI-совместимые API покрываются одним клиентом
  (stdlib `urllib`, таймаут, 1 retry на сетевые/5xx).
- ФТ-4: Текстовая очистка перед промптом: strip vtt-артефактов
  (теги, `♪`, `[Music]`-маркеры), схлопывание whitespace, де-
  hyphenation `-\n` (для будущих книжных чанков). Функция
  идемпотентна на чистом тексте.
- ФТ-5: Промпты — шаблоны в коде по `source_kind`/типу контента
  (пока один video-шаблон: секция → тезисы; итог → структурированная
  выжимка с заголовками). Язык ответа = `items.lang` (default ru).
  Использованный промпт сохраняется в `summaries.prompt`.
- ФТ-6: Map: секции из chunks — последовательные окна
  `~12000` символов (константа), `seq` секции по порядку; каждая
  секция → `summaries(level='section', seq, model, prompt, text)`.
  Reduce: тексты секций → итог → `summaries(level='item', seq=0)`.
- ФТ-7: Статусы: успех → `status='summarized'`; фейл LLM/сети →
  status не ломаем (остаётся 'extracted'), ошибка в
  `items.meta.summary.error` — следующий прогон подхватит без
  `--force` (auto-retry).
- ФТ-8: Аудит: один `runs(kind='summarize')` на команду, stats
  `{items_done, items_failed, sections_total}`; exit 1 только при
  полном фейле (как FR-003/004).

## Нефункциональные требования

- НФТ-1: Новых pip-зависимостей нет — LLM-клиент на stdlib
  `urllib.request` с JSON-телом.
- НФТ-2: Запись секций — per-section коммит (resume по факту
  строк в `summaries`, НФТ-3 FR-003-стиль); итог + статус item —
  отдельный коммит.
- НФТ-3: Тесты без сети/LLM/БД: секционер, clean_text, сборка
  промптов, resume-diff — чистые функции; HTTP замокан.
- НФТ-4: Прогресс в лог: item, секция i/N, итог; stdout — строка на
  item как в extract.

## Критерии приёмки

- [x] AC-1: item 1 → 1 section + item summary (qwen3:8b),
  `status='summarized'`, model/prompt записаны; item 4 → 7 секций,
  структурированная ru-выжимка.
- [x] AC-2: kill после 7/7 секций → re-run «0 to summarize»,
  досчитал только item-level (resume по seq в БД).
- [x] AC-3: `--force` пересчитал item 1 полностью; без `--force`
  summarized item 4 → «no items eligible» (fix: фильтр действует
  и при `--item`).
- [x] AC-4: LLM_BASE_URL на мёртвый порт → 1 retry → item остаётся
  'extracted' + `meta.summary.error`; `LLM_MODEL` пуст →
  SummarizeError/чистый отказ (unit + run-гейт).
- [x] AC-5: `pytest` — 98 зелёных без сети (urllib замокан).

## Out of scope

- OCR/vision-разбор кадров (кадры в промпт не идут — только текст).
- Стриминг ответов, batching запросов, оценка качества саммари.
- Промпты для книг/tg-постов — появятся с их extract-фичами
  (FR-007/008); шаблонная точка расширения уже есть.
