"""Which port, and who holds it? Small real servers on ports the system hands out; never the console's own
port, and nothing but a GET is sent."""

import http.client
import socket
import urllib.error

import pytest

from cell_desktop import ports
from cell_desktop.tests.fakes import answering_server

URL = "http://127.0.0.1:8765/api/run"


def closed(server):
    server.shutdown()
    server.server_close()


def raising(error):
    def get(url, timeout_s):
        raise error
    return get


def choice_for(answers, free=(False, False), pick=lambda host: 50123):
    """choose_port with stand-ins: is the port free at each try, and what the holder answers at each try."""
    free_answers, asked = list(free), []

    def holder(port):
        asked.append(port)
        return answers[len(asked) - 1]

    choice = ports.choose_port("127.0.0.1", 8765, is_free=lambda host, port: free_answers.pop(0), holder=holder, pick_free=pick)
    return choice, asked


def test_the_configured_port_is_used_when_it_is_free():
    choice, asked = choice_for([], free=[True])
    assert choice == ports.PortChoice(8765, ports.CONFIGURED, 8765)
    assert choice.may_start and asked == []  # nobody is asked anything when the port is free


def test_a_console_on_the_port_means_no_start_at_all():
    choice, asked = choice_for([ports.CONSOLE], pick=lambda host: pytest.fail("no port is picked"))
    assert choice.port is None and not choice.may_start and choice.reason == ports.OTHER_CONSOLE
    words = choice.words()
    assert "already running" in words and "8765" in words and "Only one console may run" in words
    assert "both talk to the robots" in words and asked == [8765]


def test_another_program_on_the_port_moves_the_console_to_a_free_one():
    choice, asked = choice_for([ports.NOT_A_CONSOLE])
    assert choice == ports.PortChoice(50123, ports.MOVED, 8765)
    assert choice.may_start and "50123" in choice.words() and asked == [8765]


def test_a_program_that_does_not_answer_is_asked_twice_and_then_nothing_starts():
    """It may be a console that is busy or hangs: a second backend beside it is the two-consoles case."""
    choice, asked = choice_for([ports.SILENT, ports.SILENT], pick=lambda host: pytest.fail("no port is picked"))
    assert choice == ports.PortChoice(None, ports.NO_ANSWER, 8765) and not choice.may_start
    assert asked == [8765, 8765]
    words = choice.words()
    assert words.startswith("Port 8765 is held by a program that does not answer.")
    assert "(CrossPoint or python -m cell_live), stop it first" in words
    assert "CrossPoint did not start, so that two consoles never talk to the robots at the same time." in words


@pytest.mark.parametrize("second, reason", [(ports.CONSOLE, ports.OTHER_CONSOLE), (ports.NOT_A_CONSOLE, ports.MOVED)])
def test_the_second_answer_counts_when_the_first_try_got_none(second, reason):
    choice, asked = choice_for([ports.SILENT, second])
    assert choice.reason == reason and len(asked) == 2


def test_a_port_that_became_free_between_the_two_tries_is_used():
    choice, asked = choice_for([ports.SILENT], free=[False, True])
    assert choice == ports.PortChoice(8765, ports.CONFIGURED, 8765) and len(asked) == 1


@pytest.mark.parametrize("error", [
    TimeoutError("timed out"), socket.timeout("timed out"), urllib.error.URLError(TimeoutError("timed out")),
    urllib.error.URLError(socket.timeout("timed out")), urllib.error.URLError("timed out")])
def test_no_answer_within_the_time_limit_is_silence(error):
    assert ports.who_holds(8765, get=raising(error)) == ports.SILENT
    assert ports.is_console(8765, get=raising(error)) is False


@pytest.mark.parametrize("error", [
    urllib.error.HTTPError(URL, 404, "Not Found", None, None), urllib.error.HTTPError(URL, 500, "Server Error", None, None),
    ConnectionResetError(10054, "reset"), ConnectionRefusedError(10061, "refused"),
    urllib.error.URLError(ConnectionRefusedError(10061, "refused")), http.client.BadStatusLine("SSH-2.0-OpenSSH"),
    http.client.RemoteDisconnected("closed without a reply"), OSError("something else")])
