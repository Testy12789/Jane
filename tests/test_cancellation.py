from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from io import BytesIO
from socket import socketpair
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

from jane.core.cancellation import Cancellation, Cancelled, current, watching
from jane.core.pages import fetch
from jane.llm.manager import local_chat


class CancellationTest(TestCase):
    def test_idle_socket_shutdown_interrupts_read_before_first_token(self):
        stop, ready = Cancellation(), Event()
        src, dest = socketpair()
        src.settimeout(4)

        def wait_for_response():
            with watching(src, stop), src.makefile("rb") as reader:
                ready.set()
                try:
                    return reader.read(1)
                except OSError:
                    if not stop.is_set():
                        raise
                    return b""

        with closing(src), closing(dest), ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(wait_for_response)
            self.assertTrue(ready.wait(1))
            stop.set()
            self.assertEqual(future.result(timeout=1), b"")
            self.assertTrue(stop.is_set())

    def test_cancel_before_request_or_after_socket_released(self):
        client, stop = Mock(), Cancellation()
        with watching(client, stop):
            pass
        stop.set()
        stop.set()
        client.shutdown.assert_not_called()
        with patch("jane.llm.manager.HTTPConnection") as factory:
            self.assertIsNone(local_chat("ollama/test", [], cancelled=stop))
            factory.return_value.request.assert_not_called()
        token = current.set(stop)
        try:
            with patch("jane.core.pages.PublicHTTPS") as https, self.assertRaises(Cancelled):
                fetch("https://example.org")
            https.assert_not_called()
        finally:
            current.reset(token)

    def test_broken_packet_does_not_save_partial_answer(self):
        for packet in [b"{}", b'{"message":null}', b'{"message":{"content":[]}}', b"x", b"\xff"]:
            with self.subTest(packet=packet), patch("jane.llm.manager.HTTPConnection") as connection:
                response = BytesIO(packet)
                response.status = 200
                connection.return_value.getresponse.return_value = response
                with self.assertRaises(ValueError):
                    local_chat("ollama/test", [], emit=Mock())
                self.assertTrue(response.closed)

    def test_final_token_can_still_be_cancelled(self):
        stop = Cancellation()
        response = BytesIO(b'{"message":{"content":"ok"},"done":true}\n')
        response.status = 200
        with patch("jane.llm.manager.HTTPConnection") as factory:
            conn = factory.return_value
            conn.getresponse.return_value = response
            self.assertIsNone(local_chat("ollama/test", [], emit=lambda _: stop.set(), cancelled=stop))
            conn.sock.shutdown.assert_called_once()
            conn.close.assert_called_once()
