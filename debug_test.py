"""Debug script to understand the test_handler failure."""
import asyncio
import sys

# Simulate the test environment
from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef, Target
from corepkg.runtime.sender import Sender, apply_intents
from corepkg.runtime.peer import PeerRegistry
from corepkg.runtime.sender import _intent_to_dict, _handle_intent


class FakePeer:
    def __init__(self, name, result=True):
        self.name = name
        self.result = result
        self.called = []

    async def send_text(self, _content, **_kwargs):
        print(f"[BOT] send_text called: {_content!r}", file=sys.stderr)
        self.called.append((_content, _kwargs))
        return self.result


async def test_text_records_intent():
    env = Envelope(
        type="t",
        text="hello",
        source=SourceRef(kind=SourceKind.DINGTALK, name="erp_main"),
    )
    bot = FakePeer("default")
    peers = PeerRegistry({"default": bot})
    targets = [Target(kind="bot", name="default")]
    s = Sender(handler_targets=targets, env=env, peers=peers)

    result = await s.text("hello")
    assert result.succeeded == 0, f"Expected 0, got {result.succeeded}"
    assert len(s.intents()) == 1, f"Expected 1 intent, got {len(s.intents())}"

    # apply_intents actual send
    result = await apply_intents(s.intents(), peers=peers)
    print(f"result.succeeded={result.succeeded}", file=sys.stderr)
    print(f"bot.called={bot.called}", file=sys.stderr)
    assert result.succeeded == 1, f"Expected 1, got {result.succeeded}"
    assert bot.called == [("hello", {"at": [], "is_at_all": False})], f"bot.called={bot.called}"
    print("PASS", file=sys.stderr)


async def debug_dispatch():
    """Direct dispatch debug."""
    bot = FakePeer("default")
    from corepkg.contracts.intent import send_text
    from corepkg.contracts.envelope import Target as T

    intent = send_text("hello", target=T(kind="bot", name="default"))
    print(f"intent={intent}", file=sys.stderr)
    print(f"type(intent)={type(intent)}", file=sys.stderr)
    print(f"type(intent).__module__={type(intent).__module__}", file=sys.stderr)

    from corepkg.runtime.sender import _dispatch_intent

    result = await _dispatch_intent(bot, intent, intent.target)
    print(f"_dispatch_intent result={result}", file=sys.stderr)
    print(f"bot.called={bot.called}", file=sys.stderr)


if __name__ == "__main__":
    asyncio.run(debug_dispatch())
