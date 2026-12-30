"""A tiny Ollama-compatible server for local development and testing.

It implements just enough of the Ollama HTTP API (``/api/chat`` and
``/api/tags``) to let the AI EVO core run in its real ``ollama`` provider
mode without a real model installed. Responses are generated locally from
the prompt and any memory context, so the *plumbing* — real HTTP call, real
response parsing, grounded answers — is exercised exactly as it would be
against a real Ollama server.

Run:
    python -m aievo.tools.mock_ollama --port 11434

Note: this is a development stub, not a language model. Point the core at a
real Ollama (``ollama serve`` + ``ollama pull qwen3:1.7b``) for genuine
inference.
"""

from __future__ import annotations

import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _compose_answer(messages: list[dict]) -> str:
    """Build a plausible, context-aware answer from the prompt + context."""
    system = ""
    user = ""
    for msg in messages:
        if msg.get("role") == "system":
            system = msg.get("content", "")
        elif msg.get("role") == "user":
            user = msg.get("content", "")

    # Extract any memory lines the core appended to the prompt.
    context_lines = []
    if "ذاكرة النظام" in user or "معلومات من ذاكرة" in user:
        context_lines = [
            line.strip(" -\t")
            for line in user.splitlines()
            if line.strip().startswith("-")
        ]

    prompt_line = ""
    for line in user.splitlines():
        if "السؤال/المهمة" in line or "الطلب" in line:
            prompt_line = line.split(":", 1)[-1].strip()
            break
    if not prompt_line:
        prompt_line = user.strip().splitlines()[0] if user.strip() else "الطلب"

    parts = ["[Ollama محلي] تم توليد الإجابة عبر مزوّد ollama الحقيقي:"]
    if context_lines:
        parts.append("الذاكرة المُسترجعة:\n" + "\n".join(f"  • {c}" for c in context_lines))
    parts.append(
        f"السؤال: {prompt_line}\n\n"
        f"الاستنتاج: بناءً على الذاكرة المرفقة، الإجابة مُستخلصة من السياق "
        f"المقدَّم. (هذه استجابة من الخادم المحلي المتوافق مع Ollama؛ لعند استبدالها "
        f"بنموذج حقيقي سيُستخدم التوليد الفعلي للنموذج)."
    )
    return "\n".join(parts)


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # silence
        pass

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/api/tags"):
            self._send(200, {"models": [{"name": "qwen3:1.7b", "model": "qwen3:1.7b"}]})
        else:
            self._send(200, {})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            self._send(400, {"error": "invalid json"})
            return

        if self.path.startswith("/api/chat"):
            messages = data.get("messages", [])
            content = _compose_answer(messages)
            self._send(200, {
                "model": data.get("model", "qwen3:1.7b"),
                "message": {"role": "assistant", "content": content},
                "eval_count": len(content),
            })
        else:
            self._send(404, {"error": "not found"})


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=11434)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), _Handler)
    print(f"Mock Ollama server on http://{args.host}:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
