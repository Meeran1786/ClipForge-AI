"""Concrete AI providers.

`AgyReasoner`   - the Antigravity command-line tool, signed in with the owner's
                  subscription. Tested on this machine.
`GeminiReasoner` - a Gemini API key (Google AI Studio). First run on this machine
                  2026-12-09.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

from ..config import Settings
from .base import AIError, AIUnavailable, Reasoner, extract_json

log = logging.getLogger("clipforge.ai")

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

_AGY_PROMPT = (
    "Read the file task.md in the current folder and do exactly what it says. "
    "Do not run commands, browse, or change any files. Reply with the JSON only."
)


def run_cli(cmd: list[str], cwd: Path, timeout: float, check: Callable[[], None] | None,
            env: dict[str, str] | None = None) -> tuple[int, str]:
    """Run a command, polling `check` so a cancelled job stops the wait."""
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(cmd, cwd=str(cwd), stdout=out, stderr=err, creationflags=_NO_WINDOW, env=env)
        deadline = time.monotonic() + timeout
        try:
            while proc.poll() is None:
                if check:
                    check()
                if time.monotonic() > deadline:
                    raise AIError(f"The AI tool did not answer within {timeout:.0f} seconds")
                time.sleep(0.25)
        except BaseException:
            proc.kill()
            proc.wait()
            raise
        out.seek(0)
        return proc.returncode, out.read().decode("utf-8", "replace")


class AgyReasoner:
    """Each request runs in its own empty folder holding only the task and its images,
    in the tool's read-only planning mode, so the model has nothing else to act on."""

    def __init__(self, settings: Settings) -> None:
        exe = settings.agy_path if Path(settings.agy_path).is_file() else shutil.which("agy")
        if not exe:
            raise AIUnavailable(
                "The Antigravity command-line tool was not found. Sign in with it, or set a Gemini API key "
                "(GEMINI_API_KEY and CLIPFORGE_GEMINI_ROUTE=api in .env)."
            )
        self._exe = exe
        self._models = [m.strip() for m in settings.agy_models.split(",") if m.strip()]
        if not self._models:
            raise AIUnavailable("CLIPFORGE_AGY_MODELS is empty: name at least one model.")
        self._timeout = settings.ai_timeout_seconds
        self._tmp = settings.tmp_dir
        self._working: str | None = None  # the model that answered last time
        self._offered_cache: list[str] | None = None
        # ClipForge's own sign-in, when set (see agy_env); otherwise the PC's shared one.
        self._run_kw: dict = {}
        if settings.agy_home:
            Path(settings.agy_home).mkdir(parents=True, exist_ok=True)
            self._run_kw = {"env": agy_env(Path(settings.agy_home))}
        self.name = f"agy:{self._models[0]}"
        self.last_usage: dict[str, Any] | None = None  # what the last answered ask_json took

    def ask_json(
        self,
        task: str,
        schema: dict[str, Any],
        images: list[Path] | None = None,
        check: Callable[[], None] | None = None,
    ) -> dict[str, Any]:
        self._tmp.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="ai_", dir=self._tmp))
        try:
            (work / "task.md").write_text(task, encoding="utf-8")
            (work / "schema.json").write_text(json.dumps(schema), encoding="utf-8")
            for image in images or []:
                shutil.copyfile(image, work / image.name)

            order = ([self._working] if self._working else []) + [m for m in self._models if m != self._working]
            problems: list[str] = []
            unknown = 0  # models the tool says it does not offer
            tried: set[str] = set()
            while order:
                model = order.pop(0)
                tried.add(model)
                try:
                    result = self._ask(model, work, check)
                except AIError as exc:
                    problems.append(f"{model}: {exc}")
                    log.warning("AI model %s failed: %s", model, exc)
                    if UNKNOWN_MODEL in str(exc):
                        unknown += 1
                    if not order and unknown:
                        # The tool's model list changed (it has before): use what it offers now.
                        order = [m for m in self._offered(check) if m not in tried]
                        if order:
                            log.warning("AI models %s are not offered; trying %s", ", ".join(sorted(tried)),
                                        ", ".join(order))
                        unknown = 0
                    continue
                self._working = model
                self.name = f"agy:{model}"
                self.last_usage = {**(self.last_usage or {}), "requests": len(tried)}
                return result
            if self._run_kw and any(NOT_SIGNED_IN in p for p in problems):
                problems.append("ClipForge's own AGY sign-in is missing: run clipforge-agy.cmd and sign in")
            raise AIError("No AI model answered. " + " | ".join(problems))
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def _offered(self, check: Callable[[], None] | None) -> list[str]:
        """The models the tool offers now (`agy models`), steadiest first."""
        if self._offered_cache is None:
            try:
                code, stdout = run_cli([self._exe, "models"], self._tmp, 60, check, **self._run_kw)
            except AIError as exc:
                log.warning("Could not list the AI tool's models: %s", exc)
                return []
            self._offered_cache = offered_models(stdout) if code == 0 else []
        return list(self._offered_cache)

    def _ask(self, model: str, work: Path, check: Callable[[], None] | None) -> dict[str, Any]:
        cmd = [
            self._exe, "-p", _AGY_PROMPT, "--mode", "plan", "--model", model,
            "--output-format", "json", "--json-schema", str(work / "schema.json"),
            "--print-timeout", f"{self._timeout}s",
        ]
        started = time.monotonic()
        code, stdout = run_cli(cmd, work, self._timeout + 30, check, **self._run_kw)
        seconds = time.monotonic() - started
        answer = parse_agy_output(stdout, code, model, seconds)
        usage = (extract_json(stdout) or {}).get("usage") or {}
        self.last_usage = {"model": model, "seconds": round(seconds, 1), "input_tokens": usage.get("input_tokens"),
                           "output_tokens": usage.get("output_tokens")}
        return answer


