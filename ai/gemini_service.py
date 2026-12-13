import asyncio
import logging
import os

import httpx
from google import genai
from google.genai import errors, types

from data.user import owner_id, partner_id
from handlers.gemini.ai_control import get_ai_model, increment_ai_usage
from utils.time_helper import get_wib_now

logger = logging.getLogger(__name__)

API_SEMAPHORE = asyncio.Semaphore(1)
_gemini_key_cursor = 0

UNSUPPORTED_SYSTEM_INSTRUCTION_MODELS = {
    "gemma-3-1b-it",
    "gemma-3-4b-it",
    "gemma-3-12b-it",
    "gemma-3-27b-it",
}

GEMINI_FALLBACK_MODELS = [
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
    "gemma-3-27b-it",
]

OPENAI_COMPAT_FALLBACKS = [
    {
        "provider": "Groq",
        "env_var": "GROQ_API_KEY",
        "url": "https://api.groq.com/openai/v1/chat/completions",
        "models": ["llama-3.3-70b-versatile", "openai/gpt-oss-120b", "openai/gpt-oss-20b"],
    },
    {
        "provider": "NVIDIA NIM",
        "env_var": "NVIDIA_API_KEY",
        "url": "https://integrate.api.nvidia.com/v1/chat/completions",
        "models": ["nvidia/nemotron-3.5-bolt-e4b", "meta/llama-3.3-70b-instruct"],
    },
    {
        "provider": "OpenRouter",
        "env_var": "OPENROUTER_API_KEY",
        "url": "https://openrouter.ai/api/v1/chat/completions",
        "models": ["nvidia/nemotron-3.5-lightning:free", "nvidia/nemotron-3-ultra-550b-a55b:free"],
    },
]


def _get_split_keys(env_var: str) -> list[str]:
    raw = os.getenv(env_var, "").strip()
    return [k.strip() for k in raw.split(",") if k.strip()]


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


async def _call_gemini_once(
    api_key: str,
    model_name: str,
    prompt: str,
    user_id: int,
    system_instruction: str,
) -> str | None:
    client = genai.Client(api_key=api_key)
    if model_name in UNSUPPORTED_SYSTEM_INSTRUCTION_MODELS:
        contextual_prompt = (
            f"{system_instruction}\n\n"
            f"[Context: The user speaking to you has user_id = {user_id}]\n\n"
            f"{prompt}"
        )
        config = types.GenerateContentConfig()
    else:
        contextual_prompt = (
            f"[Context: The user speaking to you has user_id = {user_id}]\n\n"
            f"{prompt}"
        )
        config = types.GenerateContentConfig(system_instruction=system_instruction)

    response = await asyncio.to_thread(
        client.models.generate_content,
        model=model_name,
        contents=contextual_prompt,
        config=config,
    )
    return response.text if getattr(response, "text", None) else None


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

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_instruction},
            {
                "role": "user",
                "content": f"[Context: user_id = {user_id}]\n\n{prompt}",
            },
        ],
    }

    async with httpx.AsyncClient(timeout=30.0) as client:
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
    """Generate an LLM response with multi-key Gemini rotation and multi-provider fallback."""
    global _gemini_key_cursor

    active_system = system_override if system_override else _build_default_system_instruction()
    primary_model = model_override if model_override else await get_ai_model()
    gemini_keys = _get_split_keys("GEMINI_API_KEY")

    gemini_models = [primary_model]
    for fallback_model in GEMINI_FALLBACK_MODELS:
        if fallback_model not in gemini_models:
            gemini_models.append(fallback_model)

    async with API_SEMAPHORE:
        # Tier 1: Google AI Studio (rotate across all available keys, then fallback models)
        if gemini_keys:
            num_keys = len(gemini_keys)
            start_idx = _gemini_key_cursor % num_keys

            for model_name in gemini_models:
                for offset in range(num_keys):
                    key_idx = (start_idx + offset) % num_keys
                    api_key = gemini_keys[key_idx]
                    try:
                        text = await _call_gemini_once(
                            api_key=api_key,
                            model_name=model_name,
                            prompt=prompt,
                            user_id=user_id,
                            system_instruction=active_system,
                        )
                        if text:
                            _gemini_key_cursor = (key_idx + 1) % num_keys
                            await increment_ai_usage()
                            return {
                                "type": "text",
                                "content": text,
                                "rpd_warning": False,
                            }
                    except errors.APIError as e:
                        logger.warning(
                            f"[LLM] Gemini key#{key_idx + 1} ({model_name}) error: {e}"
                        )
                    except Exception as e:
                        logger.warning(
                            f"[LLM] Gemini key#{key_idx + 1} ({model_name}) failed: {e}"
                        )

        # Tier 2-4: Groq -> NVIDIA NIM -> OpenRouter
        for cfg in OPENAI_COMPAT_FALLBACKS:
            keys = _get_split_keys(cfg["env_var"])
            if not keys:
                continue
            for key_idx, api_key in enumerate(keys):
                for model_name in cfg["models"]:
                    try:
                        text = await _call_openai_compat(
                            provider=cfg["provider"],
                            url=cfg["url"],
                            api_key=api_key,
                            model=model_name,
                            prompt=prompt,
                            user_id=user_id,
                            system_instruction=active_system,
                        )
                        if text:
                            await increment_ai_usage()
                            return {
                                "type": "text",
                                "content": text,
                                "rpd_warning": False,
                            }
                    except Exception as e:
                        logger.warning(
                            f"[LLM] {cfg['provider']} key#{key_idx + 1} ({model_name}) failed: {e}"
                        )

    return {
        "type": "text",
        "content": "Duh, Faby lagi error nih karena semua API LLM lagi sibuk/limit. Coba lagi sebentar ya!",
        "rpd_warning": False,
    }
