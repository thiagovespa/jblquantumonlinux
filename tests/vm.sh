#!/bin/sh
# Roda DENTRO do contêiner, com o .deb já em dist/: monta um initramfs e testa no kernel do Ubuntu.
set -eu
mkdir -p /r/src && cp -r /src/tests /r/src/
cp "$(find /src/dist -name '*.deb' | sort -V | tail -1)" /r/src/jblq610.deb
cd /
{ printf 'usr\0var\0var/lib\0'; find bin sbin lib lib64 etc var/lib/dpkg usr/bin usr/sbin usr/lib usr/lib64 -xdev \
    \( -path usr/lib/x86_64-linux-gnu/qemu -o -path usr/lib/x86_64-linux-gnu/dri -o -name 'qemu*' \
       -o -name 'libLLVM*' -o -name '*gallium*' -o -path usr/lib/firmware -o -path usr/lib/gcc \) -prune -o -print0; } \
    | cpio -0 -o -H newc --quiet > /initrd
printf '#!/bin/sh\nexport PATH=/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin\nexec /usr/bin/python3 /src/tests/vm_init.py\n' > /r/init
chmod +x /r/init
mkdir -p /r/proc /r/sys /r/dev /r/run /r/tmp /r/usr/local/bin
(cd /r && find . -print0 | cpio -0 -o -H newc --quiet) >> /initrd
gzip -1 -c /initrd > /initrd.gz
timeout 80 qemu-system-x86_64 -enable-kvm -cpu host -m 3G -smp 2 -nographic -no-reboot -nic none \
    -kernel /k/vmlinuz -initrd /initrd.gz -append "console=ttyS0 quiet panic=-1" | tee /saida
grep -q "RESULTADO: OK" /saida
