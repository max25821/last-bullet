"""Launch the game, a headless host, or the LAN connection probe."""

import argparse
import sys

from arena.engine import MAX_BOTS
from arena.network import GameServer, PORT, check_connection, local_addresses


def main():
    parser = argparse.ArgumentParser(description="Последняя карта 3D — дуэли 1 на 1, случайные карты, настройка ботов")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--practice", action="store_true", help="Сразу открыть тренировку с выбранным числом ботов")
    mode.add_argument("--host", action="store_true", help="Сразу создать LAN-комнату")
    mode.add_argument("--join", metavar="IP", help="Подключиться к комнате")
    mode.add_argument("--check", metavar="IP", help="Проверить доступность хоста без входа в матч")
    mode.add_argument("--server", action="store_true", help="Сервер без графического окна")
    mode.add_argument('--freeworld',action='store_true',help='Свободный мир с мирными NPC')
    mode.add_argument('--city-host',action='store_true',help='Открыть сетевой город')
    mode.add_argument('--city-server',action='store_true',help='Сервер сетевого города без графического окна')
    parser.add_argument("--port", type=int, default=PORT, help="Порт для серверов без окна и --check")
    parser.add_argument("--name", default="Игрок", help="Имя игрока")
    parser.add_argument('--bots',type=int,choices=range(MAX_BOTS+1),default=MAX_BOTS,help=f'Число ботов от 0 до {MAX_BOTS}')
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Порт должен быть от 1 до 65535")
    if args.check:
        try:
            check_connection(args.check, args.port)
            print("Хост доступен. Можно подключаться из меню игры.")
            return 0
        except OSError as exc:
            print(f"Нет соединения: {exc}\nПроверьте IP, общий Wi-Fi и брандмауэр.")
            return 1
    if args.server or args.city_server:
        try:
            server = GameServer(port=args.port,bot_count=args.bots,city=args.city_server).start()
        except OSError as exc:
            print(f"Не удалось открыть сервер: {exc}")
            return 1
        print(f"Комната: {', '.join(local_addresses()) or '127.0.0.1'}:{server.port}")
        print("Город открыт для подключения." if args.city_server else "Первый подключившийся игрок запускает матч.")
        print("Ctrl+C — остановить сервер.")
        try:
            while not server.stop_event.wait(.5):
                pass
        except KeyboardInterrupt:
            pass
        finally:
            server.close()
        return 1 if server.error else 0
    try:
        from arena.shooter3d import Shooter3D as App
    except ModuleNotFoundError as exc:
        if exc.name in ("pygame", "panda3d", "direct"):
            print("Запусти python3 bootstrap.py (Windows: py bootstrap.py), чтобы установить Pygame.")
            return 1
        raise
    app = App()
    interface = app.hud
    interface.name = args.name[:18]
    interface.bot_count=args.bots
    if args.freeworld:app.start_freeworld()
    if args.city_host:app.connect('city_host')
    if args.practice or args.host or args.join:
        if args.join:
            interface.address = args.join
        app.connect("practice" if args.practice else ("join" if args.join else "host"))
    app.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
