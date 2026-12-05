"""One-way notifications to the game's localhost overlay."""
import socket

PORT = 43808
PREFIX = b"MOMO1 "
MAX_PAYLOAD = 240


def send_toast(message):
    text = " ".join(message.split()).encode("ascii", errors="replace")
    if not text:
        return
    if len(text) > MAX_PAYLOAD:
        text = text[:MAX_PAYLOAD - 3] + b"..."

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
        connection.sendto(PREFIX + text, ("127.0.0.1", PORT))
