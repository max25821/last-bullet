"""Launch the game, a headless host, or the LAN connection probe."""

import argparse
import sys

from arena.network import GameServer, PORT, check_connection, local_addresses


def main():
    parser = argparse.ArgumentParser(description="Последняя карта — карточный battle royale, до восьми ботов")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--practice", action="store_true", help="Сразу открыть тренировку с восемью ботами")
    mode.add_argument("--host", action="store_true", help="Сразу создать LAN-комнату")
    mode.add_argument("--join", metavar="IP", help="Подключиться к комнате")
    mode.add_argument("--check", metavar="IP", help="Проверить доступность хоста без входа в матч")
    mode.add_argument("--server", action="store_true", help="Сервер без графического окна")
    parser.add_argument("--port", type=int, default=PORT, help="Порт для --server и --check")
    parser.add_argument("--name", default="Игрок", help="Имя игрока")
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
    if args.server:
        try:
            server = GameServer(port=args.port).start()
        except OSError as exc:
            print(f"Не удалось открыть сервер: {exc}")
            return 1
        print(f"Комната: {', '.join(local_addresses()) or '127.0.0.1'}:{server.port}")
        print("Первый подключившийся игрок запускает матч. Ctrl+C — остановить сервер.")
        try:
            while not server.stop_event.wait(.5):
                pass
        except KeyboardInterrupt:
            pass
        finally:
            server.close()
        return 1 if server.error else 0
    try:
        from arena.ui import App
    except ModuleNotFoundError as exc:
        if exc.name == "pygame":
            print("Запусти python3 bootstrap.py (Windows: py bootstrap.py), чтобы установить Pygame.")
            return 1
        raise
    app = App()
    app.name = args.name[:18]
    if args.practice or args.host or args.join:
        if args.join:
            app.address = args.join
        app.connect("practice" if args.practice else ("join" if args.join else "host"))
    app.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
