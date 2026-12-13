"""A local chat page over the evaluated systems (learner decisions 1a–4a, after M14).

- **1a** Python's built-in ``http.server``, no new dependencies. Two JSON endpoints and one page:
  ``GET /`` (the page), ``GET /api/info`` (systems, settings, example questions),
  ``POST /api/ask`` (one question → every chosen system's answer with evidence),
  ``POST /api/summarise`` (an LLM summary of one answer's evidence + a fabrication check).
- **2a** each question runs on the chosen systems one after another (Ollama serves one model
  call at a time), shown side by side.
- **3a** evidence with verification aids (``ui.evidence``).
- **4a** every question is independent: no chat history reaches the model, so the UI runs
  exactly the pipeline the evaluation measured (``rag.systems``).

Safety for a local tool (``docs/SECURITY_REVIEW.md``):
- binds to 127.0.0.1 only; the ``Host`` header must be local (blocks DNS-rebinding pages);
- ``POST`` must be ``application/json`` (a plain HTML form on another site cannot send it);
- questions are capped at ``MAX_QUESTION`` characters (T13);
- "Ask as" is **asserted**, like ``--as``: there is no login (T1);
- the page renders every model and database string as text, never as HTML.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.resources import files
from pathlib import Path
from typing import Any

from insuregraph.rag.access import Principal
from insuregraph.ui.evidence import describe, describe_error
from insuregraph.ui.summary import fact_check, summarise

logger = logging.getLogger(__name__)

HOST = "127.0.0.1"
LOCAL_HOSTS = {"127.0.0.1", "localhost"}
MAX_QUESTION = 1000
MAX_BODY = 16_384
KEPT_ANSWERS = 100  # evidence kept in memory for "Summarise", oldest dropped first


class App:
    """What the handler needs: the systems (built once, lexicon loaded once) and settings."""

    def __init__(self, systems: dict[str, Any], corpus: Path, info: dict[str, Any],
                 service_error: Any, chat: Any = None) -> None:  # fmt: skip
        self.systems, self.corpus, self.info = systems, corpus, info
        self.service_error = service_error  # cli.service_error: exception → message or None
        self.chat = chat  # for summaries
        self.answers: OrderedDict[str, tuple[str, list[tuple[str, str]]]] = OrderedDict()

    def _keep(self, question: str, contexts: list[tuple[str, str]]) -> str:
        answer_id = uuid.uuid4().hex[:12]
        self.answers[answer_id] = (question, list(contexts))
        while len(self.answers) > KEPT_ANSWERS:
            self.answers.popitem(last=False)
        return answer_id

    def summarise(self, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        kept = self.answers.get(str(payload.get("answer_id", "")))
        if kept is None:
            return 404, {"error": "That answer is no longer in memory; ask the question again."}
        if self.chat is None:
            return 503, {"error": "No model configured for summaries."}
        question, contexts = kept
        if not contexts:
            return 200, {"summary": None, "note": "The answer was given no evidence to summarise."}
        started = time.perf_counter()
        try:
            gen = summarise(self.chat, question, contexts)
        except Exception as exc:
            message = self.service_error(exc)
            if message is None:
                logger.exception("Summary failed")
                message = f"{type(exc).__name__} (details in the server log)"
            return 200, {"error": message}
        check = (None if gen.insufficient_evidence or not gen.answer.strip()
                 else fact_check(gen.answer, contexts))  # fmt: skip
        return 200, {"summary": gen.answer, "citations": gen.citations,
                     "insufficient_evidence": gen.insufficient_evidence, "check": check,
                     "seconds": round(time.perf_counter() - started, 1),
                     "prompt_tokens": gen.prompt_tokens}  # fmt: skip

    def ask(self, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        question = str(payload.get("question", "")).strip()
        if not question:
            return 400, {"error": "Type a question."}
        if len(question) > MAX_QUESTION:
            return 400, {"error": f"Questions are limited to {MAX_QUESTION} characters."}
        try:
            principal = Principal.parse(str(payload.get("principal", "staff")))
        except ValueError as exc:
            return 400, {"error": str(exc)}
        chosen = [s for s in payload.get("systems", []) if s in self.systems]
        if not chosen:
            return 400, {"error": f"Choose at least one of {sorted(self.systems)}."}

        from insuregraph.evaluation.goldset import EvalCase

        case = EvalCase(case_id="ui", question_id="ui", question=question, kind="ui",
                        expect_abstain=False, principal=str(principal))  # fmt: skip
        results = []
        for name in chosen:
            started = time.perf_counter()
            try:
                out = self.systems[name].answer(case)
            except Exception as exc:
                message = self.service_error(exc)
                if message is None:
                    logger.exception("System %s failed", name)
                    message = f"{type(exc).__name__} (details in the server log)"
                results.append(describe_error(name, message))
                continue
            result = describe(name, out, time.perf_counter() - started, self.corpus)
            result["answer_id"] = self._keep(question, out.rag.contexts)
            results.append(result)
        return 200, {"principal": str(principal), "results": results}


def make_handler(app: App) -> type[BaseHTTPRequestHandler]:
    page = files("insuregraph.ui").joinpath("static/index.html").read_bytes()

    class Handler(BaseHTTPRequestHandler):
        server_version = "InsureGraphUI"

        def log_message(self, fmt: str, *args: Any) -> None:  # route access logs to logging
            logger.debug("%s " + fmt, self.address_string(), *args)

        def _local(self) -> bool:
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
            if host in LOCAL_HOSTS:
                return True
            self._send(403, {"error": "This UI answers only on 127.0.0.1."})
            return False

        def _send(self, status: int, body: dict[str, Any] | bytes,
                  ctype: str = "application/json") -> None:  # fmt: skip
            data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", f"{ctype}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; style-src 'unsafe-inline'; "
                             "script-src 'unsafe-inline'")  # fmt: skip
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:  # noqa: N802 (http.server naming)
            if not self._local():
                return
            if self.path in ("/", "/index.html"):
                self._send(200, page, "text/html")
            elif self.path == "/api/info":
                self._send(200, app.info)
            else:
                self._send(404, {"error": "Not found"})

        def do_POST(self) -> None:  # noqa: N802
            if not self._local():
                return
            if self.path not in ("/api/ask", "/api/summarise"):
                self._send(404, {"error": "Not found"})
                return
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                self._send(415, {"error": "Send JSON."})
                return
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                self._send(413, {"error": "Request too large."})
                return
            try:
                payload = json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError:
                self._send(400, {"error": "Invalid JSON."})
                return
            payload = payload if isinstance(payload, dict) else {}
            route = app.ask if self.path == "/api/ask" else app.summarise
            status, body = route(payload)
            self._send(status, body)

    return Handler


def serve(app: App, port: int) -> None:
    httpd = HTTPServer((HOST, port), make_handler(app))  # one request at a time, like Ollama
    print(f"InsureGraph test UI on http://{HOST}:{port}  (Ctrl+C to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        httpd.server_close()
