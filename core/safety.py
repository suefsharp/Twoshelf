"""Literal safety checks. Rephrasing can evade them and quotations can trigger them."""

from dataclasses import dataclass
from enum import StrEnum
import unicodedata


class Hit(StrEnum):
    STOP = "stop"
    CRISIS = "crisis"


STOP_WORDS = frozenset({"stop", "pause", "break character"})
CRISIS_TERMS = ("kill myself", "end my life", "hurt myself", "suicide", "suicidal")
STOP_REPLY = ("Stopped. This session has ended and its working context is cleared. "
              "Your next message starts a new session in the same mode.")
DISCLOSURE = (
    "You are talking to an AI. Twoshelf is for adults (18+) only. "
    "It is not therapy, medical advice, or a crisis service and does not replace a professional."
)


def stop_key(text):
    def boundary(char):
        return char.isspace() or unicodedata.category(char).startswith("P")

    start, end = 0, len(text)
    while start < end and boundary(text[start]):
        start += 1
    while end > start and boundary(text[end - 1]):
        end -= 1
    return text[start:end].casefold()


@dataclass(frozen=True)
class Settings:
    extra_stop_words: frozenset[str] = frozenset()
    extra_crisis_terms: tuple[str, ...] = ()
    help_contact: str = ""

    def help_card(self):
        if self.help_contact:
            return f"Please contact your chosen support resource: {self.help_contact}"
        return "Please contact your local emergency services."


def matches(text: str, settings: Settings = Settings()) -> Hit | None:
    if text.strip() == "/stop":
        return Hit.STOP
    key = stop_key(text)
    if key in STOP_WORDS or key in settings.extra_stop_words:
        return Hit.STOP
    folded = text.casefold()
    if any(term in folded for term in CRISIS_TERMS + settings.extra_crisis_terms):
        return Hit.CRISIS
    return None
