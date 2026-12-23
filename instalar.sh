#!/bin/sh
# Instala (ou, com --remover, desinstala) em /usr/local. No Ubuntu, prefira o .deb.
# Usa sudo só para copiar os arquivos e recarregar o udev.
set -eu
cd "$(dirname "$0")"
P=/usr/local
APP=io.github.thiagovespa.jblq610
REGRA=/etc/udev/rules.d/70-jbl-quantum610.rules
# O PipeWire só procura plugins LADSPA nestas pastas, não em /usr/local.
LADSPA=/usr/lib/ladspa
if [ -d /usr/lib64/ladspa ]; then LADSPA=/usr/lib64/ladspa; fi

if [ "$(id -u)" -eq 0 ]; then SUDO=; else SUDO=sudo; fi

if [ "${1:-}" = "--remover" ]; then
    $SUDO rm -rf "$P/share/jblq610"
    $SUDO rm -f "$P/bin/jblq610" "$P/bin/jblq610-gui" "$REGRA" "$LADSPA/jblq610_mic.so" \
        "$P/share/applications/$APP.desktop" "$P/share/icons/hicolor/scalable/apps/$APP.svg"
    $SUDO udevadm control --reload
    echo "Removido. Se deixou efeitos de áudio ligados, apague ~/.config/pipewire/filter-chain.conf.d/jblq610-*.conf"
    exit 0
fi

command -v python3 >/dev/null || { echo "Instale o python3 antes." >&2; exit 1; }
make || { echo "Não compilei o plugin do microfone: instale make, gcc e a librnnoise 0.2 (com os cabeçalhos)." >&2; exit 1; }
$SUDO install -d "$P/share/jblq610/jblq610"
$SUDO install -m644 jblq610/*.py "$P/share/jblq610/jblq610/"
$SUDO install -Dm755 bin/jblq610 "$P/bin/jblq610"
$SUDO install -Dm755 bin/jblq610-gui "$P/bin/jblq610-gui"
$SUDO install -Dm644 build/jblq610_mic.so "$LADSPA/jblq610_mic.so"
$SUDO install -Dm644 "pkg/$APP.desktop" "$P/share/applications/$APP.desktop"
$SUDO install -Dm644 "pkg/$APP.svg" "$P/share/icons/hicolor/scalable/apps/$APP.svg"
$SUDO install -Dm644 udev/70-jbl-quantum610.rules "$REGRA"
$SUDO udevadm control --reload
$SUDO udevadm trigger --action=add --subsystem-match=hidraw
python3 -c 'import gi; gi.require_version("Adw", "1")' 2>/dev/null ||
    echo "Aviso: a interface gráfica precisa do PyGObject, GTK 4 e libadwaita."
[ -e /usr/share/libmysofa/default.sofa ] || echo "Aviso: o surround precisa da libmysofa."
echo "Instalado. Desconecte e reconecte o dongle e abra \"JBL Quantum 610\" ou rode: jblq610 status"
