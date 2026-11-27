# FR-029: Задачи

- [ ] task-58 probe-config: поля `transcribe_probe_cmd`,
  `transcriber_cmds` (JSON), `transcribe_probe_seconds`,
  `transcribe_probe_min_prob` в `config.py`; `parse_probe_language()`;
  `select_transcriber_cmd()`; тесты (AC-1/2).
- [ ] task-59 probe-stage: ffmpeg-сэмпл + probe-вызов + выбор cmd +
  `meta.transcript.lang` в `_transcriber_path`; тесты на моках (AC-3);
  `.env.example`.
