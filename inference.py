"""Measurements on the same streaming chat API used for quality evaluations."""
import json
import math
import os
import random
import re
import subprocess
import time
import uuid
from pathlib import Path

import requests

DEPTHS = (16384, 102400, 204800)
TAIL = "\nWrite the integers from one to one hundred as English words, in order."
EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")


class UnsupportedEffort(ValueError):
    pass


def local_efforts(info):
    reasoning = info.get("reasoning")
    if isinstance(reasoning, dict) and isinstance(reasoning.get("supported_efforts"), list):
        return [v for v in EFFORTS if v in reasoning["supported_efforts"]]
    return [] if reasoning is False else None


def check_effort(effort, supported, model):
    if effort != "default" and (supported is None or effort not in supported):
        choices = ", ".join(supported or []) or "nur Standard bestätigt"
        raise UnsupportedEffort(f"Effort {effort} für {model} nicht bestätigt. Verfügbar: {choices}.")


def weight_quantization(info, props, model_count):
    """Only use server-wide file metadata when it identifies this model."""
    for fields in (info, info.get("details"), info.get("meta")):
        if isinstance(fields, dict):
            for key in ("quantization_level", "quantization"):
                value = fields.get(key)
                if isinstance(value, dict):
                    value = value.get("name")
                if isinstance(value, str) and value.strip():
                    return value.strip()
    alias = props.get("model_alias")
    matches = alias == info["id"] or (not alias and model_count == 1)
    for name in (info.get("model_path"), props.get("model_path") if matches else None, info["id"]):
        if not isinstance(name, str):
            continue
        filename = re.split(r"[/\\]", name)[-1]
        for pattern in (r"(?:UD-)?(?:IQ|TQ|Q)[1-8](?:_[A-Z0-9]+)*", r"BF16|FP(?:4|8|16|32)|F(?:16|32)|INT[48]"):
            found = re.search(r"(?<![A-Z0-9])(?:" + pattern + r")(?![A-Z0-9])", filename, re.I)
            if found:
                return found.group().upper()
    return ""


class Client:
    def __init__(self, base, wanted=None, effort=None):
        self.base = base.rstrip("/")
        self.http = requests.Session()
        self.http.trust_env = False
        models = self.get("/v1/models")["data"]
        info = next((row for row in models if not wanted or row["id"] == wanted), None)
        if info is None:
            raise ValueError(f"Modell nicht gefunden: {wanted}")
        self.model = info["id"]
        self.limit = info.get("context_length") or (info.get("meta") or {}).get("n_ctx")
        props = {}
        try:
            props = self.get("/props")
            self.limit = self.limit or props.get("default_generation_settings", {}).get("n_ctx")
            self.native_tokens = bool(self.limit and "default_generation_settings" in props)
        except (requests.RequestException, ValueError):
            self.native_tokens = False
        self.quantization = weight_quantization(info, props, len(models))
        supported = local_efforts(info)
        self.effort = effort or ("none" if info.get("reasoning") else "default")
        self.needs_effort_ack = bool(effort and effort != "default" and supported is None)
        if effort and not self.needs_effort_ack:
            check_effort(effort, supported, self.model)
        self.thinking = {} if self.effort == "default" else {"reasoning_effort": self.effort}
        self.generation = {}

    def get(self, route):
        reply = self.http.get(self.base + route, timeout=15)
        reply.raise_for_status()
        return reply.json()

    def post(self, route, payload, stream=False):
        reply = self.http.post(self.base + route, json=payload, stream=stream, timeout=(15, 7200))
        if not reply.ok:
            if self.thinking and reply.status_code in (400,422) and "reasoning_effort" in reply.text.lower():
                raise UnsupportedEffort(f"Der Server lehnt Effort {self.effort} ab: {reply.text[:500]}")
            raise RuntimeError(f"{route} HTTP {reply.status_code}: {reply.text[:500]}")
        return reply if stream else reply.json()

    def tokens(self, text):
        return self.post("/tokenize", {"model": self.model, "content": text, "add_special": False, "parse_special": True})["tokens"]

    def decode(self, tokens):
        return self.post("/detokenize", {"model": self.model, "tokens": tokens})["content"]

    def payload(self, prompt):
        return dict(model=self.model, messages=[dict(role="user", content=prompt)],
                    temperature=0, **self.thinking)

    def count(self, prompt):
        rendered = self.post("/apply-template", self.payload(prompt))["prompt"]
        return len(self.tokens(rendered))

    def answer(self, prompt, budget):
        reply = self.post("/v1/chat/completions", dict(self.payload(prompt), max_tokens=budget))
        if self.needs_effort_ack:
            self.check_reported_effort(reply.get("reasoning_effort") or (reply.get("generation_settings") or {}).get("reasoning_effort"))
        self.generation = dict(max_tokens=budget, finish_reason=reply["choices"][0].get("finish_reason"))
        return reply["choices"][0]["message"]["content"] or ""

    def check_reported_effort(self, reported):
        if reported != self.effort:
            raise UnsupportedEffort(f"Der Server bestätigt die angeforderte Thinking-Stufe {self.effort} nicht (Rückmeldung: {reported or 'keine'}).")

    def stream(self, prompt, budget):
        start = time.perf_counter()
        first = None
        first_generated = None
        usage, timings = {}, {}
        reported_effort = None
        finished = False
        payload = dict(self.payload(prompt), max_tokens=budget, stream=True,
                       stream_options={"include_usage": True})
        with self.post("/v1/chat/completions", payload, stream=True) as response:
            for raw in response.iter_lines(chunk_size=1):
                if not raw.startswith(b"data:"):
                    continue
                data = raw[5:].strip()
                if data == b"[DONE]":
                    finished = True
                    break
                event = json.loads(data)
                if self.needs_effort_ack:
                    reported_effort = event.get("reasoning_effort") or (event.get("generation_settings") or {}).get("reasoning_effort") or reported_effort
                if event.get("error"):
                    raise RuntimeError(str(event["error"]))
                choices = event.get("choices") or []
                if choices:
                    delta = choices[0].get("delta", {})
                    if first_generated is None and any(delta.get(k) for k in ("content", "reasoning_content", "reasoning")):
                        first_generated = time.perf_counter() - start
                    if first is None and delta.get("content"):
                        first = time.perf_counter() - start
                usage = event.get("usage") or usage
                timings = event.get("timings") or timings
        if self.needs_effort_ack:
            self.check_reported_effort(reported_effort)
        if not finished or first_generated is None or not usage or not timings:
            raise RuntimeError("Unvollständiger Stream oder fehlende Server-Timings.")
        result = dict(input_tokens=usage["prompt_tokens"], output_tokens=usage["completion_tokens"],
                      cached=timings.get("cache_n", usage.get("prompt_tokens_details", {}).get("cached_tokens")), prefill=timings["prompt_per_second"],
                      decode=timings["predicted_per_second"], ttft=round(first, 4) if first is not None else None,
                      ttft_generated=round(first_generated, 4))
        if min(result["prefill"] or 0, result["decode"] or 0) <= 0 or result["output_tokens"] < 2:
            raise RuntimeError("Kein auswertbares Prefill- oder Decode-Intervall.")
        return result


