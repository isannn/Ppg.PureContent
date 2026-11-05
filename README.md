# PureContent

Извлечение контента с видеокурсов/плейлистов YouTube и из книг, выжимки
по ним. Единый каталог-БД `db_purecontent` — сердце системы: источники,
элементы и чанки контента для потребителей (InterviewGrocker,
CurriculumNova).

## Prereqs

- Python 3.11+
- PostgreSQL на `postgres-central-srv:5433` — центральный инстанс
  (`D:\projects\selfhosted\postgres`, `docker compose up -d`)

## Создание БД (один раз, админом центрального PG)

```sql
CREATE ROLE purecontent LOGIN PASSWORD '<password>';
CREATE DATABASE db_purecontent OWNER purecontent;
```

## Установка

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env   # заполнить PG_CONN и пр.
```

## Команды

```
python -m purecontent init-db    # применить db/schema.sql (идемпотентно)
python -m purecontent status     # коннект, список таблиц, счётчики строк
python -m purecontent sources add <url>   # видео/плейлист/канал → каталог
python -m purecontent sources list        # источники и счётчики items
python -m purecontent sources sync [id]   # дозаливка новых видео источников
python -m purecontent extract transcripts [--item ID] [--source ID] [--limit N] [--force]
                                          # субтитры/whisper → chunks (FR-003)
python -m purecontent extract frames [--item ID] [--source ID] [--limit N] [--force]
                                          # ключевые кадры → media (FR-004)
python -m purecontent sources set <id> --frames on|off   # opt-in источника на кадры
python -m purecontent summarize [--item ID] [--source ID] [--limit N] [--force]
                                          # map-reduce выжимки; +--kind post|digest (FR-016)
python -m purecontent digest [--source ID] [--date YYYY-MM-DD] [--force]
                                          # дневные дайджесты tg-каналов (FR-016)
python -m purecontent album [--source ID] [--force]
                                          # альбомы по grouped_id → kind='album' (FR-017)
python -m purecontent media register|pull [--source ID] [--limit N]
                                          # tg-медиа rows + pull из SUBSCOPE_MEDIA_DIR (FR-018)
python -m purecontent search "<query>" [--kind K] [--source ID] [--limit N]
                                          # FTS по chunks (tsvector, web /search) (FR-019)
# REST API (FR-020): web-сервер /api/v1/{status,sources,items,items/{id},search,summaries}
                                          # LLM map-reduce выжимки → summaries (FR-005)
python -m purecontent roots add|remove|list           # реестр библиотеки книг (FR-006)
python -m purecontent scan [root_id]                  # обход корней → book items
python -m purecontent extract chapters [--item ID] [--source ID] [--limit N] [--force]
                                          # главы книг → chunks (FR-007)
python -m purecontent extract ocr [--item ID] [--limit N] [--force]
                                          # OCR скан-книг через OCR_CMD (FR-013)
python -m purecontent extract frameocr [--item ID] [--limit N] [--force]
                                          # OCR кадров → media.meta.ocr_text (FR-014)
python -m purecontent import subscope [tg_source_id]  # посты tg-каналов → items/chunks (FR-008)
python -m purecontent export [--item|--source|--kind|--status|--limit] [-o FILE]
                                          # JSON-дамп каталога для потребителей (FR-010)
python -m purecontent retry [--kind K] [--source ID] [--item ID] [--stage S] [--dry]
                                          # сброс failed-итемов в new (FR-009)
python -m purecontent runs list [--kind K] [--status S] [--limit N]  # прогоны
python -m purecontent runs cleanup [--hours N]                       # закрыть stale running
python -m purecontent run [--only S] [--skip S] [--limit N] [--force] [--dry]
                                          # один проход пайплайна — для планировщика ОС (FR-011)
python -m purecontent web [--host 127.0.0.1] [--port 8765]  # веб-морда каталога (FR-012)
python -m purecontent --help
```

## Разработка

- Процесс: spec-driven (`specs/FR-xxx-*`), правила — в `AGENTS.md`
- Тесты: `pytest`
- Ветки: `main` / `dev` / `features/*` / `tasks/*`
