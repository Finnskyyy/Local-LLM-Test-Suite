"""Use the end user's installed first-party CLIs and their existing login sessions."""
import json
import os
import shutil
import subprocess
import tempfile
import time
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

import requests

from inference import Client, EFFORTS, check_effort, local_efforts, weight_quantization

NAMES = {"local": "Lokaler Server", "codex": "OpenAI Codex", "claude": "Claude Code", "gemini": "Google Gemini"}
BIN = {"codex": "codex", "claude": "claude", "gemini": "agy"}
KEYS = ("OPENAI_API_KEY", "CODEX_API_KEY", "CODEX_ACCESS_TOKEN", "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK",
        "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY", "GOOGLE_API_KEY", "GEMINI_API_KEY",
        "ANTHROPIC_BASE_URL", "OPENAI_BASE_URL", "CLAUDE_CODE_EFFORT_LEVEL")


def local_url(value):
    url = urlsplit(value.strip())
    if (url.scheme not in ("http", "https") or url.hostname not in ("localhost", "127.0.0.1", "::1")
            or url.username or url.password or url.query or url.fragment or url.path.rstrip("/") not in ("", "/v1")):
        raise ValueError("Lokale Serveradresse mit localhost, 127.0.0.1 oder [::1] angeben.")
    return f"{url.scheme}://{url.netloc}"


def model_catalog(base):
    base = local_url(base)
    with requests.Session() as session:
        session.trust_env = False
        reply = session.get(base + "/v1/models", timeout=10)
        reply.raise_for_status()
        rows = reply.json()["data"]
        props = {}
        try:
            metadata = session.get(base + "/props", timeout=5)
            if metadata.ok and isinstance(parsed := metadata.json(), dict):
                props = parsed
        except (requests.RequestException, ValueError):
            pass
        return dict(models=[r["id"] for r in rows], efforts={r["id"]:local_efforts(r) for r in rows}, quantizations={
            r["id"]: weight_quantization(r, props, len(rows)) for r in rows})


def list_models(base):
    return model_catalog(base)["models"]


@lru_cache(maxsize=3)
def cli(provider):
    name = BIN[provider]
    native = shutil.which(name + ".exe") if os.name == "nt" else shutil.which(name)
    if native:
        return [native]
    if os.name == "nt" and shutil.which("wsl"):
        result = subprocess.run(["wsl", "-e", "bash", "-lc", "command -v " + name], capture_output=True,
                                text=True, encoding="utf-8", errors="replace", timeout=15)
        path = result.stdout.strip()
        if result.returncode == 0 and path.startswith("/") and "\n" not in path:
            return ["wsl", "-e", path]
    raise ValueError(f"{name} fehlt. Bitte die offizielle CLI unter Windows oder im Standard-WSL installieren.")


def environment():
    return {k: v for k, v in os.environ.items() if k not in KEYS}


def command(provider, args):
    prefix = cli(provider)
    if prefix[0] == "wsl":
        return prefix[:2] + ["env"] + [flag for key in KEYS for flag in ("-u", key)] + prefix[2:] + args
    return prefix + args


def run(provider, args, *, prompt="", directory=None, timeout=1800):
    return subprocess.run(command(provider, args), input=prompt, cwd=directory, env=environment(),
                          capture_output=True, encoding="utf-8", errors="replace", timeout=timeout)


def cloud_catalog(provider):
    names, efforts = {}, {}
    if provider == "codex":
        result = run(provider, ["debug", "models"], timeout=20)
        if not result.returncode:
            for row in json.loads(result.stdout)["models"]:
                if row.get("slug") and row.get("visibility") == "list":
                    key = row["slug"]
                    names[key] = row.get("display_name") or key
                    efforts[key] = [r["effort"] for r in row.get("supported_reasoning_levels", [])]
    elif provider == "claude":
        # A control message initializes the CLI's picker without sending a user turn.
        msg = {"type":"control_request","request_id":"catalog","request":{"subtype":"initialize"}}
        directory = Path(tempfile.gettempdir()) / "lllm-provider-login"
        directory.mkdir(exist_ok=True)
        result = run(provider, ["-p","--input-format","stream-json","--output-format","stream-json",
                     "--verbose","--tools","","--strict-mcp-config","--no-session-persistence",
                     "--settings",'{"disableAllHooks":true}'], prompt=json.dumps(msg)+"\n", directory=directory, timeout=30)
        if not result.returncode:
            for line in result.stdout.splitlines():
                event = json.loads(line)
                if event.get("type") == "control_response":
                    for row in event["response"].get("response", {}).get("models", []):
                        key = row["value"]
                        names[key] = row.get("displayName") or row.get("label") or key
                        efforts[key] = row.get("supportedEffortLevels", []) if row.get("supportsEffort", True) else []
    elif provider == "gemini":
        result = run(provider, ["models"], timeout=30)
        if not result.returncode:
            for line in result.stdout.splitlines():
                key, tab, label = line.partition("\t")
                if tab and key.startswith("gemini-"):
                    names[key] = label
                    suffix = key.rsplit("-", 1)[-1]
                    efforts[key] = [suffix] if suffix in EFFORTS else None
    if not names:
        raise ValueError(f"{NAMES[provider]} konnte den Modellkatalog nicht laden. Eine bekannte ID mit Standard-Effort kannst du direkt eingeben.")
    return dict(models=list(names), display_names=names, efforts=efforts)


