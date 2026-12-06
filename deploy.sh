#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

if ! git rev-parse --verify --quiet '@{upstream}' >/dev/null; then
    printf 'У текущей ветки нет удалённой ветки для обновления.\n' >&2
    exit 1
fi

docker compose config --quiet
previous_container=$(docker compose ps --status running --quiet bot)

restore_container() {
    local status=$?
    if (( status != 0 )) && [[ -n "$previous_container" ]]; then
        printf 'Обновление прервано. Запускаю прежний контейнер.\n' >&2
        docker start "$previous_container" >/dev/null || true
    fi
    return "$status"
}

trap restore_container EXIT
docker compose stop bot
git pull --ff-only
docker compose build bot
trap - EXIT

docker compose up -d --no-build bot
