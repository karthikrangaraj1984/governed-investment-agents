"""A scripted stand-in for the Anthropic client, so the agent loop and chat page run without credentials."""
from types import SimpleNamespace as NS


class _Stream:
    def __init__(self, msg):
        self.msg = msg
        self.text_stream = [b.text for b in msg.content if b.type == "text"]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get_final_message(self):
        return self.msg


class FakeClient:
    """Investigates POS-EQ004, proposes a resolution, checks sign-off, then answers in text."""

    SCRIPT = [
        [NS(type="text", text="Checking. "),
         NS(type="tool_use", id="t1", name="explain_break", input={"break_id": "POS-EQ004"}),
         NS(type="tool_use", id="t2", name="get_trades", input={"security_id": "EQ004"})],
        [NS(type="tool_use", id="t3", name="propose_resolution",
            input={"break_id": "POS-EQ004", "cause": "MISSING_INTERNAL_TRADE",
                   "commentary": "HP-75011 (ORD-9917) sells 12,000 with no internal booking.",
                   "proposed_action": "Confirm with the desk, then book the trade (Middle Office).",
                   "adjustment_usd": -520440.0})],
        [NS(type="tool_use", id="t4", name="signoff_status", input={})],
        [NS(type="text", text="POS-EQ004 is with a reviewer: the prime broker has a sell we never booked.")],
    ]

    def __init__(self):
        self.requests = []
        self.beta = NS(messages=NS(stream=self._stream))

    def _stream(self, **kw):
        self.requests.append(kw)
        step = self.SCRIPT[(len(self.requests) - 1) % len(self.SCRIPT)]
        last = step is self.SCRIPT[-1]
        return _Stream(NS(stop_reason="end_turn" if last else "tool_use", content=step))
