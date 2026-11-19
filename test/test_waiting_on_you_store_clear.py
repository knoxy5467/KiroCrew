"""The waiting-on-you store's rewind clear and its refusal of a pending answer.

A rewind or regenerate discards the branch an ask was retired on, so the next turn
hears of no retired ask even when nothing was still pinned. An answer reservation
still being sent is refused with the retryable ``answer_pending``; ``answered`` is
kept for an answer that was accepted.
"""

from __future__ import annotations

import pytest
from waiting_on_you_helpers import (  # noqa: F401 -- fixtures are requested by name
    SLOT,
    ask,
    clock_fixture,
    new_store,
    pin,
    store_fixture,
)

from kiro_crew.dashboard import waiting_on_you as store_mod
from kiro_crew.waiting_on_you_contract import (
    CODE_ANSWER_PENDING,
    CODE_ANSWERED,
    AskError,
)


def _send_label(label: str):
    def check(_live: dict) -> str:
        return label

    return check


@pytest.mark.asyncio
async def test_a_rewind_after_a_dismiss_leaves_no_retired_ask_for_the_next_turn(store, clock):
    pinned = await pin(store, ask())
    await store.dismiss(SLOT, "scope-override", pinned["ask_id"])
    assert store.snapshot_for_turn(SLOT)["retired"]

    removed = await store.clear(SLOT, None, reason=store_mod.REASON_REWOUND)

    assert removed == []
    assert await store.take_retired(SLOT) == []
    assert not store.has_any(SLOT)
    restarted = new_store(clock)
    await restarted.warm()
    assert restarted.snapshot_for_turn(SLOT)["retired"] == []


@pytest.mark.asyncio
async def test_a_rewind_after_the_sweep_expired_the_last_ask_leaves_no_retired_ask(store, clock):
    await pin(store, ask())
    clock.now += store_mod.ASK_TTL_SECONDS
    expired = await store.sweep()
    assert [a["key"] for a in expired[SLOT]] == ["scope-override"]

    await store.clear(SLOT, None, reason=store_mod.REASON_REWOUND)

    assert await store.take_retired(SLOT) == []
    restarted = new_store(clock)
    await restarted.warm()
    assert restarted.snapshot_for_turn(SLOT)["retired"] == []


@pytest.mark.asyncio
async def test_the_agents_own_clear_keeps_the_retired_records(store):
    pinned = await pin(store, ask())
    await store.dismiss(SLOT, "scope-override", pinned["ask_id"])

    await store.clear(SLOT, None)

    assert [r["reason"] for r in await store.take_retired(SLOT)] == [store_mod.REASON_DISMISSED]


@pytest.mark.asyncio
async def test_a_second_answer_while_one_is_being_sent_is_refused_as_pending(store):
    pinned = await pin(store, ask())
    verdict, _payload = await store.reserve(
        SLOT, "scope-override", pinned["ask_id"], "a" * 12, _send_label("Hold")
    )
    assert verdict == "send"

    with pytest.raises(AskError) as refused:
        await store.reserve(
            SLOT, "scope-override", pinned["ask_id"], "b" * 12, _send_label("I posted it")
        )

    assert (refused.value.status, refused.value.code) == (409, CODE_ANSWER_PENDING)


@pytest.mark.asyncio
async def test_a_dismiss_while_an_answer_is_being_sent_is_refused_as_pending(store):
    pinned = await pin(store, ask())
    await store.reserve(SLOT, "scope-override", pinned["ask_id"], "c" * 12, _send_label("Hold"))

    with pytest.raises(AskError) as refused:
        await store.dismiss(SLOT, "scope-override", pinned["ask_id"])

    assert (refused.value.status, refused.value.code) == (409, CODE_ANSWER_PENDING)
    assert [a["key"] for a in store.asks(SLOT)] == ["scope-override"]


@pytest.mark.asyncio
async def test_an_answer_after_one_was_accepted_is_refused_as_answered(store):
    pinned = await pin(store, ask())
    await store.reserve(SLOT, "scope-override", pinned["ask_id"], "d" * 12, _send_label("Hold"))
    outcome = {"ok": True, "outcome": "sent", "answer_id": "d" * 12}
    await store.settle(SLOT, "scope-override", pinned["ask_id"], "d" * 12, outcome)

    with pytest.raises(AskError) as refused:
        await store.reserve(
            SLOT, "scope-override", pinned["ask_id"], "e" * 12, _send_label("I posted it")
        )

    assert (refused.value.status, refused.value.code) == (409, CODE_ANSWERED)
