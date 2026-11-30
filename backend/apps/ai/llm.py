"""LLM provider adapter (Anthropic Messages API with tool use). Only used when AI mode is live/sandbox."""
import requests
from django.conf import settings

from apps.core.exceptions import IntegrationError
from apps.core.integrations import logged_call


def chat_completion(system, messages, tools, max_tokens=1024):
    conf = settings.AI
    if not conf["API_KEY"]:
        raise IntegrationError("AI_API_KEY not configured", kind="ai", retryable=False)
    with logged_call("ai", "messages", request_summary={"model": conf["MODEL"], "turns": len(messages)}) as rec:
        resp = requests.post("https://api.anthropic.com/v1/messages", timeout=60,
                             headers={"x-api-key": conf["API_KEY"], "anthropic-version": "2023-06-01",
                                      "content-type": "application/json"},
                             json={"model": conf["MODEL"], "max_tokens": max_tokens, "system": system,
                                   "messages": messages, "tools": tools})
        data = resp.json()
        rec["response"] = {"status": resp.status_code, "stop": data.get("stop_reason"), "usage": data.get("usage")}
        if resp.status_code >= 400:
            raise IntegrationError(data.get("error", {}).get("message", "AI provider error"), kind="ai")
        return data
