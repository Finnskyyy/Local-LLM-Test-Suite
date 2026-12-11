import json
import re
import threading
import uuid
from datetime import datetime
from pathlib import Path

import inference
import providers
import tasks
from sources import ROOT

# Dict order is the evaluation order, including for submissions from other clients.
STAGES = {
    "speed": ("Kontext & Geschwindigkeit", "Prefill · Decode · TTFT", None),
    "livecode": ("LiveCodeBench", "Python · Medium & Hard · Pass@1", tasks.livecode),
    "swe": ("SWE-bench Lite", "Repository-Patches · Resolved", tasks.swe),
    "contracts": ("LegalBench / ContractNLI", "Vertragsklauseln · Accuracy", tasks.contracts),
    "docs": ("LongBench", "Dokumentübergreifende Fragen · Token-F1", tasks.documents),
    "compare": ("HotpotQA Comparison", "Fakten aus zwei Dokumenten vergleichen · Token-F1", tasks.comparison),
    "instructions": ("IFEval", "Anweisungstreue · Prompt Strict", tasks.instructions),
    "knowledge": ("MMLU-Pro", "Allgemeines Wissen · Zero-shot Accuracy", tasks.knowledge),
    "search": ("LegalQuAD", "Deutsche Dokumentensuche · nDCG@10", tasks.retrieval),
}
ACTIVE = ("running", "queued", "stopping")


def settings(data):
    provider = data.get("provider")
    if provider not in providers.NAMES:
        raise ValueError("Unbekannter Anbieter.")
    model = data.get("model", "").strip()
    if model.startswith("-") or len(model) > 200 or any(ord(char) < 32 for char in model):
        raise ValueError("Ungültige Modell-ID.")
    base = providers.local_url(data.get("base", "")) if provider == "local" else ""
    if provider == "local" and not model:
        raise ValueError("Bitte ein lokales Modell auswählen.")
    quantization = data.get("quantization", "") if provider == "local" else ""
    if not isinstance(quantization, str) or len(quantization) > 80 or any(ord(c) < 32 for c in quantization):
        raise ValueError("Ungültige Gewichtsquantisierung.")
    effort = data.get("effort")
    if effort is not None and effort not in ("default", *inference.EFFORTS):
        raise ValueError("Unbekannte Thinking-Stufe.")
    limit = data.get("limit")
    reps = data.get("repetitions", 1)
    if limit is not None and (type(limit) is not int or not 1 <= limit <= 100000):
        raise ValueError("Die Fallzahl muss eine positive ganze Zahl sein.")
    if type(reps) is not int or not 1 <= reps <= 10:
        raise ValueError("1 bis 10 Wiederholungen wählen.")
    selected = data.get("stages", [])
    if not isinstance(selected, list) or not selected or any(key not in STAGES for key in selected):
        raise ValueError("Mindestens einen gültigen Benchmark wählen.")
    tokenizer = data.get("tokenizer", "").strip() if provider == "local" else ""
    if len(tokenizer) > 1024 or tokenizer.startswith("-"):
        raise ValueError("Ungültige Tokenizer-ID.")
    return dict(provider=provider, model=model, effort=effort, quantization=quantization.strip(), base=base, limit=limit, repetitions=reps, tokenizer=tokenizer,
                stages=[key for key in STAGES if key in selected])


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def save(folder, record):
    path = folder / "run.tmp"
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    path.replace(folder / "run.json")


