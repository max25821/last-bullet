#!/bin/sh
cd "$(dirname "$0")" || exit 1
python3 bootstrap.py
game_status=$?
if [ "$game_status" -ne 0 ]; then
    printf '\nНажми Enter, чтобы закрыть окно…'
    read game_answer
fi
exit "$game_status"