UNKNOWN_MODEL = "is not recognized as a known model"
NOT_SIGNED_IN = "not logged into Antigravity"


def agy_env(home: Path) -> dict[str, str]:
    """Environment for running AGY with its own sign-in kept in `home`.

    AGY normally keeps one sign-in per Windows user in Credential Manager. In an SSH
    session it skips Credential Manager and keeps the sign-in in a private file under
    its home folder instead, so marking the run as SSH and pointing its home at
    `home` gives ClipForge a separate account. clipforge-agy.cmd sets the same values
    for signing in; keep the two in step."""
    import os

    env = dict(os.environ)
    env.update({"USERPROFILE": str(home), "HOME": str(home),
                "SSH_CONNECTION": "127.0.0.1 50000 127.0.0.1 22", "SSH_CLIENT": "127.0.0.1 50000 22",
                "SSH_TTY": "/dev/pts/0"})
    return env


def offered_models(listing: str) -> list[str]:
    """Model ids from `agy models` output (one "id<TAB>name" per line).

    The top and bottom tiers ("xhigh", "low") go last: the first is slow, the
    second weaker at picking moments."""
    ids = [line.split("\t", 1)[0].strip() for line in listing.splitlines() if "\t" in line]
    ids = [i for i in ids if i and " " not in i]
    return sorted(ids, key=lambda i: i.endswith(("-xhigh", "-low")))


def parse_agy_output(stdout: str, code: int, model: str = "", seconds: float = 0.0) -> dict[str, Any]:
    """Pull the answer out of the tool's JSON envelope, or explain why there is none."""
    try:
        envelope = json.loads(stdout)
    except json.JSONDecodeError:
        envelope = extract_json(stdout)
    if not isinstance(envelope, dict):
        raise AIError(f"unreadable reply (exit code {code})")
    usage = envelope.get("usage") or {}
    log.info("AI call %s: %s in %.0fs, %s tokens in, %s out", model, envelope.get("status"), seconds,
             usage.get("input_tokens"), usage.get("output_tokens"))
    if envelope.get("status") != "SUCCESS":
        raise AIError(str(envelope.get("error") or envelope.get("status") or "failed")[:300])
    answer = envelope.get("structured_output")
    if not isinstance(answer, dict):
        answer = extract_json(str(envelope.get("response") or ""))
    if not isinstance(answer, dict):
        raise AIError("the model returned no answer")
    return answer


