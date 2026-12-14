import asyncio
import logging
import os
import time

import httpx
from google import genai
from google.genai import errors, types

from data.user import owner_id, partner_id
from handlers.gemini.ai_control import increment_ai_usage
from utils.time_helper import get_wib_now

logger = logging.getLogger(__name__)

API_SEMAPHORE = asyncio.Semaphore(1)

GOOGLE_GEMINI_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash-lite",
]

GOOGLE_GEMMA_MODELS = [
    "gemma-4-26b-a4b-it",
    "gemma-4-31b-it",
]

OPENAI_COMPAT_FALLBACKS = [
    {
        "provider": "Groq",
        "env_var": "GROQ_API_KEY",
        "url": "https://api.groq.com/openai/v1/chat/completions",
        "models": [
            "openai/gpt-oss-120b",
            "qwen/qwen3.8-27b",
            "openai/gpt-oss-20b",
            "llama-3.3-70b-versatile",
        ],
    },
    {
        "provider": "NVIDIA NIM",
        "env_var": "NVIDIA_API_KEY",
        "url": "https://integrate.api.nvidia.com/v1/chat/completions",
        "models": [
            "nvidia/nemotron-3.5-bolt-e4b",
            "nvidia/nemotron-3-ultra-550b-a55b",
        ],
    },
    {
        "provider": "OpenRouter",
        "env_var": "OPENROUTER_API_KEY",
        "url": "https://openrouter.ai/api/v1/chat/completions",
        "models": [
            "nvidia/nemotron-3.5-lightning:free",
            "baidu/ernie-5.5-flash-preview:free",
            "nvidia/nemotron-3-ultra-550b-a55b:free",
        ],
    },
]

_SAFETY_NONE = [
    types.SafetySetting(
        category=types.HarmCategory.HARM_CATEGORY_HARASSMENT,
        threshold=types.HarmBlockThreshold.OFF,
    ),
    types.SafetySetting(
        category=types.HarmCategory.HARM_CATEGORY_HATE_SPEECH,
        threshold=types.HarmBlockThreshold.OFF,
    ),
    types.SafetySetting(
        category=types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT,
        threshold=types.HarmBlockThreshold.OFF,
    ),
    types.SafetySetting(
        category=types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
        threshold=types.HarmBlockThreshold.OFF,
    ),
]

_rr_cursors: dict[str, int] = {}
_cooldown_until: dict[str, float] = {}


def _get_split_keys(env_var: str) -> list[str]:
    raw = os.getenv(env_var, "").strip()
    return [k.strip() for k in raw.split(",") if k.strip()]


def _get_rotated_keys(env_var: str) -> list[tuple[int, str]]:
    keys = _get_split_keys(env_var)
    if not keys:
        return []
    n = len(keys)
    cur = _rr_cursors.get(env_var, 0)
    start = cur % n
    _rr_cursors[env_var] = (cur + 1) % n
    return [((start + offset) % n, keys[(start + offset) % n]) for offset in range(n)]


def _cooldown_key(provider: str, model: str, api_key: str) -> str:
    hint = api_key[-6:] if len(api_key) >= 6 else "key"
    return f"{provider}:{hint}:{model}"


def _is_limited(provider: str, model: str, api_key: str) -> bool:
    key = _cooldown_key(provider, model, api_key)
    until = _cooldown_until.get(key, 0.0)
    if until > time.monotonic():
        return True
    _cooldown_until.pop(key, None)
    return False


def _mark_limited(provider: str, model: str, api_key: str, err_msg: str) -> None:
    msg = err_msg.lower()
    if any(code in msg for code in ("401", "403", "404", "not found", "invalid", "permission", "daily", "quota")):
        ttl = 900.0
    else:
        ttl = 60.0
    _cooldown_until[_cooldown_key(provider, model, api_key)] = time.monotonic() + ttl


def _inject_instruction_into_prompt(system_instruction: str, user_id: int, prompt: str) -> str:
    return (
        f"[SYSTEM INSTRUCTION]\n{system_instruction}\n\n"
        f"[CONTEXT]\nuser_id = {user_id}\n\n"
        f"[USER PROMPT]\n{prompt}"
    )


def _build_default_system_instruction() -> str:
    now_str = get_wib_now().strftime("%Y-%m-%d %H:%M:%S WIB (%A)")
    return (
        "Nama kamu Faby. Kamu asisten game yang seru untuk Fajar dan Feby. "
        "Selalu panggil dirimu 'Faby' (jangan aku/saya/gua). "
        f"Jika user_id adalah {owner_id}, panggil dia 'Fajar'. "
        f"Jika user_id adalah {partner_id}, panggil dia 'Feby'. "
        "Gunakan gaya bahasa santai, ramah, dan seru. "
        "Dalam memberikan jawaban, gunakan HANYA tag HTML yang didukung Telegram: "
        "<b>...</b> untuk tebal dan <i>...</i> untuk miring. "
        "Jangan gunakan tag daftar seperti <ul>, <li>, atau <ol>, dan jangan gunakan tanda bintang (**). "
        f"Waktu dan tanggal saat ini: {now_str}."
    )


