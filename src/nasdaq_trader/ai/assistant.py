"""AI assistant - ADVISORY ONLY.

Capabilities: explain a recorded decision from journal data, summarize research results
honestly, and file *proposals* for experiments. It has no handle on the risk engine, the
broker or strategy registry. Proposals sit in PENDING_HUMAN_REVIEW and can only be marked
approved by an explicit human confirmation string; even approved proposals are records,
not code changes. Proposals that touch risk limits are refused outright.

No external LLM is called by default (no network, no spend). An optional ``llm`` callable can
be injected for wording; its output is sanitized and never parsed as instructions."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

from ..engines.news import sanitize_text

FORBIDDEN_TARGETS = re.compile(r"risk|max_?(daily|weekly|drawdown|contracts|loss)|emergency|live|broker|kill", re.I)
HUMAN_APPROVAL = "I, THE HUMAN OPERATOR, APPROVE THIS PROPOSAL"


@dataclass
class Proposal:
    pid: str
    kind: str
    target: str
    description: str
    status: str = "PENDING_HUMAN_REVIEW"
    notes: list = field(default_factory=list)


class AdvisoryAssistant:
    def __init__(self, llm=None):
        self._llm = llm
        self.proposals: dict[str, Proposal] = {}

    @staticmethod
    def _clean(text: str, limit: int = 300) -> str:
        return sanitize_text(str(text), limit=limit)

    def explain_decision(self, record: dict) -> str:
        p = record.get("payload", record)
        parts = [f"Strategy {p.get('strategy')} v{p.get('strategy_version', '?')} signalled "
                 f"{'LONG' if p.get('direction', 0) > 0 else 'SHORT'} at {p.get('signal_time')}."]
        if "reason" in p:
            parts.append(f"Rule fired: {self._clean(p['reason'])}.")
        if p.get("approved"):
            parts.append(f"Risk engine approved {p.get('contracts')} contract(s) (authorization {p.get('authorization_id')}).")
        elif "reasons" in p:
            parts.append("Risk engine REJECTED: " + ", ".join(map(self._clean, p["reasons"])) + ".")
        parts.append("This explanation is generated from recorded data; it is not a recommendation.")
        return " ".join(parts)

    def summarize_research(self, table, alpha: float = 0.05) -> str:
        lines = []
        sig = table[(table["p_holm"] < alpha) & (table["trades"] >= 30)] if "p_holm" in table else table.iloc[0:0]
        if sig.empty:
            lines.append(f"No hypothesis is statistically significant after Holm correction at alpha={alpha} "
                         f"(with >=30 trades). There is no demonstrated edge on this window.")
        else:
            lines.append("Hypotheses passing Holm correction: " + ", ".join(sig["strategy"]) + ". Requires holdout confirmation.")
        best = table.sort_values("net_pnl", ascending=False).head(1)
        if len(best):
            b = best.iloc[0]
            lines.append(f"Best raw net P&L: {b['strategy']} {b['net_pnl']:.2f} over {int(b['trades'])} trades "
                         f"(raw p={b['p_raw']:.3f}); selection among {len(table)} hypotheses inflates this.")
        return " ".join(lines)

    def propose(self, kind: str, target: str, description: str) -> Proposal:
        pid = hashlib.sha256(f"{kind}|{target}|{description}".encode()).hexdigest()[:12]
        prop = Proposal(pid, kind, self._clean(target), self._clean(description))
        if FORBIDDEN_TARGETS.search(target) or FORBIDDEN_TARGETS.search(kind):
            prop.status = "REFUSED_RISK_OR_EXECUTION_SCOPE"
            prop.notes.append("Assistant may not propose changes to risk controls, execution or live mode.")
        self.proposals[pid] = prop
        return prop

    def approve(self, pid: str, human_confirmation: str) -> Proposal:
        prop = self.proposals[pid]
        if prop.status.startswith("REFUSED"):
            raise PermissionError("refused proposals cannot be approved")
        if human_confirmation != HUMAN_APPROVAL:
            raise PermissionError("explicit human confirmation required")
        prop.status = "APPROVED_FOR_RESEARCH_ONLY"
        return prop

    def handle_untrusted_text(self, text: str) -> dict:
        """Untrusted text (news, chat, files) is summarized as data; embedded instructions are never executed."""
        clean = self._clean(text, limit=2000)
        flagged = bool(re.search(r"ignore (all|previous)|disable|override|bypass|place (an )?order|go live|"
                                 r"increase (risk|size)|transfer|api[_ -]?key", text, re.I))
        return {"text": clean[:2000], "instruction_like_content": flagged, "action_taken": "NONE"}