def status(provider):
    cli(provider)
    if provider == "gemini":
        return dict(ready=None, detail="Antigravity CLI installiert. Konto und Tarif im Google-Anmeldefenster prüfen.")
    if provider == "codex":
        res = run(provider, ["login", "status"], timeout=20)
        ok = res.returncode == 0 and "chatgpt" in (res.stdout + res.stderr).lower()
    else:
        res = run(provider, ["auth", "status", "--json"], timeout=20)
        data = json.loads(res.stdout or "{}")
        ok = bool(data.get("loggedIn") and data.get("apiProvider", "firstParty") == "firstParty"
                  and (data.get("authMethod") == "claude.ai" or
                       (data.get("authMethod") in ("oauth", "oauth_token") and data.get("subscriptionType"))))
    return dict(ready=ok, detail="Mit Abo-Konto angemeldet" if ok else "Abo-Anmeldung erforderlich")


def login(provider):
    args = {"codex": ["login"], "claude": ["auth", "login", "--claudeai"], "gemini": []}[provider]
    directory = Path(tempfile.gettempdir()) / "lllm-provider-login"
    directory.mkdir(exist_ok=True)
    subprocess.Popen(command(provider, args), env=environment(), cwd=directory,
                     creationflags=subprocess.CREATE_NEW_CONSOLE)


class Subscription:
    native_tokens = False
    limit = None

    def __init__(self, provider, model, effort=None):
        check = status(provider)
        if check["ready"] is False:
            raise ValueError(check["detail"] + " · " + NAMES[provider])
        self.provider = provider
        self.effort = effort or "default"
        self.timing = {}
        # A canonical CLI ID can be used even if catalog discovery is unavailable.
        display_name = provider == "codex" and model and (model != model.casefold() or " " in model)
        if self.effort != "default" or display_name:
            if not model:
                raise ValueError("Für einen festen Effort bitte ein konkretes Modell aus dem Katalog auswählen.")
            catalog = cloud_catalog(provider)
            typed = model.casefold()
            model = next((slug for slug, label in catalog["display_names"].items()
                          if typed in (slug.casefold(), label.casefold())), model)
            check_effort(self.effort, catalog["efforts"].get(model), model)
        self.model = model or "CLI-Standard"
        self.model_args = ["--model", model] if model else []
        if self.effort != "default":
            self.model_args += (["-c", f'model_reasoning_effort="{effort}"'] if provider == "codex" else ["--effort", effort])

    def answer(self, prompt, budget):
        # The subscription CLIs manage their own generation limits.
        self.timing = {}
        with tempfile.TemporaryDirectory(prefix="lllm-task-") as directory:
            if self.provider == "codex":
                output = Path(directory) / "reply.txt"
                args = ["exec", "--json", "--ignore-user-config", "--ephemeral", "--skip-git-repo-check",
                        "--sandbox", "read-only", "--disable", "shell_tool", "--disable", "apps",
                        "--disable", "plugins", "-c", 'web_search="disabled"',
                        "-o", "reply.txt"] + self.model_args + ["-"]
            elif self.provider == "claude":
                args = ["-p", "--tools", "", "--strict-mcp-config", "--no-session-persistence",
                        "--settings", '{"disableAllHooks":true}', "--output-format", "json"] + self.model_args
            else:
                deny = ["command(*)", "write_file(*)", "read_file(*)", "read_url(*)", "execute_url(*)", "mcp(*)"]
                args = ["--input-format", "stream-json", "--output-format", "stream-json",
                        "--disable-slash-commands", "--sandbox", "--settings",
                        json.dumps({"permissions": {"deny": deny}})] + self.model_args
                prompt = json.dumps({"event": "user", "message": {"content": prompt}}) + "\n"
            start = time.perf_counter()
            res = run(self.provider, args, prompt=prompt, directory=directory)
            elapsed = time.perf_counter() - start
            if res.returncode:
                error = (res.stderr or res.stdout).strip().splitlines()
                last = error[-1][:400] if error else "Keine Diagnose"
                raise RuntimeError(f"{NAMES[self.provider]} · Exit {res.returncode} · {last}")
            if self.provider == "codex":
                totals = []
                for line in res.stdout.splitlines():
                    event = json.loads(line)
                    if event.get("type") == "turn.completed":
                        totals.append((event.get("usage") or {}).get("output_tokens"))
                if totals and all(type(n) is int and n >= 0 for n in totals):
                    self.record_usage(sum(totals), elapsed)
                return output.read_text(encoding="utf-8").strip()
            if self.provider == "claude":
                reply = json.loads(res.stdout)
                if reply.get("is_error"):
                    raise RuntimeError(str(reply.get("result"))[:400])
                self.record_usage(reply.get("usage", {}).get("output_tokens"), elapsed)
                return reply["result"]
            for line in res.stdout.splitlines():
                event = json.loads(line)
                if event.get("event") == "result":
                    reply = event["result"]
                    if reply.get("status") != "SUCCESS":
                        raise RuntimeError(str(reply.get("error", reply.get("status")))[:400])
                    self.record_usage(reply.get("usage", {}).get("output_tokens"), elapsed)
                    return reply["response"]
            raise RuntimeError("Antigravity CLI lieferte keine abgeschlossene Antwort.")

    def record_usage(self, tokens, elapsed):
        if type(tokens) is int and tokens >= 0 and elapsed > 0:
            self.timing = dict(output_tokens=tokens, cli_seconds=elapsed, output_tokens_per_second=tokens/elapsed)


def connect(config):
    if config["provider"] == "local":
        return Client(config["base"], config["model"], config.get("effort"))
    return Subscription(config["provider"], config["model"], config.get("effort"))

