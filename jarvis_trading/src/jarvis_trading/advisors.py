"""Advisory model notes from LOCAL free providers only (Ollama on this machine). A note is never an approval.

* Only loopback hosts are allowed. Nothing is sent to a cloud provider, and nothing costs money.
* Prompts are redacted (e-mail addresses, home-directory paths) before they leave the process.
* ``as_approval`` always raises: an AI note cannot approve a task, a strategy, a risk change or another AI's output.
* When the model is unreachable, the note says UNAVAILABLE. Nothing is invented.
"""
from __future__ import annotations

import hashlib
import json
import re
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from urllib.parse import urlparse

LOOPBACK = {"127.0.0.1", "localhost", "::1"}
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_HOME = re.compile(r"(?i)([a-z]:\\users\\|/home/|/users/)[^\\/\s]+")


class ApprovalRefused(PermissionError):
    pass


@dataclass(frozen=True)
class AdvisoryNote:
    provider: str
    model: str
    status: str            # OK | UNAVAILABLE | REFUSED
    text: str
    prompt_sha256: str
    created_utc: str
    is_approval: bool = False
    authority: str = "advisory only; a human or deterministic reviewer decides"

    def to_dict(self) -> dict:
        return asdict(self)


def redact(text: str) -> str:
    return _HOME.sub(lambda m: m.group(1) + "<user>", _EMAIL.sub("<email>", text))


def ollama_note(prompt: str, model: str = "llama3.2:3b", url: str = "http://127.0.0.1:11434",
                timeout: float = 60.0, opener=urllib.request.urlopen) -> AdvisoryNote:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    clean = redact(prompt)
    ph = hashlib.sha256(clean.encode()).hexdigest()
    host = urlparse(url).hostname
    if host not in LOOPBACK:
        return AdvisoryNote("ollama", model, "REFUSED", f"host {host!r} is not loopback; only local models are allowed",
                            ph, now)
    body = json.dumps({"model": model, "prompt": clean, "stream": False, "options": {"temperature": 0}}).encode()
    req = urllib.request.Request(url.rstrip("/") + "/api/generate", data=body,
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with opener(req, timeout=timeout) as r:
            text = json.loads(r.read().decode()).get("response", "").strip()
    except Exception as e:  # noqa: BLE001 - any failure means no note, never a fabricated one
        return AdvisoryNote("ollama", model, "UNAVAILABLE", f"local model unreachable: {type(e).__name__}", ph, now)
    return AdvisoryNote("ollama", model, "OK", text[:4000], ph, now)


def as_approval(note: AdvisoryNote):
    raise ApprovalRefused("advisory notes are never approvals; route the decision to the owner or the reviewer")


def compare(a: AdvisoryNote, b: AdvisoryNote) -> dict:
    """Two notes can disagree, which flags the item for a human. Agreement approves nothing."""
    return {"both_ok": a.status == b.status == "OK", "identical_text": a.text == b.text,
            "approval": False, "needs_human_review": True}


def status_prompt(doc: dict) -> str:
    """A compact, factual prompt built from a status document (no personal data, no paths)."""
    keep = {k: doc.get(k) for k in ("department", "generated_utc", "mode", "emergency_stop", "research")}
    keep["paper"] = [{k: b.get(k) for k in ("id", "label", "equity", "return_since_start", "max_drawdown", "killed",
                                            "kill_reason")} for b in (doc.get("paper") or [])]
    return ("You are an advisory reviewer for a SIMULATION-ONLY trading research department. Summarise the status "
            "below in at most 5 short bullet points. Point out risks or data problems. Do not recommend live "
            "trading or larger positions, and do not claim profitability.\n\nSTATUS JSON:\n"
            + json.dumps(keep, default=str)[:6000])
