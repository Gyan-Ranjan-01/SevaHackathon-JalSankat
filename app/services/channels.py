"""Sandbox transport contracts. No provider credentials or network calls."""
from dataclasses import dataclass
from typing import Any, Callable, Protocol, Sequence


@dataclass(frozen=True)
class Envelope:
    key: str
    recipient: str
    language: str
    text: str
    review_status: str
    approvals: tuple[str, ...]
    consent: bool
    dlt_template_id: str = ""
    whatsapp_template: str = ""


class Channel(Protocol):
    def send(self, item: Envelope) -> str:
        ...


@dataclass
class SandboxChannel:
    provider: str
    transport: Callable[[str, dict[str, Any]], str]

    def send(self, item: Envelope) -> str:
        if not item.consent or item.review_status != "native_reviewed":
            raise ValueError("Consent and native review required")
        if len({x.strip().casefold() for x in item.approvals if x.strip()}) < 2:
            raise ValueError("Two operators required")
        body = {"to": item.recipient, "language": item.language, "key": item.key}
        if self.provider in ("msg91", "twilio"):
            if not item.dlt_template_id:
                raise ValueError("DLT template required")
            body.update(template_id=item.dlt_template_id, message=item.text)
        elif self.provider == "whatsapp":
            if not item.whatsapp_template:
                raise ValueError("WhatsApp template required")
            body.update(template=item.whatsapp_template)
        elif self.provider == "ivr":
            body.update(speak=item.text)
        else:
            raise ValueError("Unknown provider")
        return self.transport(self.provider, body)


def attempt(item: Envelope, channels: Sequence[Channel]) -> str:
    """Only explicit rejection permits fallback. Unknown acceptance requires reconciliation."""
    for channel in channels:
        try:
            outcome = channel.send(item)
        except TimeoutError:
            return "unknown"
        if outcome != "rejected":
            return outcome
    return "rejected"
