import asyncio
import logging
from unittest import mock

import pytest

from providers import BeaconChain
from schemas.shared import Fork
from spec._ascii import GLOAS as GLOAS_ASCII_ART
from spec.common import Uint64
from spec.configs import Network, get_genesis_for_network, get_network_spec
from tasks import TaskManager


@mock.patch("providers.beacon_chain.time")
async def test_fulu_to_gloas_transition(
    clock: mock.Mock, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="BeaconChain")
    spec, _ = get_network_spec(Network._TESTS)
    spec.GLOAS_FORK_EPOCH = Uint64(2)
    genesis = get_genesis_for_network(Network._TESTS)
    clock.time.return_value = genesis.genesis_time
    chain = BeaconChain(
        spec=spec,
        genesis=genesis,
        task_manager=TaskManager(shutdown_event=asyncio.Event(), metrics=mock.Mock()),
    )

    def assert_current_fork(expected: Fork) -> None:
        assert chain.current_fork == expected

    readiness = "Ready for Gloas at epoch 2"
    transition = f"Gloas fork epoch reached! {GLOAS_ASCII_ART}"
    assert_current_fork(Fork.FULU)
    assert readiness in caplog.messages

    # With wait_for_next_slot mocked, the ticker would loop immediately.
    # The shutdown flag makes TaskManager close the next tick instead of scheduling it.
    chain.task_manager.shutdown_event.set()
    fork_slot = chain.compute_start_slot_at_epoch(chain.GLOAS_FORK_EPOCH)
    with mock.patch.object(chain, "wait_for_next_slot"):
        caplog.clear()
        clock.time.return_value = chain.get_timestamp_for_slot(chain.SLOTS_PER_EPOCH)
        await chain.on_new_slot()
        assert_current_fork(Fork.FULU)
        assert caplog.messages.count(readiness) == 1
        assert GLOAS_ASCII_ART not in caplog.text

        caplog.clear()
        clock.time.return_value = chain.get_timestamp_for_slot(fork_slot - 1)
        assert_current_fork(Fork.FULU)
        await chain.on_new_slot()
        assert readiness not in caplog.messages
        assert GLOAS_ASCII_ART not in caplog.text

        # The clock alone changes the fork; only the ticker announces it.
        clock.time.return_value = chain.get_timestamp_for_slot(fork_slot)
        assert_current_fork(Fork.GLOAS)
        assert GLOAS_ASCII_ART not in caplog.text
        await chain.on_new_slot()
        assert caplog.messages.count(transition) == 1
        assert readiness not in caplog.messages

        clock.time.return_value = chain.get_timestamp_for_slot(fork_slot + 1)
        await chain.on_new_slot()
        assert_current_fork(Fork.GLOAS)
        assert caplog.messages.count(transition) == 1


def test_fulu_is_earliest_supported_fork() -> None:
    spec, _ = get_network_spec(Network.MAINNET)
    genesis = get_genesis_for_network(Network.MAINNET)
    first_slot = int(spec.FULU_FORK_EPOCH) * int(spec.SLOTS_PER_EPOCH)

    with mock.patch.object(
        BeaconChain, "current_slot", new_callable=mock.PropertyMock
    ) as slot:
        slot.return_value = first_slot - 1
        with pytest.raises(NotImplementedError, match="Unsupported fork"):
            BeaconChain(spec, genesis, mock.Mock())

        slot.return_value = first_slot
        chain = BeaconChain(spec, genesis, mock.Mock())
        assert chain.current_fork is Fork.FULU
        assert (
            chain.get_fork(first_slot).previous_version
            == spec.ELECTRA_FORK_VERSION.to_obj()
        )
        with pytest.raises(NotImplementedError, match="Unsupported fork"):
            chain.get_fork(first_slot - 1)
