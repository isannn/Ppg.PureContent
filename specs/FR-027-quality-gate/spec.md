# FR-027: Quality gate — фильтрация мусорных tg-постов при импорте

Статус: Approved

## Описание

SubScope-импорт тащит всё: `[service] MessageAction*`-системки,
односимвольные посты, ссылки-без-текста, мусор. Фича — quality
gate при `import subscope`: фильтрация по правилам до вставки.

## Функциональные требования

- ФТ-1: `import subscope` фильтрует посты: drop `[service]*`,
  drop text <20 символов без медиа, drop чистый url-only пост.
- ФТ-2: Фильтры — функция `is_noisy(post) -> reason|None`
  (pure, тестируемая).
- ФТ-3: Stats: `imported`, `dropped`, `drop_reasons{cause:n}`.
- ФТ-4: Существующие items не чистим (при повторном импорте
  инкремент работает); gate применяется только к новым.

## Критерии приёмки

- [ ] AC-1: повторный `import subscope` → dropped=0 (всё уже);
  `is_noisy` на фикстурах — service/short/url detected.
- [ ] AC-2: `runs(kind='import')` со stats включая drop_reasons.
- [ ] AC-3: `pytest` зелёный.
