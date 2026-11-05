# FR-022: технический план

## Подход

`purecontent/install.py` — сборка и исполнение `schtasks`
(Windows) / crontab-строки (Linux) через `subprocess`.
Pure-функции для построения команды — тестируем без регистрации.

### install.py

- `schtasks_cmd(name, schedule, time_str, workdir) -> list[str]` —
  `["schtasks","/Create","/TN",name,"/SC",<sched>,"/ST",time,
   "/TR",f'{workdir}\\.venv\\Scripts\\python.exe -m purecontent run',
   "/F"]`; schedule daily|hourly|weekly → /SC DAILY|HOURLY|WEEKLY.
- `cron_line(schedule, time_str, workdir) -> str` —
  `0 <hh> * * * cd <dir> && .venv/Scripts/python.exe -m purecontent run # purecontent`.
- `install(schedule, time, name, dry)` — platform branch +
  subprocess.run + вывод результата.
- `uninstall(name)` — `schtasks /Delete /TN name /F` или удаление
  cron-строки с маркером `# purecontent`.

### cli.py — `install [--schedule/--time/--name/--dry/--uninstall]`.

## Затрагиваемые компоненты

```
purecontent/
├── install.py      # schtasks_cmd, cron_line, install, uninstall
├── cli.py          # +install
tests/
└── test_install.py # cmd builders
```

## Зависимости / риски

- Новых зависимостей нет.
- `schtasks /Create /TN` требует прав на создание задачи —
  обычно текущий пользователь (ok).
- Путь с пробелами — в кавычках `/TR "\"<python>\" -m purecontent run"`.
