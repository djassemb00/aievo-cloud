"""Tests for the brain adapter, including the real Ollama provider path."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from brain import BrainUnavailableError, SovereignBrain, get_brain


class _OllamaHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        data = json.loads(self.rfile.read(length) or b"{}")
        content = f"[mock-ollama] جواب لـ: {data['messages'][-1]['content'][:40]}"
        body = json.dumps({
            "model": data.get("model", "x"),
            "message": {"role": "assistant", "content": content},
            "eval_count": len(content),
        }).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture()
def ollama_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _OllamaHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{port}"
    server.shutdown()


def test_simulation_provider_works_offline():
    brain = SovereignBrain(provider="simulation")
    resp = brain.think("ما الحالة؟", context=["معلومة"])
    assert resp.provider == "simulation"
    assert "معلومة" in resp.text


def test_ollama_provider_makes_real_http_call(ollama_server, monkeypatch):
    monkeypatch.setenv("AIEVO_OLLAMA_URL", ollama_server)
    brain = SovereignBrain(provider="ollama", model="qwen3:1.7b")
    resp = brain.think("ما وضع العقدة؟", context=["العقدة 1 بوضع المحاكاة"])
    assert resp.provider == "ollama"
    assert resp.model == "qwen3:1.7b"
    assert "mock-ollama" in resp.text


def test_ollama_unavailable_raises(monkeypatch):
    monkeypatch.setenv("AIEVO_OLLAMA_URL", "http://127.0.0.1:1")  # nothing there
    brain = SovereignBrain(provider="ollama", model="qwen3:1.7b")
    with pytest.raises(BrainUnavailableError):
        brain.think("سؤال")


def test_get_brain_reads_env(monkeypatch):
    monkeypatch.setenv("AIEVO_AI_PROVIDER", "simulation")
    brain = get_brain()
    assert brain.provider == "simulation"


def test_openai_missing_key_raises(monkeypatch):
    monkeypatch.delenv("AIEVO_OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    brain = SovereignBrain(provider="openai")
    with pytest.raises(BrainUnavailableError):
        brain.think("سؤال")


# ---------------------------------------------------------------------------
# Llama.cpp real-model provider (skipped when the engine/model is absent)
# ---------------------------------------------------------------------------
MODEL_PATH = "/home/user/aievo-cloud/models/SmolLM2-135M-Instruct.Q4_0.gguf"


@pytest.mark.skipif(
    not __import__("os").path.exists(MODEL_PATH),
    reason="real GGUF model not present",
)
def test_llamacpp_real_model_inference():
    try:
        import llama_cpp  # noqa: F401
    except ImportError:
        pytest.skip("llama-cpp-python not installed")

    brain = SovereignBrain(provider="llamacpp", model=MODEL_PATH)
    resp = brain.think("Say hello in one short sentence.")
    assert resp.provider == "llamacpp"
    assert resp.text.strip(), "model should produce non-empty text"


def test_llamacpp_missing_model_raises(monkeypatch):
    monkeypatch.delenv("AIEVO_LLAMA_MODEL", raising=False)
    brain = SovereignBrain(provider="llamacpp", model="")
    with pytest.raises(BrainUnavailableError):
        brain.think("question")
