# Local LLM Test Suite

Lokales Windows-Dashboard für Geschwindigkeits- und Qualitätsvergleiche zwischen Sprachmodellen.

## Nach einem PC-Neustart

1. Öffne den Projektordner im Explorer und doppelklicke auf **Start-Suite.cmd**.
2. Lass das Terminalfenster während der Nutzung geöffnet. Der Browser öffnet [das Dashboard](http://127.0.0.1:8765/). Über [das Laufarchiv](http://127.0.0.1:8765/archiv) erreichst du deine gespeicherten Ergebnisse.
3. Für einen neuen Test mit einem lokalen Modell starte zusätzlich deinen Modellserver und prüfe seine Adresse unter **Modellzugang**. Zum Ansehen des Archivs reicht das Dashboard. Ein Benchmark beginnt erst mit **Testlauf starten**.

Auf einem neuen Windows-PC zuerst die unter **Dateien und Voraussetzungen** genannten Werkzeuge installieren, das Repository klonen und **Start-Suite.cmd** im geklonten Ordner öffnen. Beim ersten Start ruft das Skript die Einrichtung automatisch auf. Die Laufdaten liegen ausschließlich im lokalen Ordner `runs/`. Um sie auf einen anderen PC mitzunehmen, kopiere diesen Ordner bei beendeter Suite in den neuen Projektordner.

## Einen Lauf zusammenstellen

1. **Lokaler Server** wählen, die Adresse prüfen und **Verfügbare Modelle abrufen** anklicken. Die Suite übernimmt die Gewichtsquantisierung aus den Modelldaten oder dem vom Server gemeldeten Dateinamen. Fehlt diese Angabe, trägst du die geladene Variante selbst ein. Für einen Vergleich unter derselben Modell-ID die andere Variante am Modellserver laden und die Liste erneut abrufen. Modell und Quantisierung erscheinen gemeinsam im Vergleich und in den Exporten.
2. Für einen **Abo-Zugang** Codex, Claude Code oder Google Gemini wählen. **Beim Anbieter anmelden** öffnet die offizielle CLI in einem eigenen Terminal. Dort die Kontoanmeldung abschließen. Unter Windows verwendet die Suite eine native CLI oder die Installation der Standard-WSL-Distribution. Codex prüft die ChatGPT-Anmeldung, Claude Code den Abo-Zugang. Bei Antigravity zeigt das Terminal dein Google-Konto. Die jeweilige CLI verwaltet die Zugangsdaten.
3. Für Vergleiche die konkrete Modell-ID angeben. Bei Codex zeigt **Verfügbare Modelle abrufen** die Einträge aus dem CLI-Katalog im Modellfeld an. Du kannst auch einen Anzeigenamen aus dem Katalog eingeben. Die Suite übergibt die zugehörige Modell-ID an Codex. Bei leerem Modellfeld verwenden die Abo-Zugänge ihre aktuelle CLI-Standardauswahl. Für Gemini den gewünschten Gemini-Modellnamen aus dem Modellmenü von Antigravity übernehmen. Modellverfügbarkeit und Kontingent richten sich nach dem angemeldeten Konto. Die Cloud-CLIs erhalten die öffentlich verfügbaren Aufgaben und den für die jeweilige Aufgabe ausgewählten Dokumenttext.
4. Benchmarks und Fallzahl auswählen. Die Fallzahl gilt **pro Benchmark**. Kleine Läufe nutzen bei jedem Modell dieselben ersten Fälle der jeweiligen Auswahl. Unter **Ergebnisse** kannst du den Fortschritt verfolgen, nach dem aktuellen Fall bzw. Messblock stoppen, zwei Läufe gegenüberstellen und die Einzelantworten als JSONL exportieren.

## Laufarchiv und Einzelantworten

**Thinking / Effort** gehört zusammen mit Modell und Quantisierung zur Laufvariante. **Verfügbare Modelle abrufen** lädt auch die angebotenen Stufen. Unterstützt dein Modell **Off** und **Max**, kannst du diese Stufen separat testen. **Standard** überlässt die Auswahl dem Server oder der Anbieter-CLI. Eine feste Abo-Stufe setzt ein konkretes Modell voraus. Google listet einzelne Gemini-Effort-Stufen als eigene Modell-IDs. Bei unbekannten Fähigkeiten bietet die App die Stufen zur Auswahl an und meldet zurückgewiesene oder unbestätigte Einstellungen als Fehler. Das gewählte Profil steht im Bericht, im Vergleich und bei den Einzelantworten. Frühere Protokolle enthalten diese Angabe noch nicht.

Mit **Aus Archiv löschen** verschiebst du nach Bestätigung einen beendeten Lauf mitsamt Rohdaten und Berichten nach **runs/.papierkorb/**. Zum Wiederherstellen lässt sich der Laufordner bei geschlossener App zurück nach **runs/** verschieben.

Über **Laufarchiv** kannst du auf diesem PC alle gespeicherten Läufe nach Modell, Quantisierung, Datum und Status durchsuchen. Jeder Lauf hat eine dauerhaft adressierbare Übersichtsseite. Ein Klick auf einen Benchmark öffnet seine Fälle mit Bewertung, Modellantwort, vorhandener Referenz und Prüfdaten. Neue Qualitätsläufe speichern auch den tatsächlich gesendeten Aufgabentext. Ältere Läufe zeigen die seinerzeit erfassten Felder. Bei einem teilweisen Ergebnis listet die Übersicht die betroffenen Benchmarks sowie vorhandene Ursachen auf.

Mit **Übersicht als HTML speichern** erhältst du eine eigenständig lesbare Zusammenfassung. **Vollständigen Lauf als ZIP speichern** enthält zusätzlich die Einzelseiten, Rohdaten und vorhandenen Harness-Protokolle. Zum Offline-Lesen das ZIP entpacken und **index.html** öffnen. Das Archiv im Browser braucht nur die laufende Dashboard-App. Für neue lokale Benchmarks muss die Modell-API erreichbar sein. Ein entsprechend konfigurierter Modellserver lädt die angeforderte Variante selbst.

## Geschwindigkeit

Für Basalt und kompatible llama.cpp-Server verwendet die Suite den Tokenizer und das Chattemplate des Servers. Die Zielgrößen sind **16.384, 102.400 und 204.800 Eingabetokens**. Jede Wiederholung erhält einen neuen Promptanfang. Die Messung fordert bis zu 128 Ausgabetokens an und prüft die tatsächlich abgerechneten Eingabetokens. Prefill und Decode kommen aus den Server-Timings. Die TTFT läuft vom Abschicken des Streaming-Requests bis zum ersten sichtbaren Text. Das Dashboard zeigt zusätzlich Cache-Treffer und die tatsächliche Ausgabelänge. Eine Stufe oberhalb des gemeldeten Kontextlimits wird übersprungen.

Bei anderen lokalen Servern verwendet die Suite **llama-benchy 0.4.0** mit einer Anfrage gleichzeitig, Latenzkalibrierung, Warm-up und den gleichen Kontextzielen. Das Verfahren bestimmt die Durchsätze aus Client-Zeitmessungen. Die rohen Werkzeugberichte und Logs stehen im Laufordner. Wenn die Server-ID vom Namen des Hugging-Face-Tokenizers abweicht, trage unter **Messverfahren & Tokenizer** die passende ID oder einen lokalen Tokenizer-Ordner ein. Diese Eingabe wählt llama-benchy auch auf einem Server mit nativen Timings. Der erste Lauf kann Tokenizer und Textkorpus herunterladen. Vergleiche Durchsatzwerte vorzugsweise zwischen Läufen mit demselben Messverfahren. [llama-benchy](https://github.com/eugr/llama-benchy)

Bei Qualitätstests über die Abo-Zugänge werden die von der CLI gemeldeten Ausgabetokens durch die Laufzeit des jeweiligen CLI-Aufrufs geteilt. Diese Zeit enthält auch Sitzungsaufbau, Netzwerk, Prefill und Thinking. Die Auswertung des Ergebnisses durch den Grader liegt außerhalb dieser Messung. Die Benchmarkübersicht teilt die Summe der Ausgabetokens durch die Summe der gemessenen Sekunden. Fehlende Tokenangaben bleiben offen. Native GPU-Zeiten für Prefill und Decode stehen bei diesen Zugängen nicht zur Verfügung.

## Qualität und Auswertung

| Benchmark | Vorgehen in dieser Suite | Metrik |
|---|---|---|
| [LiveCodeBench](https://livecodebench.github.io/) | Neue Aufgaben des Release-v6-Splits, 132 Python-Aufgaben der Stufen Medium und Hard. Ein Lösungsversuch, öffentliche und private Tests im isolierten CPU-Container. | Pass@1 |
| [SWE-bench Lite](https://www.swebench.com/) | 300 Fälle, vorbereiteter BM25-13K-Repositorykontext. Ein Patchversuch pro Issue. Der offizielle SWE-bench-Harness prüft den Patch im jeweiligen Repository-Container. | Anteil gelöster Issues |
| [LegalBench / ContractNLI](https://huggingface.co/datasets/nguha/legalbench) | 14 englische Vertragsklausel-Aufgaben, insgesamt 1.927 Testfälle. Bis zu acht feste Beispiele je Typ. Die Auswahl wechselt zwischen den Typen. | Anteil richtiger Labels |
| [LongBench](https://github.com/THUDM/LongBench) | HotpotQA, 2WikiMultihopQA und MuSiQue, je 200 Langkontextfragen mit mehreren Dokumenten. Die Auswahl wechselt zwischen den drei Teilmengen. | Antwort-Token-F1 |
| [HotpotQA Comparison](https://hotpotqa.github.io/) | 1.487 als Vergleich gekennzeichnete Validierungsfragen. Das Modell vergleicht Angaben aus zwei englischen Dokumenten in einer Sammlung mit Ablenkungstexten. | Antwort-Token-F1 |
| [IFEval](https://huggingface.co/datasets/google/IFEval) | Automatisch überprüfbare Anweisungen. Eine Antwort muss alle Bedingungen ihrer Aufgabe erfüllen. | Prompt-level strict accuracy |
| [MMLU-Pro](https://huggingface.co/datasets/TIGER-Lab/MMLU-Pro) | Wissensfragen, ein Versuch ohne Beispiele. Das Modell gibt den Buchstaben der richtigen Option zurück. | Zero-shot Accuracy |
| [LegalQuAD](https://huggingface.co/datasets/mteb/LegalQuAD) | Deutsche juristische Dokumentensuche mit 200 Fragen und 200 Dokumenten. TF-IDF liefert zehn Kandidaten, das Modell sortiert deren Textausschnitte. Bei ungültiger Rangliste gilt die ursprüngliche Reihenfolge. | nDCG@10, TF-IDF-Referenz und Anzahl gültiger Modellrankings |

Alle Qualitätsergebnisse werden im Dashboard auf einer Prozentskala angezeigt. Vergleiche Läufe mit gleicher Fallzahl und identischem Protokoll. Die Auswahl anspruchsvoller Coding-Aufgaben, die Ein-Patch-Strategie und die festgelegten Prompts definieren diesen lokalen Vergleich. Die Punktzahlen gelten für genau diese Auswahl. Der Dokumentenvergleich bewertet inhaltliche Fragen über Texte. Ein juristischer Versionsvergleich mit markierten Klauseländerungen wäre eine eigene Aufgabe.

Lokale Qualitätsanfragen verwenden Temperatur 0 und das gewählte Thinking-Profil. Das Antwortlimit der jeweiligen Aufgabe gilt auch bei aktivem Thinking. Die Falldetails zeigen das Limit und den vom Server gemeldeten Endgrund. Bei langen Coding-, Dokument- und Suchaufgaben kürzt die Suite auf Servern mit passendem Tokenizer nötigenfalls die Mitte der Eingabe. In der Ergebnisansicht erscheint die Zahl gekürzter Fälle. Die Abo-CLIs verwenden die Generationsparameter und Systemanweisungen des jeweiligen Produkts. Diese Ergebnisse beschreiben deshalb das Modell im jeweiligen Produktzugang.

## Dateien und Voraussetzungen

**runs/** enthält einen Ordner je Lauf mit Konfiguration, Status, Kennzahlen, Einzelergebnissen und SWE-Harness-Protokollen. Nach einem unerwarteten App-Ende bleiben gespeicherte Fälle erhalten und der Lauf erscheint als unterbrochen. **sources.py** hält die genauen Datensatzrevisionen fest. Die öffentlichen Datensätze werden unter **.cache/hub/** zwischengespeichert.

**Setup.ps1** richtet mit uv die Windows-Python-Umgebungen sowie den SWE-Harness und den LiveCodeBench-Container in WSL ein. Voraussetzung sind uv unter Windows und in der Standard-WSL sowie ein dort erreichbarer Docker-Daemon. Die offiziellen CLIs für gewünschte Abo-Zugänge müssen separat installiert sein. Der SWE-Harness lädt beim ersten Einsatz die jeweiligen Repository-Images. Die Suite führt jeweils eine Instanz gleichzeitig aus. Folgende Anbieteranleitungen beschreiben die Anmeldung. [OpenAI Codex](https://developers.openai.com/codex/auth/) · [Claude Code](https://code.claude.com/docs/en/authentication) · [Google Antigravity](https://antigravity.google/docs/cli/install/)

## Funktionsprüfung ohne Modell

Mit **.venv\Scripts\python.exe -m unittest -v test_suite** laufen die Integrationsprüfungen gegen einen nachgebildeten HTTP-Server, fiktive Fälle und simulierte CLI-Antworten. Für den zusätzlichen Docker-Gradercheck in PowerShell zuerst **$env:CHECK_DOCKER_FIXTURE = '1'** setzen. Dabei wird ein eigens erstelltes Mini-Programm mit einem synthetischen Testfall im CPU-Container geprüft.

Bei geöffnetem, inaktivem Dashboard prüft **uv run --no-project --with playwright python check_ui.py** die Browseransicht in Edge. Die zwei Vergleichsläufe existieren ausschließlich im Testbrowser. Änderungen an Anbietern oder Läufen sind in dieser Prüfung gesperrt.

Mit **--offline-run LAUF-ID** prüft derselbe Browsertest zusätzlich das heruntergeladene ZIP ohne Netzwerkverbindung. Die exakte Eingabelänge für einen lokalen Server mit passender Tokenizer-API lässt sich mit dem folgenden PowerShell-Befehl ausschließlich über die Tokenizer-Routen prüfen. Ersetze `local-model` durch die Modell-ID deines Servers. Die erwartete Ausgabe ist **102400**.

```powershell
.\.venv\Scripts\python.exe -c "from inference import Client,sized_prompt; c=Client('http://127.0.0.1:8080','local-model'); p=sized_prompt(c,102400,'archivcheck-102400\n'); print(c.count(p)); c.http.close()"
```

