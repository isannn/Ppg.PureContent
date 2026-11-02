# Планировщик — периодический `purecontent run`

`run` — один проход пайплайна (sync → scan → subscope → transcripts
→ frames → chapters → summarize). Не демон: периодичность
задаётся планировщиком ОС. Перекрытие прогонов блокируется
lock-файлом `media/.run.lock` (`--force` — обход).

## Windows Task Scheduler

```bat
schtasks /create /tn "PureContent run" /sc hourly /mo 2 ^
  /tr "\"D:\projects\ppg\Ppg.PureContent\.venv\Scripts\python.exe\" -m purecontent run" ^
  /sd "D:\projects\ppg\Ppg.PureContent"
```

Или через UI: Task Scheduler → Create Task → Trigger «ежечасно»,
Action `D:\projects\ppg\Ppg.PureContent\.venv\Scripts\python.exe`
с аргументом `-m purecontent run`, Start in `D:\projects\ppg\Ppg.PureContent`.

## cron (Linux)

```cron
0 */2 * * * cd /opt/Ppg.PureContent && .venv/bin/python -m purecontent run >> logs/run.log 2>&1
```

## Замечания

- `.env` подхватывается автоматически (load_dotenv из config) —
  рабочая директория должна быть корнем репо.
- `--limit N` ограничивает items на extract/summarize-стадиях —
  полезно для частых прогонов (например, `run --limit 10`).
- `--only transcripts,summarize` / `--skip frames` — точечные
  прогоны отдельных стадий.
- Зависший lock после убитого процесса: `run --force`.