def sized_prompt(client, depth, nonce):
    # Vary numbers throughout the synthetic document. A new prefix avoids cross-run cache hits.
    rng = random.Random(42)
    text = "\n".join(f"Record {i}: revenue {rng.randrange(10000000)}, term {rng.randrange(365)} days."
                     for i in range(depth // 8 + 100))
    ids = client.tokens(text)
    count = depth - client.count(nonce + TAIL)
    tried = set()
    short_body = None
    for _ in range(6):
        if count in tried:
            break
        tried.add(count)
        body = client.decode(ids[:count])
        prompt = nonce + body + TAIL
        delta = depth - client.count(prompt)
        if delta == 0:
            return prompt
        if 0 < delta <= 32:
            short_body = (body, delta)
        count += delta
    # Cutting between tokens can skip a length when the final newline merges.
    # Keep the near-fit document and adjust at its other boundary, then recount.
    if short_body:
        body, missing = short_body
        for pad in (" x", "0", "\n"):
            prompt = nonce + pad * missing + body + TAIL
            if client.count(prompt) == depth:
                return prompt
    raise RuntimeError("Die angeforderte Promptlänge ließ sich nicht exakt tokenisieren.")


def speed(client, repetitions, depths=DEPTHS):
    for depth in depths:
        if depth + 128 > client.limit:
            yield dict(depth=depth, status="unsupported", message=f"Serverlimit {client.limit:,} Tokens")
            continue
        for rep in range(1, repetitions + 1):
            try:
                prompt = sized_prompt(client, depth, uuid.uuid4().hex + "\n")
                row = client.stream(prompt, 128)
                if row["input_tokens"] != depth:
                    raise RuntimeError(f"Server verarbeitete {row['input_tokens']} statt {depth} Tokens.")
                yield dict(depth=depth, repetition=rep, status="ok", **row)
            except UnsupportedEffort:
                raise
            except Exception as exc:
                yield dict(depth=depth, repetition=rep, status="error", message=str(exc))
                break


def benchy(client, repetitions, tokenizer, folder, depths=DEPTHS):
    if getattr(client, "needs_effort_ack", False):
        raise ValueError("Für einen festen Effort mit llama-benchy muss der Server die Stufe im Modellkatalog bestätigen.")
    executable = Path(__file__).resolve().parent / ".cache/benchy-env/Scripts/llama-benchy.exe"
    for depth in depths:
        if client.limit and depth + 128 > client.limit:
            yield dict(depth=depth, status="unsupported", message=f"Serverlimit {client.limit:,} Tokens")
            continue
        report = folder / f"llama-benchy-{depth}.json"
        args = [str(executable), "--base-url", client.base + "/v1", "--model", client.model,
                "--served-model-name", client.model, "--tokenizer", tokenizer or client.model,
                "--pp", str(depth), "--tg", "128", "--runs", str(repetitions), "--latency-mode", "generation",
                "--no-cache", "--skip-coherence", "--no-results-on-fail", "--format", "json", "--save-result", str(report)]
        if getattr(client, "thinking", {}):
            args.extend(["--extra-body", "reasoning_effort=" + client.effort])
        try:
            with (folder / f"llama-benchy-{depth}.log").open("w", encoding="utf-8") as log:
                subprocess.run(args, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=21600,
                               env={**os.environ, "PYTHONUTF8": "1"})
            batch, = json.loads(report.read_text(encoding="utf-8"))["benchmarks"]
            values = [batch[k]["values"] for k in ("pp_throughput", "tg_throughput", "e2e_ttft")]
            if any(len(v) != repetitions for v in values):
                raise ValueError("Unvollständige Messreihe.")
            for rep, (pp, tg, ms) in enumerate(zip(*values), 1):
                if not all(math.isfinite(x) and x > 0 for x in (pp, tg, ms)):
                    raise ValueError("Ungültiges Zeitintervall.")
                yield dict(depth=depth, repetition=rep, status="ok", prefill=pp, decode=tg, ttft=ms / 1000)
        except Exception as exc:
            yield dict(depth=depth, status="error", message=f"llama-benchy: {type(exc).__name__}. Tokenizer, Server und Protokoll prüfen: {report.with_suffix('.log')}")

