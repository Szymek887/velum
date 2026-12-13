# 0002. Modele i odstępstwa analizy mowy (M5)

## Kontekst

Specyfikacja (rozdz. 14) zakłada diaryzację pakietem pyannote.audio, a wymagania WF-18 do WF-21 dotyczą języka segmentu, rozpoznania reportera, danych osobowych w mowie i zmiany głosu. Zespół nie ma GPU, serwer działa on-premise bez internetu (modele trafiają do obrazu przy budowie), a projekt jest niekomercyjny.

## Decyzja

- **sherpa-onnx zamiast pyannote.audio** (decyzja zespołu z 2026-12-09). Potok `pyannote/speaker-diarization-community-1` wymaga konta Hugging Face, akceptacji warunków i tokenu przy budowie obrazu. sherpa-onnx uruchamia ten sam model segmentacji pyannote 3.0 (MIT) w ONNX i grupuje mówców na wektorach WeSpeaker ResNet34; modele pochodzą z wydań `k2-fsa/sherpa-onnx` na GitHubie, bez tokenu. Biblioteka ma własny onnxruntime (`sherpa-onnx-core`), więc nie zmienia wersji z M4. Rozpoznanie reportera po głosie nadal używa SpeechBrain ECAPA, jak w specyfikacji.
- **Transkrypcja fragmentami wyznaczonymi przez diaryzację.** Tura mówcy jest dzielona na fragmenty do 30 s, każdy transkrybowany osobno (`condition_on_previous_text=False`, `vad_filter=False`); po każdym fragmencie odnawiany jest znak życia zadania. Mowa poza turami jest transkrybowana jako mówca `nieznany` i traktowana jak osoba postronna.
- **Kolumna `speech_segments.language`.** Rozdz. 7.1 jej nie ma, a WF-18 wymaga języka każdego segmentu (`pl` albo `en`). Segment to fragment jednej tury jednego mówcy w jednym języku.
- **Rozpoznanie reportera po twarzy bez wykrywania ruchu ust.** Specyfikacja nie przewiduje wykrywania aktywnego mówcy. Gdy próbka głosu nie rozstrzyga, mówca jest reporterem tylko wtedy, gdy twarz reportera jest widoczna w co najmniej 80% jego mowy, a w czasie mowy każdego innego mówcy najwyżej przez połowę tego udziału. W ujęciu z dwiema osobami warunek nie rozstrzyga i mówca jest osobą postronną (głos zmieniony). Błąd w tę stronę nie ujawnia tożsamości (zasada ostrożności).
- **Zmiana głosu: kNN-VC (domyślnie) albo McAdams** (`VELUM_VOICE_METHOD`). kNN-VC zamienia cechy WavLM na najbliższe cechy głosu docelowego z puli 8 mówców LibriSpeech (CC BY 4.0), losowanego przy każdym renderze; nie jest przesunięciem wysokości tonu, więc lepiej broni przed weryfikacją mówcy (NF-13). McAdams (współczynnik z `[0,75; 0,90]`) jest lżejszy na CPU i słabszy; pomiar NF-13 w M9.
- **Wycinanie niezrozumiałych słów.** Słowa osób postronnych o prawdopodobieństwie Whispera poniżej `VELUM_ASR_UNSURE` (0,30) są wycinane jako `niezrozumiale` (rozdz. 12: wycinanie niezrozumiałych fragmentów mówców postronnych do decyzji redaktora; przywrócenie w M6). Słowa reportera nie są wycinane poza danymi osobowymi z WF-20.
- **PyTorch w wersji CPU** z indeksu `https://download.pytorch.org/whl/cpu` (`[tool.uv.index]` z `explicit = true`). Wariant CUDA ma kilka GB, a zespół nie ma GPU. Wariant GPU poza M5.
- **Testowe nagrania mowy z Piper TTS** (grupa `dev`, głosy w `.models/test-voices`). Znany tekst daje transkrypcję wzorcową, różne głosy dają różnych mówców. Prawdziwe nagrania (Common Voice, zbiór klienta) w M9.

## Skutki

- Odstępstwo od rozdz. 14 (pyannote.audio): jakość diaryzacji do porównania na zbiorze klienta w M9.
- Obraz Dockera rośnie o modele mowy (Whisper, sherpa-onnx, ECAPA, WavLM-Large 1,2 GB, cechy puli głosów); pobierane przy budowie przez `python -m velum_engine.models fetch`.
- Piper (`piper-tts` 1.9.0, GPL-3.0-or-later) jest tylko w grupie `dev` i nie trafia do obrazu (patrz `docs/licencje.md`).
- Progi `VELUM_VOICE_ACCEPT` (0,50), `VELUM_DIARIZATION_THRESHOLD` (0,5) i `VELUM_ASR_UNSURE` (0,30) do potwierdzenia na zbiorze klienta (M9).
- Podobieństwo ECAPA na syntezie Piper (iloczyn wektorów znormalizowanych, wektor ze zdania ok. 5 s): ten sam głos 0,87 (`gosia`) i 0,83 (`darkman`), różne głosy 0,13 do 0,16 (`gosia` z `darkman`). Próg `VELUM_VOICE_ACCEPT` (0,50) leży w środku przerwy; na prawdziwych nagraniach (kanał, szum) podobieństwo tego samego mówcy bywa niższe, więc potwierdzenie w M9.
- Wagi ECAPA wczytywane wprost z `embedding_model.ckpt` i `mean_var_norm_emb.ckpt`, bez `from_hparams`: ten wymaga też `classifier.ckpt` i `label_encoder.txt` (niepotrzebnych do wektorów, nie pobieramy ich) i na Windows tworzy dowiązania symboliczne.
- Zmiana głosu, pomiar na syntezie Piper (`gosia`, Whisper `tiny`, ECAPA; 4 losowania głosów docelowych): kNN-VC daje podobieństwo oryginału do konwersji 0,14 do 0,37 oraz dwóch konwersji różnych zdań (różne głosy docelowe) 0,16 do 0,34, czyli poniżej `VELUM_VOICE_ACCEPT` (0,50). WER Whispera `tiny`: 0,00 na oryginale, 0,23 na konwersji (zrozumiałość WF-21 do potwierdzenia na prawdziwych nagraniach w M9). McAdams (`α` = 0,89): podobieństwo do oryginału 0,70, czyli powyżej progu; jest tylko lżejszą, słabszą alternatywą i nie spełnia NF-13 dla syntezy Piper.
- Koszt kNN-VC na CPU (16 wątków, jedno zdanie 17 s, po wczytaniu modelu): ok. 0,5 s zegarowo i ok. 1,9 s czasu procesora na 1 s dźwięku. Wczytanie WavLM-Large i HiFi-GAN trwa kilka sekund przy pierwszym `convert`.
- `torch.hub` w czasie pracy dostaje katalog `models_dir/torch/hub` tylko na czas wczytania modelu (`torch_hub_dir`), a pobieranie modeli nie zmienia `TORCH_HOME` procesu.
