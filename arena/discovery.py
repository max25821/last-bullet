"""Find city rooms on the local network without typing a host address."""

from dataclasses import dataclass
import secrets
import socket
import struct
import time


CITY_DISCOVERY_PORT = 47823
QUERY = b'last-bullet-city?'
REPLY = b'last-bullet-city!'
TOKEN_SIZE = 8
DETAILS = struct.Struct('!HH')


@dataclass(frozen=True)
class CityRoom:
    host: str
    port: int
    name: str

    @property
    def address(self):
        return f'{self.host}:{self.port}'


def advertise_city(sock, stop_event, protocol, port, room_name):
    identity = secrets.token_bytes(TOKEN_SIZE)
    while not stop_event.is_set():
        try:
            query, source = sock.recvfrom(128)
        except socket.timeout:
            continue
        except OSError:
            break
        if not query.startswith(QUERY) or len(query) != len(QUERY) + TOKEN_SIZE:
            continue
        nonce = query[len(QUERY):]
        reply = REPLY + nonce + identity + DETAILS.pack(protocol, port)
        try:
            sock.sendto(reply + room_name().encode('utf-8'), source)
        except OSError:
            if stop_event.is_set():
                break


def discover_cities(protocol, port=CITY_DISCOVERY_PORT, timeout=1.2):
    nonce = secrets.token_bytes(TOKEN_SIZE)
    header = REPLY + nonce
    rooms = {}
    deadline = time.monotonic() + timeout
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(.18)
        next_probe = 0
        while time.monotonic() < deadline:
            now = time.monotonic()
            if now >= next_probe:
                for host in ('255.255.255.255', '127.0.0.1'):
                    try:
                        sock.sendto(QUERY + nonce, (host, port))
                    except OSError:
                        continue
                next_probe = now + .35
            try:
                packet, source = sock.recvfrom(256)
            except (socket.timeout, ConnectionResetError):
                continue
            if not packet.startswith(header) or len(packet) < len(header) + TOKEN_SIZE + DETAILS.size:
                continue
            identity = packet[len(header):len(header) + TOKEN_SIZE]
            details_at = len(header) + TOKEN_SIZE
            version, room_port = DETAILS.unpack_from(packet, details_at)
            if version != protocol or not room_port:
                continue
            if identity in rooms and rooms[identity].host == '127.0.0.1':
                continue
            name = packet[details_at + DETAILS.size:].decode('utf-8', errors='replace')
            name = ''.join(char for char in name if char.isprintable())[:18] or 'Сетевой город'
            rooms[identity] = CityRoom(source[0], room_port, name)
    return sorted(rooms.values(), key=lambda room: (room.name.casefold(), room.address))
