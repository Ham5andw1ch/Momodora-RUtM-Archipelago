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

    def test_colored_packet_preserves_boundaries_and_truncates_safely(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver:
            receiver.bind(("127.0.0.1", 0))
            receiver.settimeout(1.0)
            with patch.object(toasts, "PORT", receiver.getsockname()[1]):
                toasts.send_toast("Sent ", ("Key\x1f", "plum"), (" to ", None), ("x" * 300, "yellow"))
                toasts.send_toast("Found ", ("x" * 219, "cyan"), (" to ", None), ("Player", "yellow"))
            packet, _ = receiver.recvfrom(256)
            boundary_packet, _ = receiver.recvfrom(256)
        self.assertTrue(packet.startswith(b"MOMO2 Sent \x1fAF99EFKey?\x1fFFF4DD to \x1fFAFAD2"))
        self.assertTrue(packet.endswith(b"..."))
        self.assertEqual(len(packet), len(toasts.COLOR_PREFIX) + toasts.MAX_PAYLOAD)
        self.assertEqual(boundary_packet, b"MOMO2 Found \x1f00EEEE" + b"x" * 219 + b"...")
