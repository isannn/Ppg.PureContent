# FR-005: технический план

## Подход

Новый пакет `purecontent/summarize/`: `llm.py` (OpenAI-совместимый
клиент на stdlib urllib) и `summarize.py` (clean_text, секционер,
промпты, оркестрация item+resume). БД-helpers в `db.py`, команда
`summarize` в `cli.py`, `llm_base_url`/`llm_api_key` в `config.py`.
Паттерны FR-003/004: ItemResult, run-цикл, lazy import в cli,
per-item failure не роняет прогон.

### LLM-клиент (llm.py)

`chat_complete(base_url, api_key, model, messages, timeout=300,
retries=1) -> str` — `POST {base}/chat/completions`,
`{"model", "messages", "temperature": 0.3}`, bearer при ключе,
json via `urllib.request`; 1 retry на URLError/HTTP 5xx/timeout;
иначе `SummarizeError` с чистым текстом (без traceback тела 4xx —
первая строка).

### Пайплайн (summarize.py)

- `SECTION_CHARS = 12000` — окно секции по сумме длин chunk-текстов.
- `clean_text(text)` — убрать `♪`, `[Music]`/`[музыка]`-маркеры,
  остаточные `<...>`-теги; `-\n` → склейка слова (де-hyphenation);
  whitespace → один пробел. Чистая функция.
- `section_chunks(chunks, max_chars) -> list[str]` — жадная
  группировка последовательных chunk-текстов в секции.
- Промпты (в коде, видео-шаблон): `SECTION_SYSTEM` («конспект
  секции лекции: тезисы, термины, без воды») + `ITEM_SYSTEM`
  («структурированная выжимка видео: заголовок, 5-10 тезисов,
  ключевые термины, вывод»); язык ответа из `items.lang`
  (default ru). `{text}`/`{lang}` подстановки; промпт кладётся в
  `summaries.prompt` (system+user конкат).
- `missing_seqs(n_sections, existing)` — diff для resume.
- `summarize_item(conn, item, config)`:
  1. chunks = `db.get_transcript_chunks(item_id)` → тексты
     (clean_text на склейке секции, не на каждом cue);
  2. sections = section_chunks; existing =
     `db.existing_section_seqs(item_id)` — считаем только
     missing (resume по факту seq в БД);
  3. per-section: prompt → chat_complete → `db.insert_summary
     (level='section', seq)` (upsert, per-section коммит);
  4. итог: все section-тексты → item prompt →
     `insert_summary(level='item', seq=0)`;
  5. `db.mark_item_summarized` — status='summarized',
     meta `{"summary": {"model":…, "sections":N}}`.
  Исключение → `db.patch_item_meta({"summary":{"error":…}})` +
  failed-результат (status item не трогаем — auto-retry).
- `run_summarize(conn, config, item_id, source_id, limit, force)` —
  `LLM_MODEL` пуст → SummarizeError сразу; `--force` →
  `db.delete_item_summaries(item)` до пересчёта; stats
  {items_done, items_failed, sections_total}.

### БД (db.py)

- `items_for_summarize(conn, item_id, source_id, limit, force)` —
  `status='extracted'` (+ `'summarized'` при force), EXISTS
  transcript-chunks; без force — NOT EXISTS `level='item'` summary.
- `get_transcript_chunks(conn, item_id)` — seq, text по порядку.
- `existing_section_seqs(conn, item_id) -> set[int]`.
- `insert_summary(conn, item_id, level, seq, model, prompt, text)` —
  `ON CONFLICT (item_id, level, seq) DO UPDATE`, коммит на строку.
- `delete_item_summaries(conn, item_id)` — для --force.
- `mark_item_summarized(conn, item_id, meta_patch)` —
  status='summarized' + `meta || patch`.
- `patch_item_meta(conn, item_id, patch)` — generic `meta || patch`
  (переиспользуется для summary.error).

### CLI / config

- `cli.py`: top-level `summarize` subparser
  (`--item/--source/--limit/--force`) → `run_start('summarize')` →
  `run_summarize` → `run_finish`; exit 1 при полном фейле.
- `config.py`: `llm_base_url` (env `LLM_BASE_URL`, default
  `http://localhost:11434/v1`), `llm_api_key` (env `LLM_API_KEY`).
- `.env.example`: `# LLM_BASE_URL=http://localhost:11434/v1`,
  `# LLM_API_KEY=`.

## Затрагиваемые компоненты

```
purecontent/
├── summarize/
│   ├── llm.py             # chat_complete (urllib, retry, SummarizeError)
│   └── summarize.py       # clean_text, section_chunks, prompts,
│                          #  summarize_item, run_summarize
├── db.py                  # +items_for_summarize, +get_transcript_chunks,
│                          #  +existing_section_seqs, +insert_summary,
│                          #  +delete_item_summaries, +mark_item_summarized,
│                          #  +patch_item_meta
├── cli.py                 # +summarize command
├── config.py              # +llm_base_url, +llm_api_key
├── .env.example
tests/
└── test_summarize.py      # clean_text, sectioner, missing_seqs, prompts,
                           #  chat_complete с замоканным urllib
```

## Зависимости

- Новых pip-зависимостей нет (urllib из stdlib).
- Живой AC: локальная Ollama `localhost:11434` + модель
  (`LLM_MODEL`, напр. `qwen2.5:14b`) — есть в .env.example;
  проверить наличие модели перед прогоном.

## Риски / открытые вопросы

- Длинные видео → 20-30 секций → десятки запросов к локальной
  модели — минуты; нормально, resume покрывает обрывы.
- Качество секционера простое (по символам, без семантики) —
  принято, уточнение промптов/окон по факту качества выжимок.
- Ollama context window модели — секция 12к символов ≈ 3-4к токенов
  русского текста, влезает в 32k-контексты; при усечении —
  уменьшить SECTION_CHARS.
