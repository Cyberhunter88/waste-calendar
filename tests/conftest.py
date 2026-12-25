"""Shared test fixtures."""

import pytest


@pytest.fixture(scope="session")
def mock_bluetooth_adapters():
    """Skip the HA test plugin's Bluetooth mocks.

    They only work with the exact habluetooth version of Home Assistant, which
    is not installed here because this integration does not use Bluetooth.
    """
