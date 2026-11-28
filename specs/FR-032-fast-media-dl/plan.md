# FR-032 plan

1. `extract/downloader.py`: resolve_format (http-фильтр по formats)
   + download_url (range-чанки 8MB, socks5h, .part).
2. `frames.download_video` / `transcripts.download_audio`: fast path
   через call_with_retry → DownloadError → yt-dlp fallback.
3. Багфикс: .part/.ytdl не матчатся reuse-glob.
4. requirements: curl_cffi>=0.17. Тесты test_downloader.py.
