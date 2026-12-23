# jblq610: JBL Quantum 610 Wireless no Linux

Controle do headset pelo dongle USB (`0ecb:205c`), sem Windows e sem o QuantumENGINE.
Python puro: não há driver de kernel nem dependências para compilar.

**Situação: ainda não testado num Quantum 610 físico.** O protocolo veio do aplicativo oficial
(QuantumENGINE 2.8.6) e a ferramenta passa nos testes com um dongle USB *virtual* no kernel
7.3.0-23-generic do Ubuntu 26.10. Falta o teste no aparelho real, abaixo.

## Instalar

Baixe o `.deb` em [Releases](https://github.com/thiagovespa/jblquantumonlinux/releases) e rode:

```sh
sudo apt install ./jblq610_0.1.2_all.deb
```

Desconecte e reconecte o dongle. Depois: `jblq610 status`. Para desinstalar: `sudo apt remove jblq610`
(se usou o EQ, rode antes `jblq610 eq off`).

Em outras distribuições, extraia o `.tar.gz` e rode `./instalar.sh` (`--remover` desinstala). Não use os
dois métodos juntos: a cópia em `/usr/local` teria prioridade sobre a do pacote.

## Para quem vai testar

Com o dongle conectado e o headset ligado, rode:

```sh
jblq610 teste
```

São uns 5 minutos de instruções na tela (apertar o mudo, girar o dial, conferir as luzes). O teste
restaura os ajustes de sidetone e auto-off; se você aceitar a parte de cores, a iluminação termina na
animação de fábrica, não na que você tinha. No fim, envie o arquivo `relatorio-jblq610-*.txt`.
Ele não contém o número de série.

Se o headset se comportar mal, desligue-o e ligue de novo e reconecte o dongle.

Depois, teste o EQ: `jblq610 eq bass-boost`, escolha a saída "JBL Quantum 610 (EQ)" em
Configurações > Som, e no fim `jblq610 eq off`.

## Usar

| Comando | O que faz |
|---|---|
| `jblq610 status [--json]` | bateria, microfone, sidetone, luz, auto-off, dial, firmware |
| `jblq610 monitor` | eventos em tempo real |
| `jblq610 sidetone off\|baixo\|medio\|alto` | retorno da própria voz |
| `jblq610 auto-off off\|30\|60\|120` | desligamento automático (min) |
| `jblq610 luz on\|off` | liga/desliga os logos |
| `jblq610 luz cor ff0000 0000ff --efeito onda` | 1 a 5 cores; efeitos `solido`, `respirar`, `onda`, `glitch` |
| `jblq610 luz preset survival` | animações de fábrica (`survival`, `dystopia`, `sniper`, `spectrum`) |
| `jblq610 eq lista`, `eq fps`, `eq off` | 19 presets da JBL, via PipeWire |
| `jblq610 eq custom -- 3 2 0 0 0 0 1 2 2 0` | 10 bandas, em dB |

## O que não tem

- **Som surround (QuantumSURROUND/DTS), redução de ruído e EQ do microfone:** são processados pelo
  aplicativo no Windows, não pelo headset.
- **Mudar mudo e dial Game/Chat por software:** só leitura; no 610 são controles físicos.
- **Atualizar firmware e reset de fábrica:** bloqueados de propósito.
- Interface gráfica.

## Áudio mudo ou travando

O kernel 7.3 já traz o ajuste próprio do 610 (`QUIRK_FLAG_FIXED_RATE`). Se ainda assim o som sumir e
`journalctl --user -u pipewire` repetir `Broken pipe`, há uma correção conhecida para outros Quantum
(350/360X), não confirmada no 610: criar
`~/.config/wireplumber/wireplumber.conf.d/99-jbl.conf` com

```
monitor.alsa.rules = [
  { matches = [ { node.name = "~alsa_output.usb-.*Quantum.*610.*" } ]
    actions = { update-props = { api.alsa.period-size = 1024, api.alsa.headroom = 8192 } } }
]
```

e rodar `systemctl --user restart wireplumber`.

## Testes

```sh
python3 -m unittest discover -s tests                 # sem hardware
docker build -t jblq610-vm tests                      # Ubuntu 26.10 + kernel 7.3.0-23
docker run --rm --device /dev/kvm -v $PWD:/src:ro jblq610-vm sh /src/tests/vm.sh
docker run --rm -v $PWD:/src:ro jblq610-vm dbus-run-session -- python3 /src/tests/eq_pipewire.py
```

Gerar o `.deb`: `./empacotar.sh`.

Protocolo e fontes: [docs/PROTOCOLO.md](docs/PROTOCOLO.md).

Licença [MIT](LICENSE). Projeto independente, sem vínculo com a JBL/Harman.
