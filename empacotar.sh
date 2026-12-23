#!/bin/sh
# Gera dist/jblq610_<versão>_<arquitetura>.deb e o .tar.gz. Rode no Ubuntu alvo (o plugin é
# compilado aqui), com gcc, make e librnnoise-dev, ou no contêiner de testes:
#   docker run --rm -u $(id -u):$(id -g) -v "$PWD":/src -w /src jblq610-vm sh empacotar.sh
set -eu
umask 022
cd "$(dirname "$0")"
V=$(sed -n 's/^VERSAO = "\(.*\)"$/\1/p' jblq610/nucleo.py)
R=$(mktemp -d)
trap 'rm -rf "$R"' EXIT
chmod 755 "$R"
mkdir -p dist "$R/DEBIAN"

A=$(dpkg --print-architecture)
APP=io.github.thiagovespa.jblq610
make -B
GLIBC=$(objdump -T build/jblq610_mic.so | grep -o 'GLIBC_[0-9.]*' | sort -Vu | tail -1)

install -Dm755 -t "$R/usr/bin" bin/jblq610 bin/jblq610-gui
install -Dm644 -t "$R/usr/share/jblq610/jblq610" jblq610/*.py
install -Dm644 -s build/jblq610_mic.so "$R/usr/lib/ladspa/jblq610_mic.so"
install -Dm644 "pkg/$APP.desktop" "$R/usr/share/applications/$APP.desktop"
install -Dm644 "pkg/$APP.svg" "$R/usr/share/icons/hicolor/scalable/apps/$APP.svg"
install -Dm644 udev/70-jbl-quantum610.rules "$R/usr/lib/udev/rules.d/70-jbl-quantum610.rules"
install -Dm644 README.md "$R/usr/share/doc/jblq610/README.md"
install -Dm644 LICENSE "$R/usr/share/doc/jblq610/copyright"
install -Dm644 docs/PROTOCOLO.md "$R/usr/share/doc/jblq610/docs/PROTOCOLO.md"

cat > "$R/DEBIAN/control" <<EOF
Package: jblq610
Version: $V
Architecture: $A
Maintainer: Thiago Vespa <603452+thiagovespa@users.noreply.github.com>
Installed-Size: $(du -sk "$R/usr" | cut -f1)
Depends: python3 (>= 3.10), udev, libc6 (>= ${GLIBC#GLIBC_}), librnnoise0 (>= 0.2), libmysofa1,
 python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1, pipewire, pipewire-bin, wireplumber
Section: sound
Priority: optional
Homepage: https://github.com/thiagovespa/jblquantumonlinux
Description: controle do headset JBL Quantum 610 Wireless
 Aplicativo gráfico e linha de comando. Mostra bateria, microfone e dial
 Game/Chat; ajusta sidetone, desligamento automático e iluminação pelo dongle
 USB; e oferece equalizador, surround 7.1 virtual e redução de ruído, gate e
 equalizador do microfone via PipeWire.
 .
 Projeto independente, sem vínculo com a JBL ou a Harman.
EOF
cat > "$R/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
if [ "$1" = configure ] && [ -d /run/udev ]; then
    udevadm control --reload || true
    udevadm trigger --action=add --subsystem-match=hidraw || true
fi
EOF
cat > "$R/DEBIAN/postrm" <<'EOF'
#!/bin/sh
set -e
if [ -d /run/udev ]; then udevadm control --reload || true; fi
EOF
chmod 755 "$R/DEBIAN/postinst" "$R/DEBIAN/postrm"
dpkg-deb --root-owner-group --build "$R" "dist/jblq610_${V}_$A.deb"

tar czf "dist/jblq610-$V.tar.gz" --owner=0 --group=0 --exclude=__pycache__ \
    --transform "s,^,jblq610-$V/," LICENSE README.md Makefile bin jblq610 src pkg \
    instalar.sh empacotar.sh udev docs tests
