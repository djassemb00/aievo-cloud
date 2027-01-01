"""Language-model adapter for the AI EVO core.

The core talks to a *small* bilingual (Arabic/English) language model. This
module provides one consistent interface across providers so the rest of the
code never cares where the model actually lives:

  - ``simulation`` : deterministic, offline, no API key. Used by default so
                     the core runs and is testable anywhere.
  - ``ollama``     : a local model on the phone (Termux) or a private server.
  - ``openai``     : OpenAI-compatible cloud endpoint (many small models).
  - ``gemini``     : Google Gemini cloud endpoint.

Switching providers is a single environment variable (``AIEVO_AI_PROVIDER``),
and the core falls back to ``simulation`` automatically when a provider is
configured but unreachable — it never crashes just because a model is off.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

# ---------------------------------------------------------------------------
# Environment configuration
# ---------------------------------------------------------------------------

PROVIDERS = ("simulation", "ollama", "openai", "gemini", "llamacpp")

DEFAULT_SYSTEM_PROMPT = (
    "أنت نواة ذكاء اصطناعي مستقلة من نوع AI EVO. تجيب بدقة وبشكل مفيد "
    "بالعربية والإنجليزية حسب لغة السؤال — إذا كان السؤال بالعربية تجب "
    "بالعربية، وإذا كان بالإنجليزية تجب بالإنجليزية. إذا كان السؤال "
    "مختوطاً بين اللغتين، أجب باللغة الغالبة في السؤال. تعتمد على الذاكرة "
    "المرفقة عند توفرها ولا تختلق حقائق غير موجودة فيها. اجعل الإجابة "
    "مباشرة وواضحة دون مقدمات طويلة."
)


class BrainUnavailableError(RuntimeError):
    """Raised when a live provider is requested but cannot be reached."""


@dataclass
class BrainResponse:
    """A normalised result from any provider."""

    text: str
    provider: str
    model: str
    meta: dict[str, Any] = field(default_factory=dict)


class SovereignBrain:
    """A provider-agnostic wrapper around a small bilingual LLM."""

    def __init__(
        self,
        provider: str | None = None,
        model: str | None = None,
        system_prompt: str = DEFAULT_SYSTEM_PROMPT,
    ) -> None:
        self.provider = (provider or os.getenv("AIEVO_AI_PROVIDER", "simulation")).lower()
        if self.provider not in PROVIDERS:
            self.provider = "simulation"

        self.model = model or self._default_model(self.provider)
        self.system_prompt = system_prompt
        self._last_meta: dict[str, Any] = {}
        self._llm = None          # cached llama-cpp Llama instance
        self._llm_path: str | None = None

    # ------------------------------------------------------------------ #
    # Provider defaults
    # ------------------------------------------------------------------ #
    @staticmethod
    def _default_model(provider: str) -> str:
        """Default small bilingual model per provider.

        Ollama defaults to a compact Qwen3 model (strong Arabic+English, small
        size) so it runs on a phone. Cloud providers can be pointed at any
        small model via env vars.
        """
        return {
            "simulation": "evo-sim-1",
            "ollama": os.getenv("AIEVO_OLLAMA_MODEL", "qwen3:4b"),
            "openai": os.getenv("AIEVO_OPENAI_MODEL", "gpt-4o-mini"),
            "gemini": os.getenv("AIEVO_GEMINI_MODEL", "gemini-2.0-flash-lite"),
            "llamacpp": os.getenv("AIEVO_LLAMA_MODEL", ""),
        }.get(provider, "evo-sim-1")

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def think(self, prompt: str, context: list[str] | None = None) -> BrainResponse:
        """Produce a grounded answer, optionally conditioned on memory.

        When a live provider is configured but unreachable, falls back to
        simulation so the core never breaks — the response still mentions
        which provider failed, making the fallback visible.
        """
        user_content = self._build_prompt(prompt, context or [])
        if self.provider == "simulation":
            return self._simulate(prompt, context or [])
        if self.provider == "ollama":
            try:
                return self._ollama(user_content)
            except BrainUnavailableError as exc:
                return self._fallback(exc, prompt, context or [])
        if self.provider == "openai":
            try:
                return self._openai(user_content)
            except BrainUnavailableError as exc:
                return self._fallback(exc, prompt, context or [])
        if self.provider == "gemini":
            try:
                return self._gemini(user_content)
            except BrainUnavailableError as exc:
                return self._fallback(exc, prompt, context or [])
        if self.provider == "llamacpp":
            try:
                return self._llamacpp(prompt, context or [])
            except BrainUnavailableError as exc:
                return self._fallback(exc, prompt, context or [])
        return self._simulate(prompt, context or [])

    def _fallback(
        self, exc: BrainUnavailableError, prompt: str, context: list[str]
    ) -> BrainResponse:
        """Graceful degradation to simulation when a live model is down."""
        sim = self._simulate(prompt, context)
        sim.meta["fallback_reason"] = str(exc)
        sim.meta["requested_provider"] = self.provider
        sim.meta["requested_model"] = self.model
        return sim

    def generate_forecast(self, summary: str, horizon: int = 1) -> BrainResponse:
        """Produce a short forward-looking forecast from a current summary."""
        prompt = (
            f"بناءً على هذا الوصف للوضع الحالي، قدّم توقعاً موجزاً لما قد يحدث "
            f"خلال {horizon} دورة مستقبلية، مع ذكر سببين. الوصف: {summary}"
        )
        return self.think(prompt)

    def classify(self, text: str) -> BrainResponse:
        """Classify a piece of text into a short label (used by the learner)."""
        prompt = (
            "صنّف الجملة التالية إلى أحد الفئات: حقيقة، سؤال، تصحيح، "
            "إجراء، أو ملاحظة. أرجع التصنيف فقط مع مثال. النص: " + text
        )
        return self.think(prompt)

    # ------------------------------------------------------------------ #
    # Prompt construction
    # ------------------------------------------------------------------ #
    def _build_prompt(self, prompt: str, context: list[str]) -> str:
        if not context:
            return prompt
        memory_block = "\n".join(f"- {c}" for c in context)
        return (
            "هذه معلومات من ذاكرة النظام قد تكون ذات صلة:\n"
            f"{memory_block}\n\n"
            f"السؤال/المهمة الحالية: {prompt}"
        )

    # ------------------------------------------------------------------ #
    # Simulation provider
    # ------------------------------------------------------------------ #
    def _simulate(self, prompt: str, context: list[str]) -> BrainResponse:
        """Deterministic offline reasoning — no external calls.

        It produces a plausible, structured answer that *references* provided
        context, so grounded behaviour is testable without any model.
        """
        ctx_lines = "\n".join(f"  • {c}" for c in context) if context else "  (لا ذاكرة مرفقة)"
        answer = (
            f"[محاكاة] بناءً على المدخلات المقدمة، تم تحليل الطلب:\n\n"
            f"الطلب: {prompt}\n\n"
            f"الذاكرة المرجعية:\n{ctx_lines}\n\n"
            "الاستنتاج: تم تطبيق الاستدلال على النموذج المحلي بوضع المحاكاة. "
            "عند تشغيل نموذج حقيقي (ollama/سحابة) سيُستخدم الاستنتاج الفعلي."
        )
        return BrainResponse(
            text=answer,
            provider="simulation",
            model=self.model,
            meta={"grounded": bool(context), "context_count": len(context)},
        )

    # ------------------------------------------------------------------ #
    # Ollama (local)
    # ------------------------------------------------------------------ #
    def _ollama(self, user_content: str) -> BrainResponse:
        url = os.getenv("AIEVO_OLLAMA_URL", "http://127.0.0.1:11434")
        payload = json.dumps(
            {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": self.system_prompt},
                    {"role": "user", "content": user_content},
                ],
                "stream": False,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{url.rstrip('/')}/api/chat",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            raise BrainUnavailableError(
                f"Ollama غير متاح عند {url}: {exc}. "
                "شغّل `ollama serve` وتأكد من أن النموذج مُثبَّت."
            ) from exc
        return BrainResponse(
            text=data.get("message", {}).get("content", ""),
            provider="ollama",
            model=self.model,
            meta={"eval_count": data.get("eval_count"), "grounded": "ذاكرة" in user_content},
        )

    # ------------------------------------------------------------------ #
    # OpenAI-compatible (cloud)
    # ------------------------------------------------------------------ #
    def _openai(self, user_content: str) -> BrainResponse:
        api_key = os.getenv("AIEVO_OPENAI_API_KEY") or os.getenv("OPENAI_API_KEY")
        base = os.getenv("AIEVO_OPENAI_BASE_URL", "https://api.openai.com/v1")
        if not api_key:
            raise BrainUnavailableError(
                "مفتاح OpenAI غير مضبوط. عيّن AIEVO_OPENAI_API_KEY أو استخدم محاكاة/Ollama."
            )
        payload = json.dumps(
            {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": self.system_prompt},
                    {"role": "user", "content": user_content},
                ],
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{base.rstrip('/')}/chat/completions",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise BrainUnavailableError(f"OpenAI أعاد {exc.code}: {exc.reason}") from exc
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            raise BrainUnavailableError(f"تعذّر الوصول إلى OpenAI: {exc}") from exc
        return BrainResponse(
            text=data["choices"][0]["message"]["content"],
            provider="openai",
            model=self.model,
            meta={"grounded": "ذاكرة" in user_content},
        )

    # ------------------------------------------------------------------ #
    # Gemini (cloud)
    # ------------------------------------------------------------------ #
    def _gemini(self, user_content: str) -> BrainResponse:
        api_key = os.getenv("AIEVO_GEMINI_API_KEY")
        base = os.getenv(
            "AIEVO_GEMINI_BASE_URL",
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}",
        )
        if not api_key:
            raise BrainUnavailableError(
                "مفتاح Gemini غير مضبوط. عيّن AIEVO_GEMINI_API_KEY أو استخدم محاكاة/Ollama."
            )
        payload = json.dumps(
            {
                "systemInstruction": {"parts": [{"text": self.system_prompt}]},
                "contents": [{"parts": [{"text": user_content}]}],
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{base}:generateContent?key={api_key}",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise BrainUnavailableError(f"Gemini أعاد {exc.code}: {exc.reason}") from exc
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            raise BrainUnavailableError(f"تعذّر الوصول إلى Gemini: {exc}") from exc
        text = data.get("candidates", [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "")
        return BrainResponse(text=text, provider="gemini", model=self.model,
                             meta={"grounded": "ذاكرة" in user_content})

    # ------------------------------------------------------------------ #
    # Llama.cpp (local GGUF model, real inference)
    # ------------------------------------------------------------------ #
    def _llamacpp(self, prompt: str, context: list[str]) -> BrainResponse:
        """Run a real local GGUF model via llama-cpp-python.

        The model file is loaded once and reused. Uses the model's chat
        template when available so instruction-tuned models answer well.
        """
        model_path = self.model or os.getenv("AIEVO_LLAMA_MODEL")
        if not model_path:
            raise BrainUnavailableError(
                "طريق llamacpp يحتاج مسار نموذج GGUF: عيّن AIEVO_LLAMA_MODEL."
            )
        try:
            from llama_cpp import Llama
        except ImportError as exc:
            raise BrainUnavailableError(
                "llama-cpp-python غير مثبت. نفّذ: pip install llama-cpp-python"
            ) from exc

        if self._llm is None or self._llm_path != model_path:
            self._llm = Llama(model_path=model_path, n_ctx=4096, verbose=False)
            self._llm_path = model_path

        messages = [{"role": "system", "content": self.system_prompt}]
        if context:
            messages.append({
                "role": "user",
                "content": "معلومات من ذاكرة النظام:\n" + "\n".join(f"- {c}" for c in context),
            })
        messages.append({"role": "user", "content": prompt})

        try:
            out = self._llm.create_chat_completion(
                messages=messages,
                temperature=0.7,
                max_tokens=512,
            )
            text = out["choices"][0]["message"]["content"]
        except Exception as exc:  # llama-cpp errors vary widely
            raise BrainUnavailableError(f"تعذّر توليد الإجابة من النموذج: {exc}") from exc

        return BrainResponse(
            text=text,
            provider="llamacpp",
            model=os.path.basename(model_path),
            meta={"grounded": bool(context), "context_count": len(context)},
        )


def get_brain(provider: str | None = None, model: str | None = None) -> SovereignBrain:
    """Return a brain instance configured from env vars by default."""
    return SovereignBrain(provider=provider, model=model)
