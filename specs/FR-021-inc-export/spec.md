# FR-021: Инкрементальный export — `--since` + consumer-форматы

Статус: Approved

## Описание

`export` сейчас — full dump: InterviewGrocker/CurriculumNova
тянут весь каталог каждый раз. Фича добавляет инкрементальный
режим по watermark + готовые форматы для потребителей.

## Функциональные требования

- ФТ-1: `export --since "ISO-dt"` — items с `updated_at > since`
  (или created_at > since для новых; берём GREATEST). Items
  без updated_at → created_at.
- ФТ-2: `--watermark <state.json>` — persistent-режим: читаем
  `last_export` из файла, экспортируем `--since last_export`,
  после успеха пишем `now()` обратно (atomic rename).
- ФТ-3: `--format json|ig|cn` — потребительские форматы:
  `json` — текущий дамп (default);
  `ig` (InterviewGrocker) — [{id, source_ref, published_at,
    text, summary}] — только post/album-items с chunk+summary,
    готовый к генерации вопросов;
  `cn` (CurriculumNova) — [{id, source_ref, title, lang,
    sections:[{seq,heading,text,summary}]}] — book/video items
    с chapter/transcript-чанками и section-саммари.
- ФТ-4: `--consumer NAME` — алиас `--format <name>` (читаемее).
- ФТ-5: `runs(kind='export')` stats: +items_exported, since,
  format.

## Нефункциональные требования

- НФТ-1: Детерминированность — тот же since → тот же дамп
  (ORDER BY id).
- НФТ-2: Watermark-файл — атомарная запись (tmp + rename);
  отсутствует → full-export поведение.
- НФТ-3: Форматы — стабильный контракт; changelog только в
  спеке-ревизии.
- НФТ-4: Тесты: build_dump форматов и since-фильтрация — pure.

## Критерии приёмки

- [ ] AC-1: `export --since <вчера>` → только новые items;
  `--watermark` → инкремент со второго прогона.
- [ ] AC-2: `--format ig` → post/album с text+summary;
  `--format cn` → book/video с sections.
- [ ] AC-3: `runs(kind='export')` со stats; `pytest` зелёный.

## Out of scope

- Webhook/push-нотификации (pull-модель остаётся).
- Версионирование схемы дампа (v1).
