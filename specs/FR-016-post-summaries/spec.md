# FR-016: Саммари tg-постов — per-post + дайджесты

Статус: Approved

## Описание

Доводим tg-контент до выжимок: поштучные саммари постов
(`summarize --kind post`) и агрегированные дайджесты по каналу/дню
(`digest`). Целевой потребитель — InterviewGrocker: вопросы/тесты
в виде саммари постов и сводок дней.

## Функциональные требования

- ФТ-1: `summarize --kind post [--source ID] [--limit N]` —
  работает на существующем map-reduce: post items с
  post_text-chunk и без item-саммари подхватываются. Добавить
  фильтр `--kind` в команду (без него — как сейчас, video+book).
- ФТ-2: `digest [--source ID] [--all] [--date YYYY-MM-DD]` —
  для каждого (source, день) с ≥3 постами с текстом создаёт
  `items(kind='digest', ext_id='digest-<src>-<date>', kind='video'?
  нет — kind='digest')` с одним chunk `post_text` =
  конкатенация постов дня (по ~4к знаков, посты целиком, разделитель
  `\n\n---\n\n`); существующий digest-item пропускается
  (incremental по ext_id).
- ФТ-3: Digest-items обрабатываются обычным `summarize`
  (kind='digest' в той же eligibility) → `summaries` level=item —
  дайджест дня.
- ФТ-4: `runs(kind='digest')` со stats {digests_created,
  posts_covered}.
- ФТ-5: `--force` пересчитывает digest-items (замена chunks).

## Нефункциональные требования

- НФТ-1: Без новых зависимостей; конкатенация батчами по source.
- НФТ-2: Посты без текста (empty) не входят в дайджест.
- НФТ-3: Digest-items помечаются `meta={kind:'digest', source_day,
  post_count, msg_ids:[…]}` — для трассировки.
- НФТ-4: Тесты: сборка digest-текста/фильтры — чистые функции.

## Критерии приёмки

- [ ] AC-1: `summarize --kind post --limit 2` на живых постах →
  item-саммари (LLM); `digest --source <id>` → digest-items
  kind='digest' с конкатенированными постами.
- [ ] AC-2: повторный `digest` без новых постов → 0 создано;
  новые посты дня → новый digest-item (по ext_id).
- [ ] AC-3: `runs(kind='digest')` со stats; `pytest` зелёный.

## Out of scope

- Многоуровневые дайджесты (неделя/месяц) — день only в v1.
- Тематическая кластеризация постов.
