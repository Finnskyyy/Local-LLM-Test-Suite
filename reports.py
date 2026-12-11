"""Browser and offline views of persisted runs. Rendering never contacts a model."""
import json
import os
import re
from datetime import datetime
from html import escape
from itertools import islice
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from providers import NAMES
from sources import ROOT
from suite import ACTIVE, STAGES

PAGE_SIZE = 10
STATES = dict(completed="Fertig", partial="Teilweise", error="Fehler", unsupported="Nicht verfügbar",
              queued="Wartet", running="Läuft", stopping="Stoppt", cancelled="Gestoppt", interrupted="Unterbrochen",
              skipped="Übersprungen", ok="OK")


def h(value):
    return escape(str(value), quote=True)


def num(value, digits=2):
    if value is None:
        return "–"
    return f"{value:,.{digits}f}".rstrip("0").rstrip(".").translate(str.maketrans(",.", ".,")) if digits else f"{value:,}".replace(",", ".")


def percent(value):
    return "–" if value is None else num(100 * value, 1) + " %"


def variant(run):
    config = run["config"]
    model = run.get("model") or config.get("model") or "CLI-Standard"
    if config["provider"] == "local":
        model += " · " + (config.get("quantization") or "Quantisierung unbekannt")
    if effort := config.get("effort"):
        model += " · Thinking " + {"none":"Off","default":"Standard","xhigh":"XHigh"}.get(effort,effort.capitalize())
    return model


def stamp(iso):
    return datetime.fromisoformat(iso).strftime("%d.%m.%Y %H:%M:%S") if iso else "–"


def badge(status):
    return f'<span class="chip {h(status)}">{h(STATES.get(status, status))}</span>'


def table(head, rows):
    return '<div class="scroll"><table><thead><tr>' + "".join(f"<th>{h(x)}</th>" for x in head) + \
        "</tr></thead><tbody>" + "".join("<tr>" + "".join(f"<td>{x}</td>" for x in row) + "</tr>" for row in rows) + "</tbody></table></div>"


def page(title, body, mode="web"):
    if mode == "web":
        css = '<link rel="stylesheet" href="/ui.css"><script defer src="/archive.js"></script>'
        nav = '<nav aria-label="Ansicht"><a href="/#konfiguration">Konfiguration</a><a href="/#ergebnisse">Ergebnisse</a><a href="/archiv" class="current">Laufarchiv</a></nav>'
    else:
        css = ('<style>' + (ROOT / "ui/ui.css").read_text(encoding="utf-8") + '</style>'
               if mode == "single" else '<link rel="stylesheet" href="ui.css">')
        nav = ""
    return (f'<!doctype html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{h(title)} · Modellprüfstand</title>{css}</head><body><header><div class="top wrap"><span class="brand">'
            f'<span class="mark" aria-hidden="true"><i></i><i></i><i></i></span>Modellprüfstand</span>{nav}</div></header>'
            f'<main class="wrap archive"><div class="intro"><h1>{h(title)}</h1></div>{body}</main></body></html>')


def delete_button(run):
    if run["status"] in ACTIVE:
        return ""
    title = h(variant(run) + " · " + stamp(run["started"]))
    return f'<button type="button" class="secondary" data-delete="{h(run["id"])}" data-title="{title}">Aus Archiv löschen</button>'


def index(runs, query):
    filtered = []
    terms = query.casefold().split()
    for r in runs:
        provider = NAMES.get(r["config"]["provider"], r["config"]["provider"])
        when = stamp(r["started"])
        search = f'{variant(r)} {provider} {when} {STATES.get(r["status"])} {r["id"]}'.casefold()
        if all(word in search for word in terms):
            filtered.append([f'<a href="/archiv/{h(r["id"])}/index.html">{h(variant(r))}</a>', h(provider), h(when),
                             badge(r["status"]), str(len(r["results"])), delete_button(r)])
    form = (f'<form class="archive-search" action="/archiv"><label for="q">Läufe suchen</label><div class="actions">'
            f'<input id="q" name="q" type="search" value="{h(query)}" placeholder="Modell, Quantisierung, Datum oder Status">'
            '<button class="secondary">Suchen</button></div></form>')
    content = table(["Modell / Variante", "Zugang", "Beginn", "Status", "Benchmarks", "Aktion"], filtered) if filtered else '<p>Keine passenden Läufe gefunden.</p>'
    return page("Laufarchiv", '<section class="panel report">' + form + content + '</section>')


