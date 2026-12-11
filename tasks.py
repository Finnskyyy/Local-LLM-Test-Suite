"""Frozen benchmark inputs, reference graders and single-attempt local protocols."""
import csv
import json
import math
import re
import string
import subprocess
from collections import Counter, defaultdict
from itertools import islice, zip_longest
from zipfile import ZipFile

import pyarrow.parquet as pq
import yaml

from sources import ROOT, jsonlines, source

LCB_IMAGE = "lllm-livecode:28fef95"
DOC_SETS = ("hotpotqa", "2wikimqa", "musique")


def take(items, limit):
    return islice(items, limit)


def answer_fit(client, prompt, budget):
    # Preserve the question/instructions at the ends. Surface any truncation in the record.
    if not client.native_tokens:
        return client.answer(prompt, budget), 0, prompt
    original = client.count(prompt)
    removed = 0
    if original + budget + 16 > client.limit:
        ids = client.tokens(prompt)
        removed = original + budget + 32 - client.limit
        keep = len(ids) - removed
        if keep < 128:
            raise ValueError("Zu wenig Kontext für Eingabe und Antwortbudget.")
        prompt = client.decode(ids[:keep // 2]) + "\n[...]\n" + client.decode(ids[-(keep // 2):])
    return client.answer(prompt, budget), removed, prompt


def extract_code(text, languages):
    matches = re.findall(r"\x60{3}(" + languages + r")[ \t]*\r?\n(.*?)\x60{3}", text, re.S | re.I)
    return matches[-1][1] if matches else text.strip()


def grade_lcb(row, code):
    payload = {key: row[key] for key in ("public_test_cases", "private_test_cases", "metadata")}
    payload["candidate"] = code
    # timeout(1) lives inside the container, so an expired candidate is killed with the container.
    output = subprocess.run(
        ["wsl", "-e", "docker", "run", "--rm", "-i", "--network", "none", "--read-only",
         "--tmpfs", "/tmp:size=64m", "--memory", "1g", "--cpus", "1", "--pids-limit", "64",
         "--cap-drop=ALL", "--security-opt=no-new-privileges", "--entrypoint", "timeout",
         LCB_IMAGE, "-k", "2", "240", "python", "-B", "livecode.py"],
        input=json.dumps(payload), capture_output=True, encoding="utf-8", errors="replace", timeout=300)
    if output.returncode == 124:
        return {"passed": False, "reason": "240 s Zeitlimit"}
    if output.returncode:
        raise RuntimeError(output.stderr[-1500:] or f"Docker Exit {output.returncode}")
    return json.loads(output.stdout.strip().splitlines()[-1])


def livecode(client, limit, folder):
    rows = (r for r in jsonlines(source("coding")) if r["difficulty"] in ("medium", "hard"))
    for row in take(rows, limit):
        starter = row.get("starter_code")
        instruction = ("Implement this interface:\n" + starter if starter else
                       "Read from standard input and write to standard output.")
        prompt = f"{row['question_content']}\n{instruction}\nReturn only the complete Python program."
        output, removed, sent = answer_fit(client, prompt, 4096)
        code = extract_code(output, "python|py|")
        result = grade_lcb(row, code)
        yield dict(id=row["question_id"], score=int(result["passed"]), difficulty=row["difficulty"],
                   prompt=sent, removed=removed, response=output, **result)


def grade_swe(row, patch, folder):
    case = folder / row["instance_id"]
    case.mkdir(parents=True, exist_ok=True)
    instance = {k: v for k, v in row.items() if k != "text"}
    (case / "instance.json").write_text(json.dumps([instance]), encoding="utf-8")
    pred = dict(instance_id=row["instance_id"], model_name_or_path="local", model_patch=patch)
    (case / "prediction.jsonl").write_text(json.dumps(pred) + "\n", encoding="utf-8")
    if not patch.strip():
        return 0
    command = ['wsl', '-e', 'bash', '-lc',
               'exec "$HOME/.local/share/lllm-bench/swe/bin/python" -m swebench.harness.run_evaluation '
               '--dataset_name instance.json --predictions_path prediction.jsonl '
               '--max_workers 1 --run_id eval --cache_level none --timeout 1200']
    with (case / "harness.log").open("w", encoding="utf-8") as log:
        process = subprocess.run(command, cwd=case, stdout=log, stderr=subprocess.STDOUT)
    report = case / "local.eval.json"
    if process.returncode or not report.is_file():
        raise RuntimeError(f"SWE-Auswertung fehlgeschlagen: {case / 'harness.log'}")
    result = json.loads(report.read_text(encoding="utf-8"))
    item = row["instance_id"]
    if item in result["resolved_ids"]:
        return 1
    if item in result["unresolved_ids"] or item in result["empty_patch_ids"]:
        return 0
    # An unapplicable model diff is a failed solution. Infrastructure errors stay distinct.
    logs = list(case.glob("logs/run_evaluation/eval/local/*/run_instance.log"))
    if logs and ">>>>> Patch Apply Failed" in logs[0].read_text(encoding="utf-8", errors="replace"):
        return 0
    raise RuntimeError(f"SWE-Instanz ohne gültiges Testergebnis: {case / 'harness.log'}")


def swe(client, limit, folder):
    rows = pq.read_table(source("swe")).to_pylist()
    for row in take(rows, limit):
        output, removed, sent = answer_fit(client, row["text"], 4096)
        patch = extract_code(output, "diff|patch|")
        tags = re.findall(r"<patch>(.*?)</patch>", patch, re.S)
        if tags:
            patch = tags[-1]
        match = re.search(r"(?m)^(?:diff --git |--- (?:a/|/dev/null))", patch)
        patch = patch[match.start():].strip() + "\n" if match else ""
        score = grade_swe(row, patch, folder)
        yield dict(id=row["instance_id"], score=score, response=output, removed=removed,
                   prompt=sent, patch_generated=bool(patch))


def contracts(client, limit, folder):
    from importlib.metadata import distribution
    taskdir = distribution("lm_eval").locate_file("lm_eval/tasks/legalbench")
    groups = []
    for path in sorted(taskdir.glob("contract_nli_*.yaml")):
        task = yaml.safe_load(path.read_text(encoding="utf-8"))
        name = task["dataset_name"]
        samples = []
        prefix = task["description"]
        for split in ("train", "test"):
            with source("contracts", f"data/{name}/{split}.tsv").open(encoding="utf-8") as f:
                rows = list(csv.DictReader(f, delimiter="\t"))
            if split == "train":
                for row in rows[:task.get("num_fewshot", 8)]:
                    prefix += f"Clause: {row['text']}\nLabel: {row['answer']}\n\n"
            else:
                for i, row in enumerate(rows):
                    samples.append((f"{name}/{i}", prefix + f"Clause: {row['text']}\nLabel:", row["answer"]))
        groups.append(samples)
    if len(groups) != 14:
        raise ValueError("Die installierte lm-eval-Version enthält nicht die 14 ContractNLI-Tasks.")
    cases = (item for group in zip_longest(*groups) for item in group if item is not None)
    for key, prompt, gold in take(cases, limit):
        answer, removed, sent = answer_fit(client, prompt, 15)
        value = answer.strip().splitlines()[:1]
        label = (value or [""])[0].strip().rstrip(".!").casefold()
        yield dict(id=key, score=int(label == gold.casefold()), reference=gold, response=answer, removed=removed, prompt=sent)


def words(text):
    text = re.sub(r"\b(a|an|the)\b", " ", text.lower().translate(str.maketrans("", "", string.punctuation)))
    return text.split()


def f1(answer, gold):
    a, b = words(answer), words(gold)
    overlap = sum((Counter(a) & Counter(b)).values())
    return 2 * overlap / (len(a) + len(b)) if overlap else 0


def documents(client, limit, folder):
    with ZipFile(source("docs")) as archive:
        groups = [archive.read(f"data/{name}.jsonl").splitlines() for name in DOC_SETS]
    cases = ((name, json.loads(line)) for group in zip_longest(*groups)
             for name, line in zip(DOC_SETS, group) if line)
    for name, row in take(cases, limit):
        prompt = ("Answer the question based on the given passages. Only give the answer, without explanation.\n\n"
                  f"The following are given passages.\n{row['context']}\n\nQuestion: {row['input']}\nAnswer:")
        answer, removed, sent = answer_fit(client, prompt, 32)
        yield dict(id=f"{name}/{row['_id']}", score=max(f1(answer, ref) for ref in row["answers"]),
                   reference=row["answers"], response=answer, removed=removed, prompt=sent)


def comparison(client, limit, folder):
    batches = pq.ParquetFile(source("compare")).iter_batches(batch_size=64)
    rows = (r for batch in batches for r in batch.to_pylist() if r["type"] == "comparison")
    for row in take(rows, limit):
        context = row["context"]
        passages = "\n\n".join(title + "\n" + "".join(sentences)
                                for title, sentences in zip(context["title"], context["sentences"]))
        prompt = f"Compare the passages and answer the question. Return only the short answer.\n\n{passages}\n\nQuestion: {row['question']}"
        answer, removed, sent = answer_fit(client, prompt, 48)
        predicted, gold = words(answer), words(row["answer"])
        categorical = (["yes"], ["no"], ["noanswer"])
        score = 0 if predicted != gold and (predicted in categorical or gold in categorical) else f1(answer, row["answer"])
        yield dict(id=row["id"], score=score, reference=row["answer"], response=answer, removed=removed, prompt=sent)


def instructions(client, limit, folder):
    from lm_eval.tasks.ifeval.utils import InputExample, test_instruction_following_strict
    for row in take(jsonlines(source("ifeval")), limit):
        answer = client.answer(row["prompt"], 2048)
        result = test_instruction_following_strict(InputExample(**row), answer)
        checks = [dict(instruction=name, passed=ok) for name, ok in zip(row["instruction_id_list"], result.follow_instruction_list)]
        yield dict(id=str(row["key"]), score=int(result.follow_all_instructions), response=answer,
                   prompt=row["prompt"], checks=checks)


def knowledge(client, limit, folder):
    table = pq.ParquetFile(source("mmlu"))
    rows = (row for batch in table.iter_batches(batch_size=64) for row in batch.to_pylist())
    for row in take(rows, limit):
        options = "\n".join(f"{chr(65+i)}. {opt}" for i, opt in enumerate(row["options"]))
        prompt = f"{row['question']}\n{options}\nRespond with the letter of the correct option only."
        answer = client.answer(prompt, 16)
        label = answer.strip().rstrip(".!)").upper()
        yield dict(id=str(row["question_id"]), score=int(label == row["answer"]),
                   reference=row["answer"], response=answer, prompt=prompt)


def ndcg(order, relevance):
    def dcg(scores):
        return sum((2 ** score - 1) / math.log2(rank + 2) for rank, score in enumerate(scores[:10]))
    return dcg([relevance.get(key, 0) for key in order]) / dcg(sorted(relevance.values(), reverse=True))


def retrieval(client, limit, folder):
    from sklearn.feature_extraction.text import TfidfVectorizer
    corpus = list(jsonlines(source("search", "corpus.jsonl")))
    queries = jsonlines(source("search", "queries.jsonl"))
    labels = defaultdict(dict)
    for r in jsonlines(source("search", "qrels/test.jsonl")):
        labels[r["query-id"]][r["corpus-id"]] = r["score"]
    vectorizer = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)
    docs = [r["title"] + " " + r["text"] for r in corpus]
    matrix = vectorizer.fit_transform(docs)
    for query in take(queries, limit):
        sims = (matrix @ vectorizer.transform([query["text"]]).T).toarray().ravel()
        candidates = sims.argsort(kind="stable")[::-1][:10]
        excerpts = "\n\n".join(f"[{i+1}] {docs[n][:1000]}" for i, n in enumerate(candidates))
        prompt = (f"Frage: {query['text']}\n\n{excerpts}\n\nSortiere die zehn Dokumente nach Relevanz. "
                  "Antworte nur mit einer JSON-Liste der zehn Dokumentnummern, beste zuerst.")
        answer, removed, sent = answer_fit(client, prompt, 100)
        base = [corpus[i]["_id"] for i in candidates]
        try:
            ranks = json.loads(answer.strip())
            valid = isinstance(ranks, list) and all(type(i) is int for i in ranks) and sorted(ranks) == list(range(1,11))
        except (ValueError, TypeError):
            valid = False
        ordered = [base[i-1] for i in ranks] if valid else base
        gold = labels[query["_id"]]
        yield dict(id=query["_id"], score=ndcg(ordered, gold), baseline=ndcg(base, gold),
                   valid_ranking=valid, removed=removed, response=answer, prompt=sent,
                   candidates=base, ranking=ordered, reference=gold)

