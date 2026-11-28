# FR-032: browser-TLS media downloader

**Статус:** Approved

## Проблема

После флага на youtube-трафике googlevideo троттлит скачивания до
~25 KB/s — по **TLS-сигнатуре клиента** (OpenSSL/yt-dlp), не по IP:
curl_cffi с chrome-имперсонацией на том же прокси выдаёт ~2 MB/s.
Замерено 2026-11-28 (chunk-запрос 3MB: 1.9 MB/s против 25 KB/s у
yt-dlp на том же URL).

## Решение

yt-dlp используется только для метаданных (`extract_info` —
выбор формата, `url`, `http_headers`). Тело скачивается
`curl_cffi` `impersonate="chrome131"` ranged-GET'ами по 8MB чанками
с ретраями; `.part` tmp-файл. Ошибка быстрого пути → фолбэк на
`ydl.download` (медленно, но надёжно).

## ФТ

- ФТ-1: `resolve_format(url, selector, proxy)` — формат из
  `info["formats"]` с прямым http(s)-URL (HLS/DASH-манифесты
  `m3u8_native` отфильтровываются — их нельзя range-фетчить):
  'worst' → min tbr видео; 'bestaudio' → max abr аудио-онли.
- ФТ-2: `download_url(cdn, headers, dest, proxy)` — probe
  `Range:0-0` для total, чанки 8MB, 3 ретрая на чанк, проверка
  short-download. Прокси: socks5→socks5h (remote DNS —
  `manifest.googlevideo.com` локально не резолвится).
- ФТ-3: `download_video`/`download_audio` — быстрый путь первым
  через `call_with_retry`; `DownloadError` → yt-dlp fallback.
- ФТ-4: `glob("video.*")`/`audio.*` исключает `.part`/`.ytdl` —
  недокачанные файлы не «переиспользуются».

## НФТ

- curl_cffi>=0.17 в requirements.txt.
- Поведение без изменений для книг/tg-источников.

## Критерии приёмки

- AC-1: video/audio качаются ≥1 MB/s на заблокированной связке.
- AC-2: `.part` не считается готовым файлом.
- AC-3: тесты зелёные; yt-dlp fallback сохранён.
