"""Shared test setup: every test runs offline (05_test_method.md).

Any attempt to open a network connection fails the test, so "pytest -q passes
offline, with no network calls" is enforced, not assumed.
"""
from __future__ import annotations

import socket

import pytest


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def guard(*args, **kwargs):
        raise RuntimeError("network call attempted during tests")

    monkeypatch.setattr(socket.socket, "connect", guard)
    monkeypatch.setattr(socket, "create_connection", guard)
