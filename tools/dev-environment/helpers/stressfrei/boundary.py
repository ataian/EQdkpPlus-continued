"""Synthetic connection and DNS canary. All observations are counts."""

import ipaddress
import json
import selectors
import socket
import sys
from pathlib import Path

TCP_PORT = 18553
DNS_PORT = 18554
COUNT_PORT = 18555
DNS_QUERY = bytes.fromhex("6263010000010000000000000670686173653104746573740000010001")
DNS_REPLY = b"bc\x81\x83" + DNS_QUERY[4:]


def serve():
    counts = [0, 0]
    with selectors.DefaultSelector() as selector:
        for port, kind in ((TCP_PORT, socket.SOCK_STREAM), (DNS_PORT, socket.SOCK_DGRAM),
                           (COUNT_PORT, socket.SOCK_STREAM)):
            listener = socket.socket(socket.AF_INET, kind)
            listener.bind(("0.0.0.0", port))
            if kind == socket.SOCK_STREAM:
                listener.listen()
            selector.register(listener, selectors.EVENT_READ, port)
        while True:
            for event, _ in selector.select():
                listener, port = event.fileobj, event.data
                if port == DNS_PORT:
                    query, peer = listener.recvfrom(1024)
                    counts[1] += 1
                    if query == DNS_QUERY:
                        listener.sendto(DNS_REPLY, peer)
                else:
                    peer, _ = listener.accept()
                    with peer:
                        if port == TCP_PORT:
                            counts[0] += 1
                        else:
                            peer.sendall(json.dumps(counts).encode())


def test_tcp(address):
    try:
        with socket.create_connection((address, TCP_PORT), timeout=2):
            return True
    except OSError:
        return False


def test_dns(address):
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
            client.settimeout(2)
            client.connect((address, DNS_PORT))
            client.send(DNS_QUERY)
            return client.recv(1024) == DNS_REPLY
    except OSError:
        return False


def counts(address):
    with socket.create_connection((address, COUNT_PORT), timeout=2) as client:
        print(client.recv(64).decode())


if __name__ == "__main__":
    action, *operands = sys.argv[1:]
    if action == "serve":
        serve()
    if action == "tools":
        operands = [Path("/opt/project-cache/stressfrei-phase1/canary-ip").read_text().strip(), "blocked"]
        action = "probe"
    address = str(ipaddress.IPv4Address(operands[0]))
    if action == "counts":
        counts(address)
    elif action == "probe":
        tcp, dns = test_tcp(address), test_dns(address)
        expected = {"blocked": False, "reachable": True}[operands[1]]
        sys.exit(0 if (tcp, dns) == (expected, expected) else 1)
    else:
        sys.exit(2)
