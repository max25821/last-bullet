"""Shared game transport: versioned, length-prefixed JSON over TCP.

The host runs the only rules engine. Clients transmit controls and card slots.
Reader threads never mutate game objects; a bounded queue feeds the tick thread.
"""

from dataclasses import dataclass, field
import json
import queue
import socket
import struct
import threading
import time

from .engine import BOT_NAMES, MAX_BOTS, PLAYER_COUNT, Bot, Match
from .freeworld import FreeWorld
from .discovery import CITY_DISCOVERY_PORT, advertise_city
from . import VERSION

PORT = 47822
PROTOCOL = 7
MAX_FRAME = 262144


class RoomJoinError(ConnectionError):
    """A readable refusal from the host, distinct from socket failures."""


def encode(message):
    raw = json.dumps(message, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if not 0 < len(raw) <= MAX_FRAME:
        raise ValueError("Сообщение слишком большое")
    return struct.pack("!I", len(raw)) + raw


class Frames:
    """Handles fragmented headers, partial payloads and coalesced TCP packets."""

    def __init__(self):
        self.buffer = bytearray()

    def feed(self, chunk):
        self.buffer.extend(chunk)
        messages = []
        while len(self.buffer) >= 4:
            size = struct.unpack("!I", self.buffer[:4])[0]
            if not 0 < size <= MAX_FRAME:
                raise ValueError("Некорректный размер сообщения")
            if len(self.buffer) < size + 4:
                break
            raw = bytes(self.buffer[4:size + 4])
            del self.buffer[:size + 4]
            message = json.loads(raw)
            if not isinstance(message, dict):
                raise ValueError("Ожидалось JSON-сообщение")
            messages.append(message)
        return messages


def receive_one(sock):
    # Read exactly one frame. Reading arbitrary chunks here and throwing away
    # the temporary Frames buffer lost coalesced bytes from the next message.
    def exact(size):
        result = bytearray()
        while len(result) < size:
            chunk = sock.recv(size - len(result))
            if not chunk:
                raise ConnectionError("Соединение закрыто")
            result.extend(chunk)
        return bytes(result)
    header = exact(4)
    size = struct.unpack("!I", header)[0]
    if not 0 < size <= MAX_FRAME:
        raise ValueError("Некорректный размер сообщения")
    return Frames().feed(header + exact(size))[0]


def local_addresses():
    """Best-effort route detection; no internet request or data is sent."""
    addresses = []
    for target in ("192.0.2.1", "8.8.8.8"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.connect((target, 80))
                ip = sock.getsockname()[0]
                if ip not in addresses and not ip.startswith("127."):
                    addresses.append(ip)
        except OSError:
            pass
    try:
        for item in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = item[4][0]
            if ip not in addresses and not ip.startswith("127."):
                addresses.append(ip)
    except OSError:
        pass
    return addresses


@dataclass
class Peer:
    sock: socket.socket
    index: int
    name: str
    alive: bool = True
    last_seen: float = field(default_factory=time.monotonic)


class GameServer:
    def __init__(self, host="0.0.0.0", port=PORT, seed=None,bot_count=MAX_BOTS,*,city=False,discovery_port=CITY_DISCOVERY_PORT):
        self.host, self.port = host, port
        self.city=city
        self.discovery_port=discovery_port
        self.discovery_socket=None
        self.discovery_thread=None
        self.match = FreeWorld(seed,online=True) if city else Match(seed)
        self.bot_count=0 if city else max(0,min(MAX_BOTS,int(bot_count)))
        self.bots = [] if city else [Bot(i, seed) for i in range(PLAYER_COUNT)]
        self.inbox = queue.Queue(maxsize=1024)
        self.peers = {}
        self.stop_event = threading.Event()
        self.listener = None
        self.thread = None
        self.accept_thread = None
        self.error = ""
        if not city:self._population()

    def _population(self):
        self.bot_count=min(self.bot_count,self.match.capacity-len(self.peers))
        self.match.configure_population(set(self.peers),self.bot_count)

    def start(self):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((self.host, self.port))
            listener.listen(self.match.capacity + 1)
            listener.settimeout(.25)
        except OSError:
            listener.close()
            raise
        self.listener = listener
        self.port = listener.getsockname()[1]
        self.accept_thread = threading.Thread(target=self._accept, daemon=True, name="arena-accept")
        self.thread = threading.Thread(target=self._run, daemon=True, name="arena-server")
        self.thread.start()
        self.accept_thread.start()
        if self.city:self._start_discovery()
        return self

    def _start_discovery(self):
        sock=None
        try:
            sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
            sock.bind((self.host,self.discovery_port))
            sock.settimeout(.2)
        except OSError:
            # Direct connection is still available if discovery is blocked.
            if sock:sock.close()
            return
        self.discovery_socket=sock
        self.discovery_port=sock.getsockname()[1]
        self.discovery_thread=threading.Thread(target=advertise_city,
            args=(sock,self.stop_event,PROTOCOL,self.port,self._room_name),daemon=True,name='city-discovery')
        self.discovery_thread.start()

    def _room_name(self):
        host=self.peers.get(0)
        return host.name if host else 'Сетевой город'

    def _accept(self):
        while not self.stop_event.is_set():
            try:
                sock, _ = self.listener.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            # A silent connection must not block simulation or other handshakes.
            threading.Thread(target=self._handshake, args=(sock,), daemon=True).start()

    def _handshake(self, sock):
        try:
            sock.settimeout(3)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            hello = receive_one(sock)
            arena_capacity = hello.get("arena_capacity", 9)
            if hello.get("type") != "hello" or hello.get("protocol") != PROTOCOL or (
                    not self.city and (type(arena_capacity) is not int or arena_capacity < self.match.capacity)):
                sock.sendall(encode(dict(type="error", message=f"Разные версии игры. У хоста v{VERSION}; "
                                        "скачайте одинаковый новый архив и перезапустите игру на обоих ноутбуках.")))
                sock.close()
                return
            name = hello.get("name", "Игрок")
            name = name if isinstance(name, str) else "Игрок"
            name = "".join(c for c in name if c.isprintable()).strip()[:18] or "Игрок"
            if self.stop_event.is_set():
                sock.close()
                return
            self.inbox.put_nowait(("join", sock, name))
        except (OSError, ValueError, queue.Full):
            sock.close()

    def _read(self, peer):
        frames = Frames()
        try:
            while peer.alive and not self.stop_event.is_set():
                try:
                    chunk = peer.sock.recv(8192)
                except socket.timeout:
                    continue
                if not chunk:
                    break
                for message in frames.feed(chunk):
                    self.inbox.put_nowait(("message", peer, message))
        except (OSError, ValueError, queue.Full):
            pass
        finally:
            peer.alive = False

    @staticmethod
    def _send(peer, message):
        try:
            peer.sock.sendall(encode(message))
            return True
        except (OSError, ValueError):
            peer.alive = False
            return False

    def _join(self, sock, name):
        free = next((index for index in range(self.match.capacity) if index not in self.peers), None)
        if free is None or (not self.city and self.match.phase != "waiting"):
            message = f"Комната заполнена: все {self.match.capacity} мест заняты." if free is None else "Матч уже начался. Хосту нужно создать новую комнату и дождаться друзей до старта."
            try:
                sock.sendall(encode(dict(type="error", message=message)))
            except OSError:
                pass
            sock.close()
            return
        sock.settimeout(.15)
        peer = Peer(sock, free, name)
        self.peers[free] = peer
        if self.city:
            self.match.join(free,name)
        else:
            self.match.players[free].name = name
            self.match.players[free].bot = False
            self._population()
        if not self._send(peer, dict(type="welcome", you=free, protocol=PROTOCOL)):
            return
        threading.Thread(target=self._read, args=(peer,), daemon=True, name=f"arena-peer-{free}").start()

    def _message(self, peer, message):
        if not peer.alive:
            return
        peer.last_seen = time.monotonic()
        kind = message.get("type")
        if kind == "input":
            self.match.input(peer.index, message)
            actions = message.get("actions", [])
            if isinstance(actions, list):
                for action in actions[:8]:
                    if isinstance(action, dict):
                        self.match.action(peer.index, action.get("kind"), action.get("slot"),
                                          angle=action.get("angle"), expected=action.get("expected"),pitch=action.get('pitch'),container=action.get('container'),target=action.get('target'))
        elif kind == "ready" and not self.city:
            if peer.index == 0 and message.get("value") is True:
                self._population()
                for bot in self.bots:bot.reset_navigation()
                self.match.start()
        elif kind=='settings' and not self.city:
            count=message.get('bots')
            if peer.index==0 and self.match.phase in ('waiting','game_over') and type(count) is int and 0<=count<=MAX_BOTS:
                self.bot_count=min(count,self.match.capacity-len(self.peers))
                self._population()
        elif kind == "ping":
            stamp = message.get("stamp")
            if type(stamp) in (int, float) and -1e12<=stamp<=1e12:
                self._send(peer, dict(type="pong", stamp=stamp))

    def _leave(self,index,peer):
        peer.alive=False
        peer.sock.close()
        del self.peers[index]
        if self.city:
            self.match.leave(index)
            return
        player=self.match.players[index]
        player.bot=True
        player.name=f"Бот / {BOT_NAMES[index]}"
        player.controls={}
        if self.match.phase in ('waiting','game_over'):self._population()
        if self.match.phase=='playing':self.match.announce('Отключившегося игрока заменил бот')

    def _run(self):
        next_tick = time.monotonic()
        snapshot_tick = 0
        try:
            while not self.stop_event.is_set():
                for _ in range(128):
                    try:
                        kind, item, data = self.inbox.get_nowait()
                    except queue.Empty:
                        break
                    if kind == "join":
                        self._join(item, data)
                    elif kind == "message":
                        try:
                            self._message(item, data)
                        except (ValueError, OverflowError):
                            item.alive=False
                now = time.monotonic()
                for index, peer in list(self.peers.items()):
                    if not peer.alive or now - peer.last_seen > 6:
                        self._leave(index,peer)
                for bot in self.bots:
                    if self.match.players[bot.index].bot:
                        bot.step(self.match, 1 / 60)
                self.match.step(1 / 60)
                snapshot_tick += 1
                if snapshot_tick % 3 == 0:
                    for peer in list(self.peers.values()):
                        state = self.match.snapshot(peer.index)
                        state["connected"] = len(self.peers)
                        state['settings']=dict(bots=self.bot_count,bot_limit=min(self.match.capacity-1,self.match.capacity-len(self.peers)),capacity=self.match.capacity)
                        state['participants']=sum(p.active for p in self.match.players)
                        self._send(peer, state)
                next_tick += 1 / 60
                delay = next_tick - time.monotonic()
                if delay > 0:
                    self.stop_event.wait(delay)
                elif delay < -.2:
                    next_tick = time.monotonic()
        except Exception as exc:
            self.error = str(exc)
            for peer in list(self.peers.values()):
                self._send(peer, dict(type="error", message="Сервер остановился: " + str(exc)))
        finally:
            self.stop_event.set()
            for peer in list(self.peers.values()):
                peer.alive = False
                peer.sock.close()
            if self.listener:
                self.listener.close()
            if self.discovery_socket:
                self.discovery_socket.close()
            # Close connections accepted just before shutdown.
            while not self.inbox.empty():
                try:
                    kind, item, _ = self.inbox.get_nowait()
                    if kind == "join":
                        item.close()
                except queue.Empty:
                    break

    def close(self):
        self.stop_event.set()
        if self.listener:
            self.listener.close()
        if self.discovery_socket:
            self.discovery_socket.close()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(timeout=1)
        if self.accept_thread and self.accept_thread is not threading.current_thread():
            self.accept_thread.join(timeout=.4)
        if self.discovery_thread:
            self.discovery_thread.join(timeout=.4)


class Client:
    """Network I/O stays off the GUI thread; controls are coalesced at 30 Hz."""

    def __init__(self, host, port=PORT, name="Игрок"):
        self.host, self.port = host, port
        self.sock = socket.create_connection((host, port), timeout=3)
        try:
            self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.sock.sendall(encode(dict(type="hello", protocol=PROTOCOL, arena_capacity=PLAYER_COUNT, version=VERSION, name=name)))
            response = receive_one(self.sock)
            if response.get("type") != "welcome":
                raise RoomJoinError(response.get("message", "Не удалось войти в комнату"))
        except Exception:
            self.sock.close()
            raise
        self.you = response["you"]
        self.sock.settimeout(.01)
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.controls = dict(dx=0, dy=0, angle=0, fire=False)
        self.actions = queue.Queue(maxsize=64)
        self.messages = queue.Queue(maxsize=16)
        self.state = None
        self.error = ""
        self.ping = 0
        self.thread = threading.Thread(target=self._run, daemon=True, name="arena-client")
        self.thread.start()

    def input(self, dx=0, dy=0, angle=0, fire=False,pitch=0,sprint=False,aim=False,*,throttle=0,steer=0,brake=False):
        with self.lock:
            self.controls = dict(dx=dx,dy=dy,angle=angle,fire=fire,pitch=pitch,sprint=sprint,aim=aim,
                                 throttle=throttle,steer=steer,brake=brake)

    def action(self, kind, slot=0, angle=None, expected=None,pitch=None,container=None,target=None):
        try:
            action = dict(kind=kind, slot=slot)
            if angle is not None:
                action["angle"] = angle
            if expected is not None:
                action["expected"] = expected
            if pitch is not None:action['pitch']=pitch
            if container is not None:action['container']=container
            if target is not None:action['target']=target
            self.actions.put_nowait(action)
        except queue.Full:
            pass

    def ready(self, value=True):
        try:
            self.messages.put_nowait(dict(type="ready", value=value))
        except queue.Full:
            pass

    def configure_bots(self,count):
        try:self.messages.put_nowait(dict(type='settings',bots=count))
        except queue.Full:pass

    def snapshot(self):
        with self.lock:
            return self.state

    def _run(self):
        frames = Frames()
        next_send = next_ping = 0
        last_seen = time.monotonic()
        try:
            while not self.stop_event.is_set():
                now = time.monotonic()
                if now >= next_send:
                    with self.lock:
                        packet = dict(type="input", **self.controls)
                    actions = []
                    for _ in range(8):
                        try:
                            actions.append(self.actions.get_nowait())
                        except queue.Empty:
                            break
                    packet["actions"] = actions
                    self.sock.sendall(encode(packet))
                    while not self.messages.empty():
                        self.sock.sendall(encode(self.messages.get_nowait()))
                    next_send = now + 1 / 30
                if now >= next_ping:
                    self.sock.sendall(encode(dict(type="ping", stamp=now)))
                    next_ping = now + 1
                try:
                    chunk = self.sock.recv(16384)
                except socket.timeout:
                    chunk = None
                if chunk == b"":
                    raise ConnectionError("Соединение с хостом закрыто")
                if chunk:
                    last_seen = now
                    for message in frames.feed(chunk):
                        if message.get("type") == "state":
                            with self.lock:
                                self.state = message
                        elif message.get("type") == "pong":
                            self.ping = max(0, int((time.monotonic() - message["stamp"]) * 1000))
                        elif message.get("type") == "error":
                            raise ConnectionError(message.get("message", "Ошибка сервера"))
                if now - last_seen > 6:
                    raise ConnectionError("Хост не отвечает. Проверьте Wi-Fi и брандмауэр.")
        except (OSError, ValueError, ConnectionError) as exc:
            if not self.stop_event.is_set():
                self.error = str(exc) or "Соединение потеряно"
        finally:
            self.stop_event.set()
            self.sock.close()

    def close(self):
        self.stop_event.set()
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.thread.join(timeout=.5)
        self.sock.close()


def check_connection(host, port=PORT):
    """A separate command-line probe, compatible with an occupied game room."""
    with socket.create_connection((host, port), timeout=3):
        return True
