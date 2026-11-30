# FR-033 plan

1. subtitles._alt_providers/fetch_subs: параметр allow_supadata.
2. transcripts.extract_item: asr_ready=transcriber||probe ->
   fetch_subs(allow_supadata=not asr_ready); subs=None|err -> ASR;
   ASR fail -> supadata last resort.
3. tests/test_asr_chain.py. Без новых env — чистый репорядок.
