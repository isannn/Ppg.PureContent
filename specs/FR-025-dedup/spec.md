# FR-025: Кросс-источник дедуп

Статус: Approved

## Описание

Один и тот же контент приходит из разных источников: пост-репост
видео ↔ yt_video item; книга-пост ↔ book item; альбом-фото ↔
другой пост. Фича помечает `meta.duplicate_of` кросс-источниково
(по sha256/text-эквивалентности).

## Функциональные требования

- ФТ-1: `dedup [--source ID]` — находит items с одинаковым
  контентом: (a) по sha256; (b) по `normalized_text`-хэшу
  первого chunk'а (lower+strip+ws) для post/book без sha.
- ФТ-2: Канонический — минимальный id в группе; остальные →
  `meta.duplicate_of = <id>`, `meta.dup_group`.
- ФТ-3: `--dry` — печать групп без пометок.
- ФТ-4: Не трогаем: items уже с duplicate_of (не перебиваем),
  digest/album items (синтетика), items без chunks+sha.
- ФТ-5: `runs(kind='dedup')` со stats {groups, marked}.

## Критерии приёмки

- [ ] AC-1: `dedup --dry` показывает группы; `dedup` помечает
  `meta.duplicate_of` на неканоничных.
- [ ] AC-2: sha256-группы и text-группы обнаруживаются.
- [ ] AC-3: `pytest` зелёный.

## Out of scope

- Нечёткий дедуп (minhash/LSH) — точные совпадения только.
