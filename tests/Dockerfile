# Imagem de testes: Ubuntu 26.10 + kernel genérico + QEMU + PipeWire.
FROM ubuntu:26.10
ARG KERNEL=7.3.0-23-generic
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends \
    python3 pipewire pipewire-bin wireplumber udev dbus dbus-user-session kmod cpio >/dev/null
RUN mkdir /k && cd /k && apt-get download -qq linux-image-$KERNEL linux-modules-$KERNEL \
 && for d in *.deb; do dpkg -x $d /k/x; done && rm *.deb \
 && (apt-get download -qq linux-modules-extra-$KERNEL && dpkg -x *.deb /k/x && rm *.deb || true) \
 && mv /k/x/boot/vmlinuz-* /k/vmlinuz \
 && M=$(find /k/x -type d -path "*lib/modules/$KERNEL" | head -1) && mkdir -p /lib/modules/$KERNEL/kernel \
 && (cd $M && find . -name 'modules.*' -o -name 'vhci-hcd.ko*' -o -name 'usbip-core.ko*' \
     -o -name 'usbhid.ko*' -o -name 'hid.ko*' -o -name 'hid-generic.ko*' | cpio -pdm --quiet /lib/modules/$KERNEL) \
 && depmod $KERNEL && rm -rf /k/x && apt-get install -y -qq --no-install-recommends qemu-system-x86 >/dev/null
# Camada separada: interface gráfica, plugin do microfone e ferramentas de medição.
RUN apt-get install -y -qq --no-install-recommends \
    python3-gi gir1.2-adw-1 gir1.2-gtk-4.0 libmysofa1 librnnoise-dev gcc libc6-dev pkgconf make \
    xvfb xauth imagemagick adwaita-icon-theme fonts-dejavu-core shellcheck desktop-file-utils >/dev/null