def stage_name(key):
    return STAGES.get(key, (key, ""))[0]


def status_notes(run):
    notes = []
    for key, s in run["results"].items():
        if s["status"] in ("partial", "error", "unsupported", "interrupted", "cancelled", "skipped"):
            for sample in s.get("samples", []):
                if sample["status"] != "ok":
                    notes.append(f'{stage_name(key)} · {num(sample["depth"], 0)} Tokens · {sample.get("message") or STATES.get(sample["status"])}')
            if not (key == "speed" and any(x["status"] != "ok" for x in s.get("samples", []))):
                notes.append(f'{stage_name(key)} · {s.get("message") or STATES.get(s["status"])}')
    return "".join(f'<p class="note">{h(x)}</p>' for x in notes)


def speed_table(samples):
    rows = ([num(x["depth"], 0), num(x.get("repetition"), 0), num(x.get("prefill")), num(x.get("decode")),
             num(x.get("ttft_generated"), 3), num(x.get("ttft"), 3), num(x.get("cached"), 0), num(x.get("output_tokens"), 0),
             h(x.get("message") or STATES.get(x["status"], x["status"]))] for x in samples)
    return table(["Kontextziel", "Messung", "Prefill (Tok/s)", "Decode (Tok/s)", "Erstes Token inkl. Thinking (s)", "Text-TTFT (s)", "Cache (Tok.)", "Ausgabe (Tok.)", "Status"], rows)


def overview(run, mode="web"):
    c = run["config"]
    meta = f'{NAMES.get(c["provider"], c["provider"])} · {stamp(run["started"])} bis {stamp(run.get("finished"))} · {c.get("limit") or "alle"} Fälle je Qualitätstest'
    rows = []
    for key, s in run["results"].items():
        name = h(stage_name(key))
        if mode != "single":
            name = f'<a href="{h(key)}-1.html">{name}</a>'
        score = percent(s.get("score"))
        if "baseline" in s:
            score += f'<div class="note">TF-IDF {percent(s["baseline"])} · {s.get("valid", 0)}/{s["count"]} gültige Rankings</div>'
        if usage := s.get("cloud_usage"):
            score += f'<div class="note">{num(usage["output_tokens_per_second"])} Ausgabe-Tok/s Ende-zu-Ende · {usage["measured"]}/{s["count"]} Fälle</div>'
        rows.append([name, badge(s["status"]), num(s["count"], 0), score])
    body = f'<section class="panel report"><p>{badge(run["status"])} · {h(meta)}</p>{status_notes(run)}'
    if run.get("message"):
        body += f'<p class="error-text">{h(run["message"])}</p>'
    body += table(["Benchmark", "Status", "Einträge", "Ergebnis"], rows)
    if "speed" in run["results"]:
        speed = run["results"]["speed"]
        body += f'<h2>Geschwindigkeit</h2><p class="note">{h(speed.get("method",""))}</p>' + speed_table(speed.get("samples", []))
    if mode == "web":
        body += '<div class="exports"><a href="index.html?download=1">Übersicht als HTML speichern</a>'
        if run["status"] not in ACTIVE:
            body += '<a href="lauf.zip">Vollständigen Lauf als ZIP speichern</a>' + delete_button(run)
        body += '</div>'
    return page(variant(run), body + '</section>', mode)


def records(folder, run, key):
    count = run["results"][key]["count"]
    file = folder / (key + ".jsonl")
    if file.is_file():
        with file.open(encoding="utf-8") as f:
            for line in islice(f, count):
                yield json.loads(line)
    elif key == "speed":
        yield from run["results"][key].get("samples", [])


def block(title, value):
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, indent=2)
    return f'<h3>{h(title)}</h3><pre>{h(value) if value else "(leer)"}</pre>'


def swe_evidence(folder, case_id):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", case_id):
        return ""
    case = folder / "swe" / case_id
    files = (("Issue aus dem Repository", case/"instance.json"),
             ("SWE-Harness-Prüfbericht", case/"logs"/"run_evaluation"/"eval"/"local"/case_id/"report.json"))
    parts = []
    for label, file in files:
        if file.is_file() and file.resolve().is_relative_to(folder.resolve()):
            data = json.loads(file.read_text(encoding="utf-8"))
            value = data[0].get("problem_statement") if isinstance(data, list) and data else data.get(case_id) if isinstance(data, dict) else None
            if value:
                parts.append(block(label, value))
    return "".join(parts)