class Suite:
    def __init__(self, directory=ROOT / "runs"):
        self.directory = Path(directory)
        self.lock = threading.RLock()
        self.archive_lock = threading.Lock()
        self.stop = threading.Event()
        self.active = None
        self.records = {}
        for file in sorted(self.directory.glob("*/run.json")):
            item = json.loads(file.read_text(encoding="utf-8"))
            if item["status"] in ACTIVE:
                item.update(status="interrupted", finished=now())
                for stage in item["results"].values():
                    if stage["status"] in ACTIVE:
                        stage["status"] = "interrupted"
                save(file.parent, item)
            self.records[item["id"]] = item

    def snapshot(self):
        with self.lock:
            rows = sorted(self.records.values(), key=lambda row: row["id"], reverse=True)
            return json.loads(json.dumps(dict(active=self.active, runs=rows)))

    def get_run(self, key):
        with self.lock:
            return json.loads(json.dumps(self.records.get(key)))

    def start(self, data):
        config = settings(data)
        with self.lock:
            if self.active:
                raise ValueError("Es läuft bereits eine Suite.")
            key = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8]
            folder = self.directory / key
            folder.mkdir(parents=True)
            record = dict(id=key, config=config, started=now(), status="queued", results={
                name: dict(status="queued", count=0) for name in config["stages"]})
            save(folder, record)
            self.records[key] = record
            self.active = key
            self.stop.clear()
            threading.Thread(target=self.worker, args=(folder, record), daemon=True).start()
            return key

    def cancel(self, key):
        with self.lock:
            if not self.active or self.active != key:
                raise ValueError("Der gewählte Lauf ist nicht mehr aktiv.")
            self.stop.set()
            self.records[key]["status"] = "stopping"
            save(self.directory / key, self.records[key])

    def delete(self, key):
        with self.archive_lock, self.lock:
            if not isinstance(key, str) or not re.fullmatch(r"\d{8}-\d{6}-[a-f0-9]{8}", key) or key not in self.records:
                raise ValueError("Dieser Lauf ist nicht im Archiv.")
            if self.active == key or self.records[key]["status"] in ACTIVE:
                raise ValueError("Ein aktiver Lauf kann erst nach Laufende gelöscht werden.")
            root = self.directory.resolve()
            source, trash = root / key, root / ".papierkorb"
            if source.resolve() != source or trash.resolve() != trash:
                raise ValueError("Unerwarteter Archivpfad.")
            trash.mkdir(exist_ok=True)
            source.rename(trash / key)
            del self.records[key]

    def worker(self, folder, record):
        config = record["config"]

        def update(target, **changes):
            with self.lock:
                target.update(changes)
                save(folder, record)

        client = None
        outcome = "completed"
        try:
            update(record, status="running")
            client = providers.connect(config)
            update(config, effort=getattr(client, "effort", None) or config["effort"] or "default")
            if config["provider"] == "local":
                expected, loaded = config["quantization"], client.quantization
                if loaded and expected and loaded.casefold() != expected.casefold():
                    raise ValueError(f"Gewünschte Quantisierung {expected}, am Server erkannt: {loaded}. Bitte die Modellliste aktualisieren.")
                if not (loaded or expected):
                    raise ValueError("Gewichtsquantisierung am Server unbekannt. Bitte die geladene Variante im Formular eintragen.")
                update(config, quantization=loaded or expected)
            update(record, model=client.model, context_limit=client.limit)
            for key, stage in record["results"].items():
                if self.stop.is_set():
                    break
                update(stage, status="running")
                if key == "speed" and config["provider"] != "local":
                    update(stage, status="unsupported", message="Dieser Zugang liefert keine exakte Tokenisierung und nativen Server-Timings.")
                    continue
                try:
                    if key != "speed":
                        rows = STAGES[key][2](client, config["limit"], folder / key)
                    elif client.native_tokens and not config["tokenizer"]:
                        update(stage, method="Server-Timings · exakte Kontextlänge")
                        rows = inference.speed(client, config["repetitions"])
                    else:
                        update(stage, method="llama-benchy 0.4.0 · clientseitiger Durchsatz, angestrebte Kontextlänge")
                        rows = inference.benchy(client, config["repetitions"], config["tokenizer"], folder)
                    total = baseline = valid = trimmed = 0
                    output_tokens = measured = 0
                    cli_seconds = 0.0
                    statuses = set()
                    with (folder / (key + ".jsonl")).open("w", encoding="utf-8") as file:
                        while not self.stop.is_set():
                            row = next(rows, None)
                            if row is None:
                                break
                            row.update(model=client.model, effort=config["effort"])
                            if config["provider"] == "local":
                                row["quantization"] = config["quantization"]
                                if key != "speed" and getattr(client, "generation", None):
                                    row["generation"] = client.generation
                            timing = getattr(client, "timing", {})
                            if timing:
                                row["cloud_usage"] = timing
                            file.write(json.dumps(row, ensure_ascii=False) + "\n")
                            file.flush()
                            count = stage["count"] + 1
                            info = dict(count=count)
                            if timing:
                                output_tokens += timing["output_tokens"]
                                cli_seconds += timing["cli_seconds"]
                                measured += 1
                                info["cloud_usage"] = dict(output_tokens=output_tokens, cli_seconds=cli_seconds,
                                    measured=measured, output_tokens_per_second=output_tokens/cli_seconds)
                            if key == "speed":
                                statuses.add(row["status"])
                                info["samples"] = stage.get("samples", []) + [row]
                            else:
                                total += row["score"]
                                trimmed += int(bool(row.get("removed")))
                                info.update(score=total / count, trimmed=trimmed)
                                if "baseline" in row:
                                    baseline += row["baseline"]
                                    valid += int(row["valid_ranking"])
                                    info.update(baseline=baseline/count, valid=valid)
                            update(stage, **info)
                    if self.stop.is_set():
                        update(stage, status="cancelled")
                    elif not stage["count"]:
                        raise ValueError("Keine auswertbaren Fälle im Datensatz.")
                    elif statuses == {"unsupported"}:
                        update(stage, status="unsupported")
                    elif statuses == {"error"}:
                        update(stage, status="error")
                    elif "error" in statuses or "unsupported" in statuses:
                        update(stage, status="partial")
                    else:
                        update(stage, status="completed")
                except inference.UnsupportedEffort as exc:
                    update(stage, status="error", message=str(exc))
                    raise
                except Exception as exc:
                    update(stage, status="error", message=str(exc)[:1200])
            states = [s["status"] for s in record["results"].values()]
            if all(s == "unsupported" for s in states):
                outcome = "unsupported"
            elif all(s == "error" for s in states):
                outcome = "error"
            elif any(s in ("partial", "unsupported", "error") for s in states):
                outcome = "partial"
        except Exception as exc:
            outcome = "error"
            update(record, message=str(exc)[:1200])
        finally:
            if isinstance(client, inference.Client):
                client.http.close()
            with self.lock:
                for stage in record["results"].values():
                    if stage["status"] in ACTIVE:
                        stage["status"] = "cancelled" if self.stop.is_set() else "skipped"
                update(record, status="cancelled" if self.stop.is_set() else outcome, finished=now())
                self.active = None