class GeminiReasoner:
    """Gemini through an API key (Google AI Studio). Models are tried in order, like the agy route: a model
    that fails (quota, overload, no JSON) hands over to the next. Each request has a time limit."""

    def __init__(self, settings: Settings, api_key: str) -> None:
        models = [m.strip() for m in (settings.gemini_model or "").split(",") if m.strip()]
        if not models:
            raise AIUnavailable("Set CLIPFORGE_GEMINI_MODEL in .env to the Gemini model to use.")
        from google import genai  # imported late: only needed on this route
        from google.genai import types

        self._client = genai.Client(api_key=api_key, http_options=types.HttpOptions(
            timeout=int(settings.ai_timeout_seconds * 1000)))  # milliseconds
        self._models = models
        self._model = models[0]
        self.name = f"gemini:{self._model}"
        self.last_usage: dict[str, Any] | None = None  # what the last answered ask_json took

    def ask_json(
        self,
        task: str,
        schema: dict[str, Any],
        images: list[Path] | None = None,
        check: Callable[[], None] | None = None,
    ) -> dict[str, Any]:
        from google.genai import types

        parts: list[Any] = [task]
        for image in images or []:
            parts.append(f"Image file name: {image.name}")
            parts.append(types.Part.from_bytes(data=image.read_bytes(), mime_type="image/jpeg"))
        problems = []
        self.last_usage = None
        for sent, model in enumerate(self._models, start=1):
            if check:
                check()
            started = time.monotonic()
            try:
                response = self._client.models.generate_content(
                    model=model,
                    contents=parts,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json", response_json_schema=schema
                    ),
                )
                answer = extract_json(response.text or "")
            except Exception as exc:  # the SDK raises many types; all mean "no answer"
                answer = None
                log.debug("Gemini %s: %s", model, exc)
                problem = gemini_problem(exc)
            else:
                problem = "returned no JSON"
            log.info("AI call gemini:%s: %s in %.0fs", model, "ok" if answer is not None else "ERROR",
                     time.monotonic() - started)
            if answer is not None:
                self.name = f"gemini:{model}"
                self.last_usage = gemini_usage(response, model, sent, time.monotonic() - started)
                return answer
            log.warning("AI model %s failed: %s", model, problem)
            problems.append(f"{model}: {problem}")
        raise AIError("No AI model answered. " + " | ".join(problems))


def gemini_problem(exc: Exception) -> str:
    """Why Google gave no answer, in words the owner can act on; anything unknown is passed on as it is."""
    text = str(exc)
    if text.startswith(("503", "504")) or "timed out" in text:
        return f"Google is too busy to answer ({text[:3] if text[:3].isdigit() else 'no reply in time'}). Try again in a few minutes"
    if text.startswith("429"):
        return "your Gemini key has reached its limit for now (429)"
    return text[:300]


def gemini_usage(response: Any, model: str, requests: int, seconds: float) -> dict[str, Any]:
    """Tokens as Google reports them (None when it does not); thinking is counted as output, as it is billed."""
    meta = getattr(response, "usage_metadata", None)
    out = [getattr(meta, k, None) for k in ("candidates_token_count", "thoughts_token_count")]
    return {"model": model, "requests": requests, "seconds": round(seconds, 1),
            "input_tokens": getattr(meta, "prompt_token_count", None),
            "output_tokens": sum(v or 0 for v in out) if any(v is not None for v in out) else None}


def _api_key(settings: Settings) -> str | None:
    """GEMINI_API_KEY from the environment or the project's .env (it has no CLIPFORGE_ prefix)."""
    import os

    key = os.environ.get("GEMINI_API_KEY")
    if key:
        return key.strip() or None
    env_file = settings.model_config.get("env_file")
    if env_file and Path(str(env_file)).is_file():
        for line in Path(str(env_file)).read_text(encoding="utf-8").splitlines():
            name, _, value = line.partition("=")
            if name.strip() == "GEMINI_API_KEY" and value.strip():
                return value.strip().strip('"').strip("'")
    return None


def make_reasoner(settings: Settings) -> Reasoner:
    if settings.gemini_route == "api":
        key = _api_key(settings)
        if not key:
            raise AIUnavailable("CLIPFORGE_GEMINI_ROUTE is 'api' but GEMINI_API_KEY is not set in .env.")
        return GeminiReasoner(settings, key)
    return AgyReasoner(settings)
