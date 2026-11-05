# FR-022: install — регистрация пайплайна в Task Scheduler

Статус: Draft

## Описание

`run` нужно запускать по расписанию — сейчас Task Scheduler
собирается руками (docs/scheduler.md). Команда `install`
регистрирует задачу сама: `schtasks /create` на Windows /
crontab-строка на Linux.

## Функциональные требования

- ФТ-1: `install [--schedule daily|hourly|weekly]
  [--time HH:MM] [--name NAME]` — регистрирует задачу
  `PureContent` (default) на запуск
  `<venv>\python.exe -m purecontent run` из каталога проекта.
- ФТ-2: `--dry` — печать команды без регистрации.
- ФТ-3: `install --uninstall` — снятие задачи (`/delete /f`).
- ФТ-4: Cron-ветка (Linux): `crontab -l | grep -v` + append —
  идемпотентно по маркеру `# purecontent`.
- ФТ-5: Вывод: какая команда/строка записана, как проверить
  (`schtasks /query` / `crontab -l`).

## Нефункциональные требования

- НФТ-1: Определяем платформу (`sys.platform`); на Windows —
  `schtasks`, Linux/macOS — crontab.
- НФТ-2: Проброс python — `sys.executable` (venv само решает).
- НФТ-3: Идемпотентно: повторный install — update задачи
  (`/create /f` перезаписывает).
- НФТ-4: Тесты: построение команды — pure (platform-mock).

## Критерии приёмки

- [ ] AC-1: `install --dry` печатает schtasks-команду;
  `install` регистрирует задачу в Task Scheduler (видно в
  `schtasks /query /tn PureContent`).
- [ ] AC-2: `install --uninstall` снимает задачу.
- [ ] AC-3: `pytest` зелёный.

## Out of scope

- GUI-планировщик настройки, разные расписания в одной задаче.
- Установка в systemd (Linux — только crontab).
