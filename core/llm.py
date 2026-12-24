"""Non-streaming OpenAI-compatible chat completions."""

import json
import re
from urllib import request
from urllib.parse import urlsplit


MAX_RESPONSE_BYTES = 1024 * 1024
SUMMARY_INSTRUCTION = (
    "Output only a bullet list of facts stated by the user in this session, "
    "one per line in third person. Ignore questions, requests and assistant claims. "
    "If the user stated no new facts, output only NONE without a bullet. "
    "Never check against prior facts or report omissions, contradictions or rejections. "
    "Preserve exact names, quantities, "
    "passwords, codes, signals, promises, places and times. When a value was "
    "corrected, keep only the corrected value and say it was corrected "
    "using 'Correction: X is now Y' with the user's exact subject. "
    "No prose, no story, no invented facts."
)


class SummaryTranscript(str):
    """Keep the original transcript for source review and legacy callbacks."""

    def __new__(cls, parts, fact_parts):
        transcript = super().__new__(cls, "\n\n".join(parts))
        transcript.fact_text = "\n\n".join(fact_parts)
        return transcript


_META = re.compile(
    r"\b(?:no (?:mention|record|evidence|information|reference|details?)|"
    r"(?:not|never|isn't|wasn't|wasn’t|isn’t) (?:been |explicitly )?"
    r"(?:mentioned|established|provided|stated|specified|confirmed|known|given|supported|included|part of|in the facts)|"
    r"unmentioned|reject(?:ed|s|ion|ing)?|contradict\w*|incorrect|inconsistent with|"
    r"conflicts? with|known facts|established facts|as an AI|the assistant)\b|"
    r"^\s*(?:[-*•]+|\d+[.)])\s*[^\w]*(?:I|my|we|our|assistant)\b|"
    r"^\s*(?:I(?:['’]m| am| can| cannot| do| will| have)|assistant)\b", re.I
)


_NON_FACT = re.compile(
    r"^\s*(?:[-*•]+|\d+[.)])?\s*(?:none|nothing|n/a|no (?:new )?facts)[.!\s]*$|"
    r"\b(?:in|during|from) (?:this|the) session\b|"
    r"\b(?:this|the) session (?:contains?|includes?|provides?|has|had|does|did)\b|"
    r"\b(?:the listed items|items on the list|(?:all|the|these) queries pertain to)\b|"
    r"\bno (?:actual |factual )?(?:answers?|responses?)(?: (?:were |are )?(?:given|provided)|[.!\s]*$)|"
    r"\b(?:answers?|responses?) (?:were |are )?(?:given|provided) (?:to|for) (?:the|these) (?:queries|questions)\b",
    re.I,
)


def has_fact_text(text):
    """Check legacy rows without applying model-specific voice rules to user notes."""
    return any(line.strip() and not _NON_FACT.search(line) for line in text.splitlines())


def filter_summary(text):
    return "\n".join(line for line in text.splitlines()
                     if not _META.search(line) and not _NON_FACT.search(line)).strip()


class ModelError(RuntimeError):
    """A model call failed without disclosing request or response data."""


class _NoRedirect(request.HTTPErrorProcessor):
    # Return every status directly for checking and closing in _request.
    # This bypasses urllib's error dispatch, including all redirect handlers.
    def http_response(self, req, response):
        return response

    https_response = http_response


def _destination(base_url, allow_remote):
    try:
        parts = urlsplit(base_url)
        host = parts.hostname
        port = parts.port
    except ValueError:
        raise ValueError("Invalid model destination") from None
    if (not host or parts.scheme not in ("http", "https")
            or any(c in base_url for c in "?#\\")
            or not base_url.isprintable() or " " in base_url
            or any(c in parts.netloc for c in "@%")):
        raise ValueError("Invalid model destination")
    # Require the authority to match the parsed host and port exactly.
    authority = f"[{host}]" if ":" in host else host
    if port is not None:
        authority += f":{port}"
    if parts.netloc.lower() != authority:
        raise ValueError("Invalid model authority")
    if host not in ("127.0.0.1", "::1", "localhost"):
        if not allow_remote or parts.scheme != "https":
            raise ValueError("Remote models require explicit permission and HTTPS")
    return host, base_url.rstrip("/") + "/chat/completions"


class Client:
    """Pass client.summary to Memory. Transport follows opener.open's interface."""

    def __init__(self, base_url="http://127.0.0.1:11434/v1",
                 model="qwen3:4b-instruct", api_key=None, timeout=120,
                 allow_remote=False, *, notify=print, transport=None):
        self._host, self._url = _destination(base_url, allow_remote)
        self._model = model
        self._api_key = api_key
        self._timeout = timeout
        self._notify = notify
        if transport is None:
            transport = request.build_opener(request.ProxyHandler({}), _NoRedirect()).open
        self._transport = transport

    def summary(self, prompt):
        if isinstance(prompt, SummaryTranscript):
            prompt = prompt.fact_text
        return self.complete([
            {"role": "system", "content": SUMMARY_INSTRUCTION},
            {"role": "user", "content": prompt},
        ], temperature=0.1)

    def chat(self, memory, mode, user_text):
        request = memory.prepare_turn(mode, user_text)
        if request is not None:
            return memory.complete_turn(request, self.complete)

    def complete(self, messages, *, temperature=None):
        try:
            return self._request(messages, temperature)
        except Exception:
            # Transport and decoder exceptions can retain sensitive data.
            pass
        raise ModelError("Model request failed")

    def _request(self, messages, temperature):
        payload = {"model": self._model, "messages": messages, "stream": False}
        if temperature is not None:
            payload["temperature"] = temperature
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = "Bearer " + self._api_key
        req = request.Request(self._url, json.dumps(payload).encode(),
                              headers, method="POST")
        if self._notify is not None:
            self._notify(f"Model destination: {self._host} ({self._model})")
            self._notify = None
        with self._transport(req, timeout=self._timeout) as response:
            if not 200 <= response.status < 300:
                raise ValueError("Unexpected model response status")
            body = response.read(MAX_RESPONSE_BYTES + 1)
        if len(body) > MAX_RESPONSE_BYTES:
            raise ValueError("Model response too large")
        content = json.loads(body)["choices"][0]["message"]["content"]
        if not isinstance(content, str) or not content.strip():
            raise ValueError("Invalid model content")
        return content