def test_a_definite_other_answer_is_not_a_console(error):
    assert ports.who_holds(8765, get=raising(error)) == ports.NOT_A_CONSOLE


@pytest.mark.parametrize("body, holder", [
    (b'{"state": "IDLE", "last_arm": null, "progress": null}', ports.CONSOLE),
    (b'{"state": "PAUSED"}', ports.CONSOLE),
    (b'{"error": "unknown path /api/run"}', ports.NOT_A_CONSOLE),  # JSON, but no state
    (b'["state"]', ports.NOT_A_CONSOLE),  # not an object
    (b"<!doctype html><title>something else</title>", ports.NOT_A_CONSOLE),
    (b"\xff\xfe not text", ports.NOT_A_CONSOLE)])
def test_the_answer_decides(body, holder):
    asked = []

    def get(url, timeout_s):
        asked.append((url, timeout_s))
        return body

    assert ports.who_holds(8765, timeout_s=1.5, get=get) == holder
    assert asked == [(URL, 1.5)]  # one GET to the run route of this PC, nothing else


def test_a_real_console_answer_and_real_other_answers():
    console = answering_server(b'{"state": "IDLE"}')
    page = answering_server(b"<html>hello</html>", "text/html")
    refusal = answering_server(b'{"state": "IDLE"}', status=404)
    try:
        assert ports.who_holds(console.server_address[1]) == ports.CONSOLE
        assert ports.is_console(console.server_address[1]) is True
        assert ports.who_holds(page.server_address[1]) == ports.NOT_A_CONSOLE
        assert ports.who_holds(refusal.server_address[1]) == ports.NOT_A_CONSOLE  # an error status is a definite answer
    finally:
        for server in (console, page, refusal):
            closed(server)


def test_a_real_program_that_accepts_and_never_answers_is_silence():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as silent:
        silent.bind(("127.0.0.1", 0))
        silent.listen(1)
        port = silent.getsockname()[1]
        assert ports.who_holds(port, timeout_s=0.3) == ports.SILENT
        choice = ports.choose_port("127.0.0.1", port, holder=lambda asked: ports.who_holds(asked, timeout_s=0.2))
        assert choice == ports.PortChoice(None, ports.NO_ANSWER, port)


def test_a_real_program_that_speaks_no_http_is_not_a_console():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as other:
        other.bind(("127.0.0.1", 0))
        other.listen(1)
        import threading

        def greet():
            connection, _ = other.accept()
            connection.recv(1024)
            connection.sendall(b"SSH-2.0-something\r\n")
            connection.close()

        threading.Thread(target=greet, daemon=True).start()
        assert ports.who_holds(other.getsockname()[1], timeout_s=2.0) == ports.NOT_A_CONSOLE


def test_a_port_another_program_listens_on_is_not_free_and_is_free_again_after():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as holder:
        holder.bind(("127.0.0.1", 0))
        holder.listen(1)
        port = holder.getsockname()[1]
        assert ports.port_is_free("127.0.0.1", port) is False
    assert ports.port_is_free("127.0.0.1", port) is True


def test_a_free_port_is_one_that_can_be_bound():
    port = ports.free_port()
    assert 1024 < port < 65536 and ports.port_is_free("127.0.0.1", port)


def test_the_time_limit_is_longer_than_windows_takes_to_refuse_a_connection():
    assert ports.CONSOLE_ANSWER_TIMEOUT_S >= 2.5 and ports.ASK_TRIES == 2


def test_the_whole_choice_against_real_sockets():
    console = answering_server(b'{"state": "IDLE"}')
    other = answering_server(b"hello", "text/plain")
    try:
        console_port, other_port = console.server_address[1], other.server_address[1]
        assert ports.choose_port("127.0.0.1", console_port).reason == ports.OTHER_CONSOLE
        moved = ports.choose_port("127.0.0.1", other_port)
        assert moved.reason == ports.MOVED and moved.port not in (console_port, other_port)
        assert ports.port_is_free("127.0.0.1", moved.port)
    finally:
        closed(console)
        closed(other)
    assert ports.choose_port("127.0.0.1", other_port) == ports.PortChoice(other_port, ports.CONFIGURED, other_port)
