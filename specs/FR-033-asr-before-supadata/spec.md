# FR-033: local ASR ahead of Supadata

**Статус:** Approved

## Проблема

Supadata — платная квота (free 100/мес), но локальный ASR
(TranscribiroNova, RTX 3080) бесплатен, а аудио теперь качается быстро
(FR-032). Логично жечь квоту только когда всё локальное не сработало.

## Цепочка провайдеров

YouTube → CF worker → **локальный ASR** → Supadata (последний резерв).
ASR-путь активен когда настроен PC_TRANSCRIBER_CMD или
PC_TRANSCRIBE_PROBE_CMD; тогда fetch_subs вообще не дёргает Supadata
(allow_supadata=False). Нет ASR — поведение FR-030/031 без изменений.

## ФТ

- ФТ-1: fetch_subs(..., allow_supadata) — при False Supadata пропускается.
- ФТ-2: extract_item: при asr_ready Supadata зовётся только после провала
  _transcriber_path; отсутствие ключа/провал → item failed как раньше.
- ФТ-3: сабы успешные (youtube/worker) — ASR не запускается (экономия GPU).

## Критерии приёмки

- AC-1: провал сабов + ASR ок → origin=whisper, Supadata не вызван.
- AC-2: ASR провал + ключ → origin=supadata.
- AC-3: без ASR и Supadata — failed как раньше. Тесты зелёные.
