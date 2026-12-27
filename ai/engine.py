"""
ai/engine.py — OpenAI-compatible chat completion client.
(Updated: 429 retry-after support, better error logging)
"""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Optional

import aiohttp

from config import CFG

log = logging.getLogger("rooms.ai")


class AIEngine:
    def __init__(self):
        self._http: Optional[aiohttp.ClientSession] = None

    async def start(self) -> None:
        self._http = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=CFG.AI_TIMEOUT),
            headers={"Authorization": f"Bearer {CFG.AI_API_KEY}"},
        )

    async def close(self) -> None:
        if self._http:
            await self._http.close()
            self._http = None

    async def chat(self, system: str, history: list[dict], user_prompt: str) -> str:
        if not CFG.AI_API_KEY or not CFG.ai_base:
            raise RuntimeError("AI provider not configured (AI_API_KEY / AI_PROVIDER).")

        messages = [{"role": "system", "content": system}]
        for h in history:
            if h["role"] == "system":
                messages.append({"role": "user", "content": h["text"]})
                continue
            messages.append({
                "role": "user" if h["role"] == "B" else "assistant",
                "content": h["text"],
            })
        messages.append({"role": "user", "content": user_prompt})

        payload = {
            "model": CFG.ai_model,
            "messages": messages,
            "max_tokens": 350,
            "temperature": 0.9,
            "presence_penalty": 0.6,
            "frequency_penalty": 0.4,
        }

        last_err: Optional[Exception] = None
        for attempt in range(1, CFG.MAX_AI_RETRIES + 1):
            try:
                async with self._http.post(
                    f"{CFG.ai_base.rstrip('/')}/chat/completions", json=payload
                ) as resp:
                    if resp.status == 429:
                        retry_after = int(resp.headers.get("retry-after", 10))
                        log.warning("AI 429 rate limit — waiting %ss (attempt %s)",
                                    retry_after, attempt)
                        await asyncio.sleep(retry_after + 1)
                        raise aiohttp.ClientResponseError(
                            resp.request_info, resp.history, status=resp.status)
                    resp.raise_for_status()
                    data = await resp.json()
                    text = data["choices"][0]["message"]["content"].strip()
                    return re.sub(r"^(Participant [AB]:\s*)+", "", text)
            except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, IndexError) as e:
                last_err = e
                log.warning("AI attempt %s failed: %s", attempt, type(e).__name__)
                await asyncio.sleep(2 ** attempt)
        raise RuntimeError(
            f"AI request failed after {CFG.MAX_AI_RETRIES} retries: {last_err}")
