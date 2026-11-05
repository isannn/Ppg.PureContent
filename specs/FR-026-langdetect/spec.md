# FR-026: Lang-detect на chunks

Статус: Approved

## Описание

`items.lang` сейчас честный только у video (из yt-dlp); у post/
book — по дефолту 'ru'. Потребителям нужен точный lang для
выборки. Фича детектит язык по тексту первого chunk'а и
заполняет `items.lang` + `meta.lang_detect`.

## Функциональные требования

- ФТ-1: `lang [--source ID] [--limit N] [--force]` — для items
  без `meta.lang_detect`: берёт первый chunk, детектит язык,
  пишет `items.lang` (если NULL/дефолт) + `meta.lang_detect=
  {lang, confidence}`.
- ФТ-2: Детекция — без внешних lib: эвристика по char-set
  (кириллица→ru, латиница→en, смешанный→ru/en по доле) +
  частоты stop-words. Достаточно для ru/en.
- ФТ-3: `--force` — перезаписать meta.lang_detect и lang.
- ФТ-4: `runs(kind='lang')` со stats {detected, ru, en, other}.

## Критерии приёмки

- [ ] AC-1: `lang` на post-items → `items.lang`/`meta.lang_detect`
  заполнены; повтор — skip.
- [ ] AC-2: ru/en корректно распознаются на смешанном корпусе.
- [ ] AC-3: `pytest` зелёный.

## Out of scope

- >2 языков (ru/en only); langdetect-библиотека (dep).
