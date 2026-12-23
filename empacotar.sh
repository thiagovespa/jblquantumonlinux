#!/bin/sh
# Gera dist/jblq610_<versão>_all.deb e o .tar.gz. Precisa de dpkg-deb; fora do Debian/Ubuntu:
#   docker run --rm -u $(id -u):$(id -g) -v "$PWD":/src -w /src ubuntu:26.10 sh empacotar.sh
set -eu
umask 022
cd "$(dirname "$0")"
V=$(sed -n 's/^VERSAO = "\(.*\)"$/\1/p' jblq610)
R=$(mktemp -d)
trap 'rm -rf "$R"' EXIT
chmod 755 "$R"
mkdir -p dist "$R/DEBIAN"

install -Dm755 jblq610 "$R/usr/bin/jblq610"
install -Dm644 udev/70-jbl-quantum610.rules "$R/usr/lib/udev/rules.d/70-jbl-quantum610.rules"
install -Dm644 README.md "$R/usr/share/doc/jblq610/README.md"
install -Dm644 LICENSE "$R/usr/share/doc/jblq610/copyright"
install -Dm644 docs/PROTOCOLO.md "$R/usr/share/doc/jblq610/docs/PROTOCOLO.md"

cat > "$R/DEBIAN/control" <<EOF
Package: jblq610
Version: $V
Architecture: all
Maintainer: Thiago Vespa <603452+thiagovespa@users.noreply.github.com>
Installed-Size: $(du -sk "$R/usr" | cut -f1)
Depends: python3 (>= 3.10), udev
Recommends: pipewire-bin, wireplumber
Section: sound
Priority: optional
Homepage: https://github.com/thiagovespa/jblquantumonlinux
Description: controle do headset JBL Quantum 610 Wireless
 Mostra bateria, microfone e dial Game/Chat e ajusta sidetone, desligamento
 automático, iluminação e equalizador (via PipeWire) pelo dongle USB.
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
dpkg-deb --root-owner-group --build "$R" "dist/jblq610_${V}_all.deb"

tar czf "dist/jblq610-$V.tar.gz" --owner=0 --group=0 --exclude=__pycache__ \
    --transform "s,^,jblq610-$V/," LICENSE README.md jblq610 instalar.sh empacotar.sh udev docs tests
