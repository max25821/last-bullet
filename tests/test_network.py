import socket
import struct
import time
import threading
import unittest
from unittest.mock import patch

from arena.blackjack import Blackjack
from arena.discovery import CityRoom, discover_cities
from arena.freeworld import DEALER
from arena.network import Client, Frames, GameServer, PROTOCOL, check_connection, encode, receive_one
from arena.engine import PLAYER_COUNT


def until(predicate, timeout=4):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(.02)
    raise AssertionError("Timed out waiting for network state")


class CityNetworkTests(unittest.TestCase):
    def test_late_join_private_blackjack_pvp_respawn_and_slot_reuse(self):
        class CityFixture(GameServer):
            def _join(self,sock,name):
                super()._join(sock,name)
                peer=next((peer for peer in self.peers.values() if peer.sock is sock),None)
                if peer:
                    player=self.match.players[peer.index]
                    player.x=DEALER[0]+(-100 if peer.index==0 else 400)
                    player.y=DEALER[1]

        def winning_hand(rng,turn):
            game=Blackjack(rng,turn)
            game.hand,game.dealer,game.result=['K','9'],['K','7'],None
            return game

        server=CityFixture(host='127.0.0.1',port=0,seed=5,city=True,discovery_port=0).start()
        self.addCleanup(server.close)

        def join(name):
            client=Client('127.0.0.1',server.port,name)
            self.addCleanup(client.close)
            until(client.snapshot)
            return client

        host=join('Хост')
        self.assertEqual(host.snapshot()['phase'],'playing')
        self.assertEqual(discover_cities(PROTOCOL,server.discovery_port,timeout=.4),
                         [CityRoom('127.0.0.1',server.port,'Хост')])
        guest=join('Гость')
        self.assertEqual(guest.snapshot()['mode'],'freeworld')
        with patch('arena.freeworld.Blackjack',side_effect=winning_hand):
            host.action('interact')
            game=until(lambda:host.snapshot()['blackjack'])
            self.assertEqual(game['dealer'],['K',None])
            self.assertIsNone(guest.snapshot()['blackjack'])
            self.assertFalse(guest.snapshot()['players'][0]['armed'])
            host.action('blackjack_stand',expected=game['turn'])
            until(lambda:host.snapshot()['players'][0]['armed'])
            self.assertEqual(host.snapshot()['blackjack']['result'],'win')
        host.action('blackjack_close')
        until(lambda:host.snapshot()['blackjack'] is None)
        host.action('city_shoot',angle=0,pitch=0)
        until(lambda:guest.snapshot()['players'][1]['health']==66)
        host.input(angle=0,pitch=0,fire=True)
        until(lambda:guest.snapshot()['players'][1]['health']==0)
        host.input(fire=False)
        self.assertGreater(guest.snapshot()['respawn'],0)
        until(lambda:guest.snapshot()['players'][1]['health']==100,timeout=5)
        shots=[event for event in guest.snapshot()['events'] if event['kind']=='shot' and event['owner']==host.you]
        self.assertEqual(len(shots),3)
        self.assertTrue(all(b['time']-a['time']>=.449 for a,b in zip(shots,shots[1:])))
        host.close()
        until(lambda:not guest.snapshot()['players'][0]['active'])
        replacement=join('Новый')
        self.assertEqual(replacement.you,0)
        self.assertFalse(replacement.snapshot()['players'][0]['armed'])
        self.assertFalse(server.error)


class FramingTests(unittest.TestCase):
    def test_fragmented_and_combined_packets(self):
        messages = [dict(type="hello", name="Макс"), dict(type="input", dx=1)]
        packet = b"".join(map(encode, messages))
        for chunk_size in (1, 3, 7, len(packet)):
            frames, result = Frames(), []
            for i in range(0, len(packet), chunk_size):
                result.extend(frames.feed(packet[i:i + chunk_size]))
            self.assertEqual(result, messages)

    def test_oversize_and_invalid_json_are_rejected(self):
        with self.assertRaises(ValueError):
            Frames().feed(struct.pack("!I", 999999))
        with self.assertRaises(ValueError):
            Frames().feed(struct.pack("!I", 1) + b"{")


