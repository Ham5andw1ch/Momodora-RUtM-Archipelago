import socket
import unittest
from unittest.mock import patch

import toasts


class ToastTests(unittest.TestCase):
    def test_loopback_message_is_single_line_and_bounded(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver:
            receiver.bind(("127.0.0.1", 0))
            receiver.settimeout(1.0)
            with patch.object(toasts, "PORT", receiver.getsockname()[1]):
                toasts.send_toast("Received\n" + "x" * 300)
            packet, source = receiver.recvfrom(256)
        self.assertEqual(source[0], "127.0.0.1")
        self.assertTrue(packet.startswith(b"MOMO1 Received "))
        self.assertTrue(packet.endswith(b"..."))
        self.assertLessEqual(len(packet), 256)
