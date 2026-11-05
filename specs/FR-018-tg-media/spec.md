# FR-018: Медиа tg-постов — регистрация + pull + отдача

Статус: Approved

## Описание

4888 постов несут вложения (`meta.media` — photo/video/doc с
путями в SubScope-сторе). Каталог должен знать о них (media-rows),
уметь копировать файлы в `MEDIA_DIR` когда исходный стор
сконфигурирован (`SUBSCOPE_MEDIA_DIR`), и отдавать их через
web `/media/{id}`.

## Функциональные требования

- ФТ-1: `media register [--source ID]` — создаёт `media` rows
  `kind='post_media'` для post-items из `meta.media[]`: path =
  subscope-относительный (`<dialog_id>/<file>`), `t_ms=NULL`,
  `meta={mime,type,size,subscope_path,file_present:false}`.
  Идемпотентно (UNIQUE item_id+path).
- ФТ-2: `media pull [--source ID] [--limit N]` — копирует файлы
  из `SUBSCOPE_MEDIA_DIR/<subscope_path>` → `MEDIA_DIR/tg/<item_id>/
  <basename>`; обновляет row.path на новый + `file_present=true`,
  size_bytes. Миссинг-файлы → `meta.pull_error`, прогон не падает.
  `SUBSCOPE_MEDIA_DIR` не задан → чистый skip с сообщением.
- ФТ-3: Web `/media/{id}` уже отдаёт файлы по row.path — с
  pulled-файлами работает без изменений; на item-странице
  post-итема показываются `post_media` attachments как кадры
  (уже общий механизм).
- ФТ-4: `runs(kind='media')` со stats {registered, pulled,
  pull_errors}.
- ФТ-5: Альбомы (FR-017) — члены-альбомы тоже регистрируют медиа
  (post-items, на них же делаем register).

## Нефункциональные требования

- НФТ-1: Без новых зависимостей (shutil.copy2); батчи по source.
- НФТ-2: Медиа SubScope может отсутствовать — фича не ломается,
  rows фиксируют `file_present:false` для потребителей.
- НФТ-3: Новый env `SUBSCOPE_MEDIA_DIR` в `.env.example`.
- НФТ-4: Тесты: register-логика/mapping путей — pure с моками.

## Критерии приёмки

- [x] AC-1: `media register` → **3749 post_media rows** из 4888
  постов; повтор — `registered=0`, skipped_dup=3749.
- [x] AC-2: pull без dir → `skipped`; с тестовым стором →
  file `tg/6000/6505.jpg`, `file_present=true`; missing файлы →
  `pull_error`, прогон не падает.
- [x] AC-3: `runs(kind='media')` со stats; `pytest` — 172 зелёных.

## Out of scope

- Скачивание с Telegram (нет api-ид — файлы только из
  SubScope-стора).
- Media для album-items (файлы принадлежат post-членам).