class NetworkTests(unittest.TestCase):
    def setUp(self):
        self.server = GameServer(host="127.0.0.1", port=0, seed=42).start()
        self.clients = []

    def tearDown(self):
        for client in self.clients:
            client.close()
        self.server.close()
        self.assertFalse(self.server.thread.is_alive())
        self.assertFalse(self.server.error)

    def connect(self, name):
        client = Client("127.0.0.1", self.server.port, name)
        self.clients.append(client)
        until(client.snapshot)
        return client

    def test_lan_container_transfer_is_authoritative(self):
        host=self.connect('Хост');host.configure_bots(0)
        until(lambda:host.snapshot()['settings']['bots']==0);host.ready()
        state=until(lambda:host.snapshot() if host.snapshot()['phase']=='playing' else None,timeout=5)
        self.assertEqual(state['world_size'],[16400,10800])
        box=next(c for c in state['chests'] if 'cards' in c and c['cards'])
        card=dict(box['cards'][0]);before=state['players'][0]['hand_count']
        host.action('take',box['id'],expected=card['id'])
        state=until(lambda:host.snapshot() if host.snapshot()['players'][0]['hand_count']==before+1 else None)
        slot=next(i for i,c in enumerate(state['players'][0]['hand']) if c['id']==card['id'])
        self.assertEqual(state['players'][0]['hand'][slot],card)
        host.action('take',box['id'],expected=card['id'])
        host.action('store',slot,expected=card['id'],container=box['id'])
        state=until(lambda:host.snapshot() if host.snapshot()['players'][0]['hand_count']==before else None)
        self.assertTrue(any(c['id']==card['id'] for b in state['chests'] if b['id']==box['id'] for c in b.get('cards',[])))

    def test_thirteen_clients_and_fourteenth_is_rejected(self):
        for i in range(PLAYER_COUNT):
            self.assertEqual(self.connect(f"Игрок {i}").you, i)
        until(lambda: self.clients[0].snapshot()["connected"] == PLAYER_COUNT)
        self.assertTrue(all(not p["bot"] for p in self.clients[0].snapshot()["players"]))
        with self.assertRaises(ConnectionError):
            Client("127.0.0.1", self.server.port, "Лишний")
        for i, client in enumerate(self.clients):
            for player in client.snapshot()["players"]:
                self.assertEqual("hand" in player, player["index"] == i)

    def test_host_starts_match_and_disconnected_guest_becomes_bot(self):
        host, guest = self.connect("Макс"), self.connect("Друг")
        guest.ready()
        time.sleep(.1)
        self.assertEqual(host.snapshot()["phase"], "waiting")
        host.ready()
        until(lambda: host.snapshot()["phase"] == "playing", timeout=5)
        before = host.snapshot()["players"][0]["x"]
        host.input(dx=1)
        until(lambda: host.snapshot()["players"][0]["x"] > before + 10)
        guest.close()
        state = until(lambda: host.snapshot() if host.snapshot()["players"][1]["bot"] else None)
        self.assertEqual(state["phase"], "playing")
        self.assertEqual(len(state["players"]), PLAYER_COUNT)
        self.assertEqual(state["connected"], 1)

    def test_protocol_mismatch_and_connection_probe(self):
        self.assertTrue(check_connection("127.0.0.1", self.server.port))
        with socket.create_connection(("127.0.0.1", self.server.port), timeout=2) as sock:
            sock.sendall(encode(dict(type="hello", protocol=PROTOCOL + 1)))
            self.assertEqual(receive_one(sock)["type"], "error")
        self.assertEqual(self.connect("Хост").you, 0)

    def test_host_bot_settings_are_shared_and_guests_cannot_change_them(self):
        host,guest=self.connect('Хост'),self.connect('Друг')
        host.configure_bots(3)
        until(lambda:guest.snapshot()['settings']['bots']==3)
        self.assertEqual(guest.snapshot()['participants'],5)
        guest.configure_bots(0)
        time.sleep(.12)
        self.assertEqual(host.snapshot()['settings']['bots'],3)
        host.configure_bots(12)
        until(lambda:host.snapshot()['settings']['bots']==11)
        self.assertEqual(host.snapshot()['participants'],13)
        host.configure_bots(0)
        until(lambda:host.snapshot()['participants']==2)
        host.ready()
        until(lambda:host.snapshot()['phase']=='playing',timeout=5)
        self.assertFalse(host.snapshot()['sandbox'])
        self.assertEqual(sum(p['alive'] for p in host.snapshot()['players']),2)
        host.configure_bots(6)
        time.sleep(.12)
        self.assertEqual(guest.snapshot()['settings']['bots'],0)

    def test_zero_bots_single_client_practice_does_not_finish_on_start(self):
        host=self.connect('Соло')
        host.configure_bots(0)
        until(lambda:host.snapshot()['settings']['bots']==0)
        host.ready()
        until(lambda:host.snapshot()['phase']=='playing',timeout=5)
        time.sleep(.1)
        state=host.snapshot()
        self.assertEqual(state['phase'],'playing')
        self.assertTrue(state['sandbox'])
        self.assertEqual(sum(p['active'] for p in state['players']),1)

    def test_handshake_preserves_large_coalesced_first_state(self):
        # A hotspot can deliver the small welcome and part of the first state
        # together. Consuming 4096 bytes for the welcome used to lose that state
        # prefix, leaving the client's stream parser in the middle of JSON.
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(('127.0.0.1', 0))
        listener.listen(1)
        stop = threading.Event()
        errors = []
        def serve():
            try:
                with listener:
                    sock, _ = listener.accept()
                    with sock:
                        sock.settimeout(2)
                        receive_one(sock)
                        sock.sendall(encode(dict(type='welcome', you=0, protocol=PROTOCOL))
                                     + encode(dict(type='state', phase='waiting', payload='x'*20000)))
                        # Drain client inputs until teardown to avoid TCP resets.
                        while not stop.is_set():
                            try:
                                if not sock.recv(4096):
                                    break
                            except socket.timeout:
                                pass
            except OSError as exc:
                if not stop.is_set():
                    errors.append(exc)
        worker = threading.Thread(target=serve, daemon=True)
        worker.start()
        client = None
        try:
            client = Client('127.0.0.1', listener.getsockname()[1], 'Тест')
            state = until(lambda: client.snapshot() or (dict(error=client.error) if client.error else None))
            self.assertNotIn('error', state, state)
            self.assertEqual(len(state['payload']), 20000)
        finally:
            stop.set()
            if client:
                client.close()
            worker.join(timeout=2)
            listener.close()
        self.assertFalse(errors)

    def test_host_closing_reports_disconnect_to_guest(self):
        guest = self.connect("Игрок")
        self.server.close()
        until(lambda: guest.error)
        self.assertIn("закрыто", guest.error)


if __name__ == "__main__":
    unittest.main()
