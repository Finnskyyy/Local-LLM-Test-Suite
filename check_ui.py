"""Browser check against the idle app. No provider, grader or start endpoint is called."""
import argparse
import io
import re
import tempfile
from pathlib import Path
from zipfile import ZipFile
from playwright.sync_api import expect, sync_playwright

args = argparse.ArgumentParser()
args.add_argument("--offline-run", help="Zusätzlich das gespeicherte ZIP dieses Laufs offline im Browser prüfen")
offline_run = args.parse_args().offline_run

with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="msedge", args=["--disable-gpu"])
    page = browser.new_page(viewport={"width": 1366, "height": 900}, locale="de-DE")
    errors, unexpected = [], []
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    def read_only(route):
        if route.request.method != "GET":
            unexpected.append(route.request.url)
            route.abort()
        else:
            route.continue_()
    page.route("**/*", read_only)
    page.goto("http://127.0.0.1:8765/")
    page.wait_for_selector("#activity:text('Bereit')")
    assert page.get_by_role("checkbox").count() == 9
    def fake_models(route):
        if route.request.post_data_json.get("provider") == "codex":
            route.fulfill(json={"models":["fixture-1-light"], "display_names":{"fixture-1-light":"Fixture-1-Light"},
                                "efforts":{"fixture-1-light":["low","high","max"]}})
        else:
            route.fulfill(json={"models":["fixture","other"], "quantizations":{"fixture":"UD-Q6_K_XL","other":""},
                                "efforts":{"fixture":["none","max"],"other":None}})
    page.route("**/api/models", fake_models)
    page.locator("#models").click()
    expect(page.locator("#quantization")).to_have_value("UD-Q6_K_XL")
    assert page.locator("#effort option").all_text_contents() == ["Standard","Off","Max"]
    assert not page.locator("#quantization").is_editable()
    page.locator("#model").fill("other")
    assert page.locator("#quantization").is_editable()
    assert not page.locator("#quantization").input_value()
    page.locator("#quantization").fill("Q8_0")
    submitted = []
    def fake_start(route):
        submitted.append(route.request.post_data_json)
        route.fulfill(status=400, json={"error":"UI-Prüfung mit simuliertem Start"})
    page.route("**/api/start", fake_start)
    page.locator("#start").click()
    expect(page.locator("#alert")).to_have_text("UI-Prüfung mit simuliertem Start")
    assert (submitted[0]["model"],submitted[0]["quantization"]) == ("other","Q8_0")
    for provider in ("codex", "claude", "gemini"):
        page.locator("#provider").select_option(provider)
        assert page.locator("#login").is_visible()
        assert page.locator("#quantField").is_hidden()
        assert page.locator("#check-speed").is_disabled()
        assert not page.locator("#check-speed").is_checked()
        if provider == "codex":
            page.locator("#models").click()
            expect(page.locator('#modelsList option[value="fixture-1-light"]')).to_have_text("Fixture-1-Light")
            expect(page.locator("#model")).to_have_value("")
            page.locator("#model").fill("fixture-1-light")
            assert page.locator("#effort option").all_text_contents() == ["Standard","Low","High","Max"]
            page.locator("#effort").select_option("max")
            page.locator("#start").click()
            expect(page.locator("#alert")).to_have_text("UI-Prüfung mit simuliertem Start")
            assert submitted[-1]["model"] == "fixture-1-light"
            assert submitted[-1]["effort"] == "max"
    page.locator("#provider").select_option("local")
    assert page.locator("#check-speed").is_checked()
    page.locator("#navResults").click()
    page.wait_for_selector("#results:visible")
    assert page.locator("#empty").is_visible() or page.locator("#history").is_visible()
    # Read a real persisted report when available. This also checks the links from the live dashboard.
    if page.locator("#history").is_visible():
        page.get_by_role("link",name="Lauf im Archiv öffnen").click()
        expect(page.get_by_role("link",name="Übersicht als HTML speichern")).to_be_visible()
        stage_link = page.locator("tbody a").first
        if stage_link.count():
            stage_link.click()
            expect(page.get_by_role("link",name="← Laufübersicht")).to_be_visible()
        page.get_by_role("link",name="Laufarchiv",exact=True).click()
        expect(page.get_by_label("Läufe suchen")).to_be_visible()
        remove = page.get_by_role("button",name="Aus Archiv löschen").first
        if remove.count():
            # Block the real mutation at the network boundary even when confirming.
            attempts = []
            def fake_delete(route):
                attempts.append(route.request.post_data_json["id"])
                route.fulfill(json={"ok":True})
            page.route("**/api/delete",fake_delete)
            page.once("dialog",lambda dialog: dialog.dismiss())
            remove.click()
            assert not attempts
            page.once("dialog",lambda dialog: dialog.accept())
            with page.expect_navigation():
                remove.click()
            assert len(attempts)==1
        page.get_by_role("link",name="Ergebnisse",exact=True).click()
        page.wait_for_selector("#results:visible")
    # Display two fictional archived runs in this browser only.
    row = dict(id="20261201-080000-aaa00001", model="Fixture", started="2026-12-01T08:00:00+01:00",
               config=dict(provider="local", model="Fixture", quantization="Q6_K", limit=1), status="completed",
               results=dict(contracts=dict(count=1, score=1, status="completed"),speed=dict(count=0,status="unsupported")))
    other = {**row, "id":"20261201-080000-aaa00002","config":{**row["config"],"quantization":"Q8_0"}}
    old = {**row, "id":"20261201-080000-aaa00003", "config":dict(provider="local",model="Fixture",limit=1)}
    page.route("**/api/state", lambda route: route.fulfill(json={"active":None,"runs":[row,other,old]}))
    page.wait_for_selector('#run option[value="20261201-080000-aaa00001"]',state="attached")
    page.locator("#compare").select_option(other["id"])
    assert page.locator("#report table").first.locator("th").all_text_contents() == ["Benchmark / Metrik","Fixture · Q6_K","Fixture · Q8_0"]
    assert "Geschwindigkeit · Fixture · Q8_0" in page.locator("#report").inner_text()
    assert "Quantisierung unbekannt" in page.locator("#run option").last.inner_text()
    page.set_viewport_size({"width":390,"height":844})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator("#navConfig").click()
    page.wait_for_selector("#config:visible")
    assert page.locator("#start").is_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not errors, errors
    assert not unexpected, unexpected
    if offline_run:
        assert re.fullmatch(r"\d{8}-\d{6}-[a-f0-9]{8}",offline_run)
        bundle = page.request.get("http://127.0.0.1:8765/archiv/"+offline_run+"/lauf.zip")
        assert bundle.ok
        offline = browser.new_context(offline=True)
        tab = offline.new_page()
        with tempfile.TemporaryDirectory() as temp, ZipFile(io.BytesIO(bundle.body())) as archive:
            assert archive.testzip() is None
            for name in archive.namelist():
                if re.fullmatch(r"index\.html|ui\.css|[a-z]+-\d+\.html",name):
                    (Path(temp)/name).write_bytes(archive.read(name))
            tab.goto((Path(temp)/"index.html").as_uri())
            for link in tab.locator("tbody a").evaluate_all("(links) => links.map(a=>a.href)"):
                tab.goto(link)
                expect(tab.get_by_role("link",name="← Laufübersicht")).to_be_visible()
                if tab.locator("summary").count():
                    tab.locator("summary").first.click()
                    expect(tab.get_by_text("Modellantwort",exact=True).first).to_be_visible()
        offline.close()
    browser.close()
    print("Oberfläche, Anbieterwechsel, Ergebnisvergleich und Mobilansicht geprüft.")

