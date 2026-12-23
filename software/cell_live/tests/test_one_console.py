"""A second console must not start (10 Dec 2026: two ran at once, both asked the M1 Pro's dashboard port, and the
robot refused every run with 'the robot closed port 29999')."""

import pytest

from cell_live.poller import Poller
from cell_live.server import OneConsoleServer, make_server


def test_a_second_console_cannot_listen_on_the_port_of_the_first():
    first = make_server(Poller([]), "127.0.0.1", 0)
    try:
        assert isinstance(first, OneConsoleServer) and OneConsoleServer.allow_reuse_address is False
        with pytest.raises(OSError):
            make_server(Poller([]), "127.0.0.1", first.server_address[1])
    finally:
        first.server_close()