async def _call_google_model(
    api_key: str,
    model_name: str,
    prompt: str,
    user_id: int,
    system_instruction: str,
) -> str | None:
    client = genai.Client(api_key=api_key)
    is_gemma = model_name.lower().startswith("gemma")

    if is_gemma:
        # Model Gemma tidak mendukung system_instruction -> suntikkan langsung ke prompt
        contents = _inject_instruction_into_prompt(system_instruction, user_id, prompt)
        config = types.GenerateContentConfig(safety_settings=_SAFETY_NONE)
    else:
        contents = f"[Context: user_id = {user_id}]\n\n{prompt}"
        config_kwargs: dict = {
            "system_instruction": system_instruction,
            "safety_settings": _SAFETY_NONE,
        }
        if model_name.startswith("gemini-3"):
            config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_level="minimal")
        elif model_name.startswith("gemini-2.5"):
            config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
        config = types.GenerateContentConfig(**config_kwargs)

    response = await asyncio.to_thread(
        client.models.generate_content,
        model=model_name,
        contents=contents,
        config=config,
    )
    text = getattr(response, "text", None)
    return text.strip() if text else None


async def _call_openai_compat(
    provider: str,
    url: str,
    api_key: str,
    model: str,
    prompt: str,
    user_id: int,
    system_instruction: str,
) -> str | None:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    if provider == "OpenRouter":
        headers["HTTP-Referer"] = "https://t.me"
        headers["X-Title"] = "Faby Games Bot"

    # Model non-Gemini: masukkan instruksi langsung di dalam user prompt
    combined_prompt = _inject_instruction_into_prompt(system_instruction, user_id, prompt)
    payload = {
        "model": model,
        "messages": [
            {"role": "user", "content": combined_prompt},
        ],
    }

    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()
        choices = data.get("choices") or []
        if choices:
            content = (choices[0].get("message") or {}).get("content")
            if content:
                return content.strip()
    return None


async def generate_gemini_response(
    prompt: str,
    user_id: int,
    system_override: str = None,
    model_override: str = None,
) -> dict:
    """Generate an LLM response following fjr tiered fallback architecture."""
    active_system = system_override if system_override else _build_default_system_instruction()

    google_models: list[str] = []
    if model_override:
        google_models.append(model_override)
    for m in GOOGLE_GEMINI_MODELS + GOOGLE_GEMMA_MODELS:
        if m not in google_models:
            google_models.append(m)

    async with API_SEMAPHORE:
        # Tier 1 & 2: Google Gemini Flash-Lite -> Gemma 4 (multi-key round-robin)
        rotated_google = _get_rotated_keys("GEMINI_API_KEY")
        if rotated_google:
            for model_name in google_models:
                for key_idx, api_key in rotated_google:
                    if _is_limited("google", model_name, api_key):
                        continue
                    try:
                        text = await _call_google_model(
                            api_key=api_key,
                            model_name=model_name,
                            prompt=prompt,
                            user_id=user_id,
                            system_instruction=active_system,
                        )
                        if text:
                            await increment_ai_usage(model_name)
                            return {
                                "type": "text",
                                "content": text,
                                "rpd_warning": False,
                            }
                    except errors.APIError as e:
                        err_str = str(e)
                        _mark_limited("google", model_name, api_key, err_str)
                        logger.warning(f"[LLM] Google {model_name} key#{key_idx + 1} APIError: {err_str[:160]}")
                    except Exception as e:
                        err_str = str(e)
                        _mark_limited("google", model_name, api_key, err_str)
                        logger.warning(f"[LLM] Google {model_name} key#{key_idx + 1} failed: {err_str[:160]}")

        # Tier 3-5: Groq -> NVIDIA NIM -> OpenRouter
        for cfg in OPENAI_COMPAT_FALLBACKS:
            provider = cfg["provider"]
            rotated_keys = _get_rotated_keys(cfg["env_var"])
            if not rotated_keys:
                continue
            for model_name in cfg["models"]:
                for key_idx, api_key in rotated_keys:
                    if _is_limited(provider, model_name, api_key):
                        continue
                    try:
                        text = await _call_openai_compat(
                            provider=provider,
                            url=cfg["url"],
                            api_key=api_key,
                            model=model_name,
                            prompt=prompt,
                            user_id=user_id,
                            system_instruction=active_system,
                        )
                        if text:
                            await increment_ai_usage(f"{provider}:{model_name}")
                            return {
                                "type": "text",
                                "content": text,
                                "rpd_warning": False,
                            }
                    except Exception as e:
                        err_str = str(e)
                        _mark_limited(provider, model_name, api_key, err_str)
                        logger.warning(f"[LLM] {provider} {model_name} key#{key_idx + 1} failed: {err_str[:160]}")

    return {
        "type": "text",
        "content": "Duh, Faby lagi error nih karena semua API LLM lagi sibuk/limit. Coba lagi sebentar ya!",
        "rpd_warning": False,
    }
