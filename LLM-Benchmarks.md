# Fertige Benchmarks für lokale LLMs auf Windows

Für einen ersten Modellvergleich auf der RTX 5080 würde ich **llama-bench** oder **llama-benchy**, **lm-eval** mit IFEval, MMLU-Pro und ContractNLI, **EvalPlus** für Coding und **LongBench** für Dokumente einsetzen. **MTEB** und **LegalBench-RAG** kommen dazu, wenn du auch die Dokumentensuche im Dateibestand bewerten willst. Die Auswahl setzt weder eine bestimmte Server-Software noch einen eigenen Testdatensatz voraus.

**Stand 11. Dezember 2026.** Die Ausführungshinweise basieren auf den offiziellen Anleitungen und dem Quellcode. Modellläufe auf deinem Rechner waren nicht Teil der Recherche.

## Geschwindigkeit

**GGUF direkt messen mit `llama-bench`.** Der Benchmark aus llama.cpp gibt Prefill (`pp`, Eingabetokens/s) und Decode (`tg`, Ausgabetokens/s) getrennt aus. `-d` füllt vor der Messung den KV-Cache bis zur angegebenen Kontexttiefe. So lässt sich auch die Decode-Rate mit einem bereits langen Dokumentkontext messen. Die Ergebnisse enthalten Mittelwert und Standardabweichung über die Wiederholungen und erfassen die Inferenzzeit ohne Tokenisierung und Sampling. Für die RTX 5080 eignet sich das Windows-x64-CUDA-13-Paket mit den dazugehörigen DLLs. NVIDIA empfiehlt für Blackwell CUDA 12.8 oder neuer. [llama-bench](https://github.com/ggml-org/llama.cpp/blob/master/tools/llama-bench/README.md) · [Windows-Builds](https://github.com/ggml-org/llama.cpp/releases/latest) · [NVIDIA zu Blackwell](https://forums.developer.nvidia.com/t/software-migration-guide-for-nvidia-blackwell-rtx-gpus-a-guide-to-cuda-12-8-pytorch-tensorrt-and-llama-cpp/321330)

```powershell
.\llama-bench.exe -m '.\modell.gguf' -p 512,4096 -n 128 -d 0,8192 -r 5
```

**Den laufenden Server mit `llama-benchy` messen.** Das Community-Tool verwendet `/v1/chat/completions` und liefert geschätzten Prefill, Decode-Rate und Time to First Token (TTFT) aus Sicht des Clients. Es funktioniert mit Streaming-Endpunkten wie llama.cpp, LM Studio und Ollama. Mozilla.ai hat das Tool zur Messung dieser drei Server und llamafile verwendet. Im Beispiel ist `local-model` die Modell-ID am Server und `anbieter/originalmodell` der passende Tokenizer auf Hugging Face. [llama-benchy](https://github.com/eugr/llama-benchy) · [Messreihe von Mozilla.ai](https://blog.mozilla.ai/benchmarking-local-llm-servers-llama-cpp-llamafile-lm-studio-and-ollama/)

```powershell
uvx llama-benchy --base-url http://127.0.0.1:8080/v1 --model local-model --tokenizer anbieter/originalmodell --pp 512 4096 --tg 128 --latency-mode generation
```

| Weitere fertige Tests | Wann sie passen |
| --- | --- |
| **MLPerf Client** | Windows-11-GUI und CLI für standardisierte Workloads mit vorgegebenen Modellen und Hardwareprofilen. Berichtet TTFT und Decode-Tokens/s. [MLCommons](https://mlcommons.org/benchmarks/client/) |
| **NVIDIA AIPerf** | Für ausführlichere Servermessungen mit Streaming, parallelen Anfragen, TTFT-Perzentilen, Inter-Token-Latenz und Gesamtdurchsatz. NVIDIA dokumentiert den Einsatz mit lokalem Ollama. [Schnellstart](https://github.com/ai-dynamo/aiperf#quick-start) · [Metriken](https://docs.nvidia.com/aiperf/reference/ai-perf-metrics-reference) |

**TTFT** ist die Wartezeit bis zur ersten Ausgabe und enthält unter anderem Request-Overhead, Prefill und den ersten Decode-Schritt. Für natives Ollama liefert `/api/generate` die Eingabe- und Ausgabetoken samt Zeiten getrennt. Bei Cache-Treffern nur die tatsächlich verarbeiteten Prompt-Tokens durch die Prefill-Zeit teilen. LM Studio liefert in seiner nativen Chat-API TTFT und Ausgaberate. [Ollama-API](https://docs.ollama.com/api/generate), [LM-Studio-API](https://lmstudio.ai/docs/developer/rest/chat)

Für vergleichbare Geschwindigkeitsmessungen dieselben Kontextlängen, Wiederholungen und Cache-Bedingungen verwenden. Beim Vergleich von Servern dasselbe Modell samt Quantisierung laden. Pro Lauf Backend, GPU-Offload und Kontextgröße festhalten. Auf der RTX 5080 mit 16 GB VRAM kann größerer Kontext den GPU-Speicher zusätzlich beanspruchen. [Methodik von Mozilla.ai](https://blog.mozilla.ai/benchmarking-local-llm-servers-llama-cpp-llamafile-lm-studio-and-ollama/) · [RTX-5080-Spezifikation](https://www.nvidia.com/en-us/geforce/graphics-cards/50-series/rtx-5080/)

## Allgemeine Modellqualität

| Fertiger Benchmark | Was der Score misst | Lokal ausführen |
| --- | --- | --- |
| **IFEval** | Erfüllung überprüfbarer Anweisungen zu Format, Wortzahl und Struktur. Die strikte Prompt-Accuracy zählt Antworten, die alle Bedingungen des Prompts erfüllen. | `ifeval` im EleutherAI LM Evaluation Harness. Derselbe Runner enthält `legalbench_contract_nli` für englische NDAs. [IFEval](https://arxiv.org/abs/2311.07911) · [IFEval im Harness](https://github.com/EleutherAI/lm-evaluation-harness/blob/main/lm_eval/tasks/ifeval/README.md) · [LegalBench im Harness](https://github.com/EleutherAI/lm-evaluation-harness/blob/main/lm_eval/tasks/legalbench/README.md) |
| **MMLU-Pro** | Accuracy auf fachübergreifenden Wissens- und Schlussfolgerungsfragen mit bis zu zehn Antwortoptionen. Der vollständige Testsatz umfasst rund 12.000 Fragen. | `mmlu_pro_llama` ist die generative Variante in lm-eval für Chat-Endpunkte. Die Variante `leaderboard_mmlu_pro` benötigt Log-Likelihoods und einen dafür geeigneten Backend-Adapter. [Originalprojekt](https://github.com/TIGER-AI-Lab/MMLU-Pro), [Generative Variante in lm-eval](https://github.com/EleutherAI/lm-evaluation-harness/blob/main/lm_eval/tasks/llama3/README.md) |

Der folgende Einstieg setzt ein geladenes Modell an einem OpenAI-kompatiblen Chat-Endpunkt voraus. `local-model` und Port anpassen. LM Studio verwendet typischerweise Port 1234 und Ollama 11434. `--limit 20` prüft den Aufbau mit wenigen Aufgaben pro Task. Für den eigentlichen Vergleich den Schalter entfernen und Benchmark-Version, Kontextlimit, Thinking-Modus und Ausgabebudget festhalten. `--log_samples` speichert die einzelnen Antworten für die Fehleranalyse. [lm-eval CLI](https://github.com/EleutherAI/lm-evaluation-harness/blob/main/docs/interface.md), [LM Studio](https://lmstudio.ai/docs/developer/openai-compat), [Ollama](https://docs.ollama.com/api/openai-compatibility)

```powershell
python -m pip install 'lm_eval[api,ifeval]'
lm-eval run --model local-chat-completions --model_args 'model=local-model,base_url=http://127.0.0.1:8080/v1/chat/completions,timeout=180' --apply_chat_template --tasks ifeval mmlu_pro_llama legalbench_contract_nli --limit 20 --output_path '.\results\local-model' --log_samples
```

**Freie Antworten mit Begründung** sind ein eigener Testfall. CL-bench gibt dem Modell neues Fachwissen, Regeln oder Verfahrensanweisungen und bewertet die Antworten anhand von Expertenrubriken. Der Standard-Scorer nutzt GPT‑5.1. Für einen ersten vollständig lokalen Lauf eignen sich IFEval und die Tests mit Referenzantworten besser. [CL-bench](https://github.com/Tencent-Hunyuan/CL-bench)

## Coding

| Benchmark | Was der Score aussagt | So läuft er lokal |
| --- | --- | --- |
| **EvalPlus** mit HumanEval+ und MBPP+ | Kurze Python-Aufgaben. `pass@1` ist der geschätzte Anteil der Aufgaben, bei denen ein einzelner Lösungsversuch alle Tests besteht. EvalPlus erweitert die Originalaufgaben um zusätzliche Testfälle. | Fertige CLI mit `--backend openai` und `--base-url` für einen lokalen Server. Für die Ausführung des generierten Codes dokumentiert das Projekt ein Docker-Image. [EvalPlus](https://github.com/evalplus/evalplus) |
| **LiveCodeBench** | Anspruchsvollere Programmieraufgaben mit Unit-Tests aus Wettbewerben. Das Veröffentlichungsdatum lässt sich eingrenzen, um das Risiko bekannter Aufgaben zu senken. Für Vergleiche denselben Release und Zeitraum wählen. | Offizieller Runner mit vLLM für offene Modelle und einem Scorer für separat erzeugte Antworten. Die einfachere Wahl für bestehende lokale Chat-Server ist EvalPlus. [LiveCodeBench](https://github.com/LiveCodeBench/LiveCodeBench) |
| **SWE-bench Lite / Verified** | Echte GitHub-Issues in bestehenden Repos. Der Score ist der Anteil gelöster Issues, gemessen anhand von Repository-Tests. Der verwendete Coding-Agent und sein Budget beeinflussen das Ergebnis. | Docker für die Auswertung, unter Windows ist WSL2 mit Docker ein naheliegender Weg. Bei eigenen Modellvergleichen Agent, Schrittlimit und Tokenbudget konstant halten. Für erste Repo-Tests bietet sich Lite an. [SWE-bench](https://github.com/SWE-bench/SWE-bench) |

## Verträge und Dokumente

Hier erhält das Modell das Dokument oder mehrere Dokumente bereits als Eingabe. So lässt sich prüfen, ob es aus dem gelieferten Text die richtige Antwort ableitet. Die Suche im gesamten Dateibestand wird im Abschnitt „Retrieval für RAG“ bewertet.

| Benchmark | Was er misst | So läuft er lokal |
| --- | --- | --- |
| **LongBench v2** | Multiple-Choice-Fragen zu langen Texten, einschließlich **Multi-Document QA** mit juristischen Beispielen. Referenzantworten ermöglichen automatische Bewertung. Die kleinsten Kontexte beginnen laut Autoren bei rund 8.000 **Wörtern**. | Das Projekt liefert `pred.py` und `result.py`. Modell, Tokenizer, Kontextlimit und API-URL in der mitgelieferten Konfiguration einstellen. Für A/B-Vergleiche nur dieselben Fälle verwenden und Kürzungen dokumentieren. [Offizieller Runner](https://github.com/THUDM/LongBench#evaluation), [Originalpaper](https://arxiv.org/abs/2412.15204), [juristisches Aufgabenbeispiel](https://openreview.net/attachment?id=RJD9f9J0ZE&name=pdf#page=14) |
| **LongBench v1** | Der Teil `longbench_multi` enthält kürzere Aufgaben über mehrere Dokumente mit **frei generierten Kurzantworten**. Das ist ein sinnvoller Einstieg, wenn v2 auf deinem Setup sehr lange dauert. | Fertige Task-Gruppe in lm-eval. [LongBench in lm-eval](https://github.com/EleutherAI/lm-evaluation-harness/blob/main/lm_eval/tasks/longbench/README.md) |
| **ContractNLI / LegalBench** | Das Original prüft an englischen Geheimhaltungsverträgen, ob eine Aussage gestützt, widerlegt oder offen ist, und annotiert Belegstellen. | Der fertige lm-eval-Einstieg `legalbench_contract_nli` prüft 14 Ja/Nein-Aufgabentypen anhand der Texte. Für die Bewertung von Belegstellen das Original heranziehen. [ContractNLI](https://stanfordnlp.github.io/contract-nli/), [Task und Auswertung in lm-eval](https://github.com/EleutherAI/lm-evaluation-harness/blob/main/lm_eval/tasks/legalbench/README.md) |
| **CUAD** | Klauselsuche und Extraktion in englischsprachigen Handelsverträgen. Der Datensatz umfasst 510 Verträge und 41 Klauselkategorien, etwa für Laufzeit und Kündigung. | Referenzdaten und Auswertungscode sind vorhanden. Für ein generatives Modell müssen dessen Vorhersagen zum erwarteten Format passen. Für das Testen eines Retrievers gibt es einen CUAD-Teil in LegalBench-RAG. [CUAD](https://github.com/The-Atticus-Project/cuad), [LegalBench-RAG](https://github.com/zeroentropy-ai/legalbenchrag) |

Wenn du **zwei Fassungen desselben Dokuments** auf inhaltliche Änderungen prüfen willst, ist **LegDiff** direkter. Es bewertet auf annotierten Absatzpaaren, welche Passagen sich inhaltlich entsprechen, widersprechen oder ergänzt wurden. Das Paper dokumentiert zusätzlich zum russischen Hauptsatz 44 englische Absatzpaare. Für freie Antworten zu **mehreren unterschiedlichen Dokumenten** hat **Loong** eine eigene Vergleichskategorie. Beim Standardlauf wertet dort GPT-4 aus, auch wenn das getestete Modell lokal läuft. [LegDiff-Paper](https://aclanthology.org/2026.acl-srw.86/), [Loong](https://github.com/MozerWang/Loong#evaluate-long-context-llms)

Für die Frage **„Bis zu welcher Kontextlänge findet mein Modell verlässlich etwas?“** bietet NVIDIA **RULER** fertige synthetische Aufgaben mit einstellbaren Längen. Diese testen unter anderem das Wiederfinden mehrerer Informationen und bieten einen kontrollierten Vergleich als Ergänzung zu echten Dokumenten. [RULER](https://github.com/NVIDIA/RULER)

## Retrieval für RAG

| Benchmark | Was er misst | So läuft er lokal |
| --- | --- | --- |
| **MTEB** mit `LegalQuAD` oder `GerDaLIRSmall` | Geeigneter erster Test für **deutschsprachige** Suche mit Embeddings. LegalQuAD verbindet Fragen mit juristischen Texten. GerDaLIR sucht referenzierte Gerichtsentscheidungen. Die Retrieval-Metriken bewerten, wie weit vorn relevante Treffer stehen, etwa mit nDCG@10. | Fertige `mteb run`-CLI mit lokalen Embedding-Modellen. [MTEB-CLI](https://docs.mteb.org/get_started/usage/cli/), [Rechtsdatensätze in MTEB](https://docs.mteb.org/overview/available_benchmarks/#mteblaw-v1), [GerDaLIR](https://github.com/lavis-nlp/GerDaLIR) |
| **LegalBench-RAG** | Findet die Pipeline bei einer Frage die richtige Stelle im englischen Vertragskorpus? Recall misst, wie viel der relevanten Passage gefunden wurde, Precision den Anteil relevanter Zeichen in den zurückgegebenen Passagen. | Korpus, Referenzstellen und Scorer sind fertig. Die Referenzkonfiguration verlangt API-Schlüssel. OpenContracts dokumentiert einen Docker-Runner und einen Lauf mit lokalen MiniLM-Embeddings ohne API-Schlüssel. Die eigene Suche muss ihre Ergebnisse als Dokument und Zeichenbereich liefern. [Original-Runner](https://github.com/zeroentropy-ai/legalbenchrag), [OpenContracts mit lokalen Embeddings](https://open-source-legal.github.io/OpenContracts/benchmarks/legalbench_rag_results/) |
| **ACORD** | Ordnet bereits extrahierte Musterklauseln nach Relevanz zu einer juristischen Anfrage. Sinnvoll, wenn dein Ziel die Suche nach einer passenden Formulierung ist. | Daten im BEIR-Format mit Relevanzurteilen und vorgegebenen Ranking-Metriken. [ACORD](https://github.com/The-Atticus-Project/acord), [BEIR](https://github.com/beir-cellar/beir) |

**Legal RAG Bench** von Isaacus deckt die ganze Kette aus Suche, Antwort und Belegtreue ab. Es verwendet australisches Strafrecht. Die Referenzkonfiguration nutzt kommerzielle APIs für die getesteten Komponenten und den LLM-Judge. Für einen lokalen Modellvergleich mit bereits vorliegenden Dokumenten sind die Schritte unter „Verträge und Dokumente“ einfacher. [Legal RAG Bench](https://github.com/isaacus-dev/legal-rag-bench), [Paper](https://arxiv.org/abs/2603.01710)

## Deutschsprachige Antworten und Vertragsklauseln

- **EuroEval mit GermanQuAD** prüft deutsches Leseverständnis. EuroEval bringt eine CLI und Unterstützung für lokale Inferenzserver mit. Es ergänzt die überwiegend englischen Dokumententests. [EuroEval für Deutsch](https://euroeval.com/datasets/german/), [GermanQuAD](https://huggingface.co/datasets/deepset/germanquad), [CLI und lokale APIs](https://pypi.org/project/EuroEval/16.9.0/)
- **AGB-DE** umfasst 3.764 annotierte Klauseln aus deutschen Verbraucher-AGB und liefert Daten und Code zur Bewertung der Referenzmodelle. Die TUM stellt zusätzlich annotierte **deutsche Arbeitsvertragsklauseln** bereit. Beide eignen sich für juristische Klassifikation auf Deutsch. Für generative Modelle ist mehr Integration nötig als bei einem fertigen lm-eval-Task. [AGB-DE](https://github.com/DaBr01/AGB-DE), [Arbeitsvertragsklauseln der TUM](https://github.com/sebischair/Employment-Contract-Clauses-German)
