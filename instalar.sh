#!/bin/sh
# Instala (ou, com --remover, desinstala) o jblq610. Usa sudo só para copiar
# dois arquivos e recarregar o udev.
set -eu
cd "$(dirname "$0")"
BIN=/usr/local/bin/jblq610
REGRA=/etc/udev/rules.d/70-jbl-quantum610.rules

if [ "$(id -u)" -eq 0 ]; then SUDO=; else SUDO=sudo; fi

if [ "${1:-}" = "--remover" ]; then
    $SUDO rm -f "$BIN" "$REGRA"
    $SUDO udevadm control --reload
    echo "Removido. Se usava o EQ, apague ~/.config/pipewire/filter-chain.conf.d/jblq610-eq.conf"
    exit 0
fi

command -v python3 >/dev/null || { echo "Instale o python3 antes." >&2; exit 1; }
$SUDO install -Dm755 jblq610 "$BIN"
$SUDO install -Dm644 udev/70-jbl-quantum610.rules "$REGRA"
$SUDO udevadm control --reload
$SUDO udevadm trigger --action=add --subsystem-match=hidraw
echo "Instalado. Desconecte e reconecte o dongle e rode: jblq610 status"
