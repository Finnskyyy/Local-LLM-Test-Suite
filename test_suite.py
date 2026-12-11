"""Offline integration checks. All endpoints, providers and task records are synthetic."""
import json
import os
import re
import io
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

import requests

import app
import inference
import providers
import suite
import tasks


@contextmanager
def server(handler, **attrs):
    http = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    for k, v in attrs.items():
        setattr(http, k, v)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{http.server_port}"
    finally:
        http.shutdown()
        thread.join()
        http.server_close()


class FakeChat(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_data(self, obj, stream=False):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream" if stream else "application/json")
        self.end_headers()
        if stream:
            for event in obj:
                self.wfile.write(("data: " + json.dumps(event) + "\n\n").encode())
            self.wfile.write(b"data: [DONE]\n\n")
        else:
            self.wfile.write(json.dumps(obj).encode())

    def do_GET(self):
        if self.path == "/v1/models":
            self.send_data({"data": [{"id": "fixture", "context_length": 1000,
                                     "reasoning":{"supported_efforts":["none","max"]}}]})
        else:
            self.send_data({"model_alias": "fixture", "model_path": "weights/fixture-UD-Q6_K_XL-BF16.basalt",
                            "default_generation_settings": {"n_ctx": 1000}})

    def do_POST(self):
        q = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if q.get("model") != "fixture":
            self.send_error(400, "Modell-ID fuer diesen Server erforderlich")
            return
        if self.path == "/tokenize":
            self.send_data({"tokens": list(q["content"].encode())})
        elif self.path == "/detokenize":
            self.send_data({"content": bytes(q["tokens"]).decode()})
        elif self.path == "/apply-template":
            self.send_data({"prompt": "!" + q["messages"][0]["content"]})
        elif q.get("stream"):
            self.send_data([{"choices":[{"delta":{"role":"assistant"}}]},
                            {"choices":[{"delta":{"content":"sample"}}]},
                            {"timings":{"cache_n":1,"prompt_per_second":123,"predicted_per_second":12}},
                            {"usage":{"prompt_tokens":len(q["messages"][0]["content"])+1,
                                      "completion_tokens":12}}], True)
        else:
            self.send_data({"choices":[{"message":{"content":"A"}}]})


def wait_done(runner):
    end = time.monotonic() + 10
    while runner.snapshot()["active"] and time.monotonic() < end:
        time.sleep(0.01)
    assert not runner.snapshot()["active"]
    return runner.snapshot()["runs"][0]


class SuiteTest(unittest.TestCase):
    def test_archive_search_and_pagination_after_restart(self):
        run_id = "20261211-080000-aaa00001"
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)/run_id
            folder.mkdir()
            record = dict(id=run_id, started="2026-12-11T08:00:00+01:00", status="completed",
                          config=dict(model="Fixture",provider="local",quantization="Q8_0",limit=11),
                          results={"contracts":dict(status="completed",count=11,score=0)})
            suite.save(folder,record)
            rows = [dict(id=str(n),score=0,response="<script>alien()</script>",reference="Yes") for n in range(11)]
            (folder/"contracts.jsonl").write_text("\n".join(map(json.dumps,rows))+"\n",encoding="utf-8")
            with server(app.Handler, suite=suite.Suite(temp)) as dashboard:
                root = dashboard+"/archiv/"
                self.assertIn(run_id, requests.get(root,params={"q":"fixture Q8"}).text)
                self.assertNotIn(run_id, requests.get(root,params={"q":"Q6"}).text)
                path = root+run_id+"/"
                pg = requests.get(path+"contracts-2.html")
                self.assertIn("Fall 11",pg.text)
                self.assertIn("noch nicht gespeichert",pg.text)
                self.assertNotIn("<script>alien()",pg.text)
                self.assertIn("&lt;script&gt;alien()",pg.text)
                self.assertEqual(requests.get(path+"contracts-3.html").status_code,404)
                single = requests.get(path+"index.html?download=1")
                self.assertIn("attachment",single.headers["Content-Disposition"])
                self.assertIn("<style>",single.text)
                with ZipFile(io.BytesIO(requests.get(path+"lauf.zip").content)) as zipped:
                    self.assertIn("contracts-2.html",zipped.read("contracts-1.html").decode())
                    self.assertIn("Fall 11",zipped.read("contracts-2.html").decode())

    def test_exact_prompt_length_when_cut_skips_one_token(self):
        # A space merges with the newline at the document boundary.
        class Tokenizer:
            def tokens(self, text):
                return re.findall(r" \n|.|\n", text)
            def count(self, text):
                return len(self.tokens(text))
            def decode(self, tokens):
                return "".join(tokens)
        client = Tokenizer()
        self.assertEqual(client.count(inference.sized_prompt(client, 127, "fixture\n")), 127)

    def test_only_one_dashboard_owns_a_port(self):
        with app.DashboardServer(("127.0.0.1", 0), app.Handler) as first:
            with self.assertRaises(OSError):
                with app.DashboardServer(first.server_address, app.Handler):
                    pass

    @unittest.skipUnless(os.environ.get("CHECK_DOCKER_FIXTURE") == "1", "Optionaler CPU-Containercheck")
    def test_isolated_grader_fixture(self):
        case = dict(public_test_cases=json.dumps([{"input":"3\n","output":"6\n"}]),
                    private_test_cases="[]", metadata="{}")
        for code, expected in (("print(int(input()) * 2)", True), ("print(0)", False)):
            self.assertEqual(tasks.grade_lcb(case, code)["passed"], expected)

    def test_idle_then_post_real_queue_with_fixture_dataset(self):
        with tempfile.TemporaryDirectory() as temp, server(FakeChat) as base:
            runner = suite.Suite(temp)
            with server(app.Handler, suite=runner) as dashboard:
                payload = dict(provider="local", base=base, model="fixture", limit=1, repetitions=1,
                               stages=["knowledge","speed"])
                self.assertEqual(requests.get(dashboard + "/api/state").json(), {"active":None,"runs":[]})
                blocked = requests.post(dashboard + "/api/start", json=payload, headers={"Origin":"http://example.test"})
                self.assertEqual(blocked.status_code, 403)
                self.assertEqual(providers.list_models(base + "/v1"), ["fixture"])
                catalog = requests.post(dashboard + "/api/models", json={"base":base}).json()
                self.assertEqual(catalog["quantizations"], {"fixture":"UD-Q6_K_XL"})
                data = [{"question_id": 1,"question":"Fixture?", "options":["one","two"],"answer":"A"}]
                import pyarrow as pa
                import pyarrow.parquet as pq
                file = Path(temp)/"synthetic.parquet"
                pq.write_table(pa.Table.from_pylist(data), file)
                original = inference.speed
                with patch.object(tasks, "source", return_value=file), patch.object(
                    inference, "speed", lambda c,r:original(c,r,(200,990))):
                    res = requests.post(dashboard + "/api/start", json=payload)
                    res.raise_for_status()
                    record = wait_done(runner)
                stages = record["results"]
                self.assertEqual(list(stages), ["speed","knowledge"])
                self.assertEqual(stages["knowledge"]["score"], 1)
                first, second = stages["speed"]["samples"]
                self.assertEqual((first["input_tokens"],first["prefill"],first["decode"]),(200,123,12))
                self.assertGreater(first["ttft"], 0)
                self.assertEqual((second["status"],record["status"]),("unsupported","partial"))
                path = dashboard + "/export/" + res.json()["id"] + "/knowledge.jsonl"
                self.assertEqual(requests.get(path).json()["response"], "A")
                self.assertEqual(requests.get(path).json()["quantization"], "UD-Q6_K_XL")
                report = requests.get(dashboard + "/export/" + res.json()["id"] + "/run.json").json()
                self.assertEqual(report["config"]["quantization"], "UD-Q6_K_XL")
                archive = dashboard + "/archiv/" + record["id"] + "/"
                overview = requests.get(archive + "index.html")
                self.assertEqual(overview.status_code, 200)
                self.assertIn("UD-Q6_K_XL", overview.text)
                self.assertIn("knowledge-1.html", overview.text)
                case = requests.get(archive + "knowledge-1.html")
                self.assertIn("Fixture?", case.text)
                self.assertIn("Modellantwort", case.text)
                bundle = requests.get(archive + "lauf.zip")
                bundle.raise_for_status()
                with ZipFile(io.BytesIO(bundle.content)) as zipped:
                    self.assertIn("knowledge-1.html", zipped.namelist())
                    self.assertIn("index.html", zipped.namelist())
                    self.assertEqual(zipped.read("run.json"), (Path(temp)/record["id"]/"run.json").read_bytes())
                self.assertEqual(suite.Suite(temp).snapshot(), runner.snapshot())

    def test_variant_change_before_start(self):
        with tempfile.TemporaryDirectory() as temp, server(FakeChat) as base:
            runner = suite.Suite(temp)
            runner.start(dict(provider="local", base=base, model="fixture", quantization="Q8_0", stages=["speed"]))
            record = wait_done(runner)
            self.assertEqual(record["status"], "error")
            self.assertIn("UD-Q6_K_XL", record["message"])
            self.assertEqual(record["results"]["speed"]["count"], 0)

    def test_only_use_matching_quantization_metadata(self):
        props = {"model_alias":"one", "model_path":"weights/one-Q8_0.gguf"}
        self.assertEqual(inference.weight_quantization({"id":"two"}, props, 2), "")
        self.assertEqual(inference.weight_quantization({"id":"two:Q6_K"}, props, 2), "Q6_K")
        self.assertEqual(inference.weight_quantization({"id":"two","details":{"quantization_level":"Q5_K_M"}}, props, 2), "Q5_K_M")

    def test_manual_quantization_on_unknown_model(self):
        client = SimpleNamespace(limit=None, native_tokens=False, model="fixture", quantization="")
        def case(*args):
            yield dict(id="fixture", score=1)
        with tempfile.TemporaryDirectory() as temp, patch.object(providers, "connect", return_value=client), patch.dict(
                suite.STAGES, {"contracts":("fixture","fixture",case)}):
            runner = suite.Suite(temp)
            payload = dict(provider="local", base="http://127.0.0.1:1", model="fixture", stages=["contracts"])
            runner.start(payload)
            self.assertEqual(wait_done(runner)["status"], "error")
            for value in ("Q6_K","Q8_0"):
                key = runner.start(dict(payload, quantization=value))
                wait_done(runner)
                item = runner.records[key]
                self.assertEqual(item["status"], "completed")
                self.assertEqual(item["config"]["quantization"], value)

    def test_provider_transports(self):
        for provider in providers.BIN:
            with self.subTest(provider=provider):
                def stub(selected, args, *, prompt="", directory=None, **kw):
                    self.assertEqual(selected, provider)
                    self.assertIn("fixture-model", args)
                    if provider=="codex":
                        self.assertEqual(prompt,"Testtext")
                        (Path(directory)/"reply.txt").write_text("OK",encoding="utf-8")
                        self.assertIn("--json", args)
                        output=json.dumps({"type":"turn.completed","usage":{"output_tokens":30,"reasoning_output_tokens":12}})
                    elif provider=="claude":
                        self.assertEqual(prompt,"Testtext")
                        output=json.dumps({"result":"OK","is_error":False,"usage":{"output_tokens":30}})
                    else:
                        self.assertEqual(json.loads(prompt)["message"]["content"],"Testtext")
                        output=json.dumps({"event":"result","result":{"response":"OK","status":"SUCCESS","usage":{"output_tokens":30}}})
                    return SimpleNamespace(returncode=0,stdout=output,stderr="")
                with patch.object(providers,"status",return_value={"ready":True}), patch.object(providers,"run",stub):
                    client = providers.Subscription(provider,"fixture-model")
                    self.assertEqual(client.answer("Testtext",10),"OK")
                    self.assertEqual(client.timing["output_tokens"], 30)
                    self.assertAlmostEqual(client.timing["output_tokens_per_second"],30 / client.timing["cli_seconds"])

    def test_codex_display_name_uses_catalog_id_in_exec(self):
        catalog = {"models":[{"slug":"fixture-1-light", "display_name":"Fixture-1-Light", "visibility":"list"},
                             {"slug":"fixture-1.1-pro", "display_name":"Fixture-1.1 Pro", "visibility":"list"}]}
        def fake_cli(provider, args, **kw):
            if args == ["debug","models"]:
                return SimpleNamespace(returncode=0, stdout=json.dumps(catalog))
            self.assertEqual(args[0], "exec")
            model_id = args[args.index("--model") + 1]
            self.assertIn(model_id, ["fixture-1-light","fixture-1.1-pro"])
            (Path(kw["directory"])/"reply.txt").write_text(model_id, encoding="utf-8")
            return SimpleNamespace(returncode=0, stdout="")
        with patch.object(providers, "status", return_value={"ready":True}), patch.object(providers, "run", fake_cli):
            for name, slug in (("Fixture-1-Light","fixture-1-light"),("Fixture-1.1 Pro","fixture-1.1-pro")):
                client = providers.Subscription("codex", name)
                self.assertEqual(client.answer("Fixture", 10), slug)
                self.assertEqual(client.model, slug)

    def test_effort_passed_and_unknown_level_rejected(self):
        catalog = dict(models=["model"], display_names={"model":"Model"}, efforts={"model":["max"]})
        with patch.object(providers, "status",return_value={"ready":True}), patch.object(providers, "cloud_catalog",return_value=catalog):
            for provider in providers.BIN:
                c = providers.Subscription(provider,"model","max")
                if provider=="codex":
                    self.assertIn('model_reasoning_effort="max"',c.model_args)
                else:
                    self.assertEqual(c.model_args[-2:], ["--effort","max"])
                with self.assertRaisesRegex(ValueError,"nicht bestätigt"):
                    providers.Subscription(provider,"model","none")
        with server(FakeChat) as base:
            for level in ("none","max"):
                c=inference.Client(base,"fixture",level)
                self.assertEqual(c.payload("fixture")["reasoning_effort"],level)
                c.http.close()
            with self.assertRaisesRegex(ValueError,"nicht bestätigt"):
                inference.Client(base,"fixture","low")

    def test_cloud_usage_effort_and_archive_delete(self):
        # Two measured answers with different lengths exercise the weighted benchmark rate.
        client=SimpleNamespace(model="fixture-1-light",limit=None,effort="high",native_tokens=False,timing={})
        def cases(c,limit,folder):
            for i,(tokens,seconds) in enumerate([(10,1),(20,4)]):
                c.timing=dict(output_tokens=tokens,cli_seconds=seconds,output_tokens_per_second=tokens/seconds)
                yield dict(id=str(i),score=1,response="fixture")
        with tempfile.TemporaryDirectory() as temp, patch.object(providers,"connect",return_value=client), patch.dict(
                suite.STAGES,{"contracts":("Fixture","Fixture",cases)}):
            runner=suite.Suite(temp)
            key=runner.start(dict(provider="codex",model="Fixture-1-Light",effort="high",stages=["contracts"]))
            record=wait_done(runner)
            self.assertEqual(record["results"]["contracts"]["cloud_usage"]["output_tokens_per_second"],6)
            folder=Path(temp)/key
            row=json.loads((folder/"contracts.jsonl").read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual((row["effort"],row["model"],row["cloud_usage"]["output_tokens"]),("high","fixture-1-light",10))
            with server(app.Handler,suite=runner) as dashboard:
                html=requests.get(dashboard+"/archiv/"+key+"/index.html").text
                self.assertIn("Thinking High",html)
                self.assertIn("6 Ausgabe-Tok/s",html)
                runner.active=key
                self.assertEqual(requests.post(dashboard+"/api/delete",json={"id":key}).status_code,400)
                runner.active=None
                self.assertEqual(requests.post(dashboard+"/api/delete",json={"id":"../.."}).status_code,400)
                requests.post(dashboard+"/api/delete",json={"id":key}).raise_for_status()
                self.assertEqual(requests.get(dashboard+"/archiv/"+key+"/index.html").status_code,404)
            self.assertFalse(folder.exists())
            self.assertTrue((Path(temp)/".papierkorb"/key/"contracts.jsonl").is_file())
            self.assertEqual(suite.Suite(temp).snapshot()["runs"],[])

    def test_benchy_report_in_dashboard_units(self):
        def fake_cli(args, **kw):
            self.assertEqual(args[args.index("--tokenizer") + 1], "fixture-tokenizer")
            run = {"pp_throughput":{"values":[1000]}, "tg_throughput":{"values":[12]},
                   "e2e_ttft":{"values":[235]}}
            Path(args[-1]).write_text(json.dumps({"benchmarks":[run]}), encoding="utf-8")
        with tempfile.TemporaryDirectory() as temp, patch.object(inference.subprocess, "run", fake_cli):
            client = SimpleNamespace(limit=1024, base="http://127.0.0.1:1", model="unused")
            rows = list(inference.benchy(client, 1, "fixture-tokenizer", Path(temp), (256, 2000)))
            self.assertEqual((rows[0]["prefill"],rows[0]["decode"],rows[0]["ttft"]), (1000,12,0.235))
            self.assertEqual(rows[1]["status"],"unsupported")

    def test_quality_adapters_with_synthetic_files(self):
        import pyarrow as pa
        import pyarrow.parquet as pq
        client = SimpleNamespace(native_tokens=False, answer=lambda prompt, budget:"Blue")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = root / "docs.zip"
            with ZipFile(archive, "w") as out:
                row = dict(_id="demo",context="The label is blue.",input="Which colour?",answers=["blue"])
                for name in tasks.DOC_SETS:
                    out.writestr("data/" + name + ".jsonl",json.dumps(row)+"\n")
            with patch.object(tasks,"source",return_value=archive):
                self.assertEqual(next(tasks.documents(client,1,root))["score"],1)
            comparison = root / "compare.parquet"
            pq.write_table(pa.Table.from_pylist([dict(id="demo",type="comparison",question="Shared colour?",
                answer="Blue",context={"title":["A","B"],"sentences":[["blue."],["blue."]]})]),comparison)
            with patch.object(tasks,"source",return_value=comparison):
                self.assertEqual(next(tasks.comparison(client,1,root))["score"],1)
            tsv = root / "clause.tsv"
            tsv.write_text("text\tanswer\nFixture clause\tBlue\n", encoding="utf-8")
            with patch.object(tasks,"source",return_value=tsv):
                self.assertEqual(next(tasks.contracts(client,1,root))["score"],1)
            ifeval = root / "ifeval.jsonl"
            ifeval.write_text(json.dumps(dict(key=1,instruction_id_list=["startend:end_checker"],
                prompt="End with Blue",kwargs=[{"end_phrase":"Blue"}])),encoding="utf-8")
            with patch.object(tasks,"source",return_value=ifeval):
                self.assertEqual(next(tasks.instructions(client,1,root))["score"],1)
            for name, items in {
                "corpus.jsonl":[dict(_id=str(i),title="Example",text="blue" if i==0 else "red") for i in range(10)],
                "queries.jsonl":[dict(_id="q",text="blue")],
                "qrels/test.jsonl":[{"query-id":"q","corpus-id":"0","score":1}],
            }.items():
                dest=root/name
                dest.parent.mkdir(exist_ok=True)
                dest.write_text("\n".join(map(json.dumps,items)),encoding="utf-8")
            with patch.object(tasks,"source",lambda key,name:root/name):
                search = next(tasks.retrieval(client,1,root))
                self.assertEqual((search["baseline"],search["score"],search["valid_ranking"]),(1,1,False))

    def test_swe_harness_result_mapping(self):
        row = dict(instance_id="fixture__repo-1",text="Fixture",patch="",test_patch="")
        def fake_harness(command, cwd, **kw):
            self.assertIn("swebench.harness.run_evaluation", command[-1])
            self.assertTrue((cwd/"prediction.jsonl").is_file())
            output=dict(resolved_ids=[row["instance_id"]],unresolved_ids=[],empty_patch_ids=[])
            (cwd/"local.eval.json").write_text(json.dumps(output),encoding="utf-8")
            return SimpleNamespace(returncode=0)
        with tempfile.TemporaryDirectory() as temp, patch.object(tasks.subprocess,"run",fake_harness):
            self.assertEqual(tasks.grade_swe(row,"fixture patch", Path(temp)),1)

    def test_cancel_between_cases_and_reject_concurrent_run(self):
        entered, finish = threading.Event(), threading.Event()
        client = SimpleNamespace(limit=None, native_tokens=False, model="fixture")
        def staged(c, limit, folder):
            entered.set()
            finish.wait(5)
            yield dict(id="fixture",score=1)
            self.fail("A second case started after cancellation")
        with tempfile.TemporaryDirectory() as temp, patch.object(providers, "connect", return_value=client), patch.dict(
                suite.STAGES, {"contracts":("fixture","fixture",staged)}):
            runner = suite.Suite(temp)
            payload = dict(provider="codex", stages=["contracts","docs"], limit=3)
            key = runner.start(payload)
            self.assertTrue(entered.wait(4))
            try:
                with self.assertRaises(ValueError):
                    runner.start(payload)
                runner.cancel(key)
            finally:
                finish.set()
            record = wait_done(runner)
            self.assertEqual(record["status"],"cancelled")
            self.assertEqual(record["results"]["contracts"]["count"],1)
            self.assertEqual(record["results"]["docs"]["status"],"cancelled")

    def test_missing_login_blocks_prompt(self):
        with patch.object(providers,"status",return_value={"ready":False,"detail":"Anmeldung erforderlich"}), patch.object(providers,"run") as call:
            with self.assertRaises(ValueError):
                providers.Subscription("claude","fixture")
            call.assert_not_called()


if __name__ == "__main__":
    unittest.main()