def case_card(row, ordinal, evidence=""):
    heading = f'Fall {ordinal} · {row.get("id","")} · {percent(row.get("score"))}'
    body = (block("Gesendete Aufgabe", row["prompt"]) if "prompt" in row else
            '<p class="note">Der gesendete Aufgabentext wurde in diesem Lauf noch nicht gespeichert.</p>')
    if "response" in row:
        body += block("Modellantwort", row["response"])
    if "reference" in row:
        body += block("Referenz", row["reference"])
    if usage := row.get("cloud_usage"):
        body += block("Cloud-Durchsatz Ende-zu-Ende", f'{num(usage["output_tokens"],0)} Ausgabetokens / {num(usage["cli_seconds"])} s CLI-Laufzeit = {num(usage["output_tokens_per_second"])} Tok/s')
    if generation := row.get("generation"):
        body += block("Generationslimit und Ende", f'{generation["max_tokens"]} Tokens · {generation.get("finish_reason") or "Endgrund unbekannt"}')
    for key, label in (("difficulty","Schwierigkeit"), ("passed","Alle Tests bestanden"), ("tests","Testfälle"),
                       ("patch_generated","Patch erzeugt"), ("reason","Begründung"), ("checks","Anweisungen und Prüfung"),
                       ("valid_ranking","Gültige Rangliste"), ("candidates","Kandidaten in TF-IDF-Reihenfolge"),
                       ("ranking","Gewertete Rangliste"), ("removed","Gekürzte Eingabetokens")):
        if key in row:
            value = row[key]
            if isinstance(value, bool):
                value = "Ja" if value else "Nein"
            body += block(label, value)
    if "baseline" in row:
        body += block("TF-IDF-Referenzwert", percent(row["baseline"]))
    return f'<details class="case"><summary>{h(heading)}</summary>{body}{evidence}</details>'


def detail(folder, run, key, number, batch, mode="web"):
    s = run["results"][key]
    pages = max(1, (s["count"] + PAGE_SIZE - 1) // PAGE_SIZE)
    links = []
    if number > 1:
        links.append(f'<a href="{key}-{number-1}.html">← Zurück</a>')
    if number < pages:
        links.append(f'<a href="{key}-{number+1}.html">Weiter →</a>')
    body = f'<section class="panel report"><a href="index.html">← Laufübersicht</a><p>{h(variant(run))} · {h(stamp(run["started"]))}</p>'
    metric = STAGES.get(key, (key, ""))[1]
    body += f'<p>{badge(s["status"])} · {s["count"]} Einträge · {h(metric)}</p>'
    if s.get("message"):
        body += f'<p class="error-text">{h(s["message"])}</p>'
    if not batch:
        body += '<p>Für diese Seite sind keine Einzelergebnisse gespeichert.</p>'
    elif key == "speed":
        body += speed_table(batch)
    else:
        for i, row in enumerate(batch, (number-1)*PAGE_SIZE+1):
            evidence = swe_evidence(folder, row["id"]) if key == "swe" else ""
            body += case_card(row, i, evidence)
    if pages > 1:
        body += f'<div class="exports">Seite {number} von {pages} · {" · ".join(links)}</div>'
    return page(stage_name(key), body + '</section>', mode)


def write_bundle(target, folder, run):
    with ZipFile(target, "w", ZIP_DEFLATED) as z:
        z.writestr("index.html", overview(run, "offline"))
        z.write(ROOT / "ui/ui.css", "ui.css")
        for key in run["results"]:
            rows = iter(records(folder, run, key))
            page_count = max(1, (run["results"][key]["count"] + PAGE_SIZE - 1) // PAGE_SIZE)
            for n in range(1, page_count + 1):
                batch = list(islice(rows, PAGE_SIZE))
                z.writestr(f"{key}-{n}.html", detail(folder, run, key, n, batch, "offline"))
        boundary = folder.resolve()
        for directory, dirs, names in os.walk(folder):
            root = Path(directory)
            dirs[:] = [d for d in dirs if not (root/d).is_symlink() and (root/d).resolve().is_relative_to(boundary)]
            for name in names:
                file = root/name
                if file.is_file() and not file.is_symlink() and file.resolve().is_relative_to(boundary):
                    z.write(file, file.relative_to(folder).as_posix())

