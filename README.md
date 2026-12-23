# jblq610: JBL Quantum 610 Wireless no Linux

Controle do headset pelo dongle USB (`0ecb:205c`), sem Windows e sem o QuantumENGINE.
Aplicativo gráfico e linha de comando: bateria, sidetone, luzes, equalizador, surround 7.1 virtual,
redução de ruído e EQ do microfone. Não há driver de kernel.

![Aba Som](docs/img/som.png)

**Situação: ainda não testado num Quantum 610 físico.** O protocolo veio do aplicativo oficial
(QuantumENGINE 2.8.6) e a ferramenta passa nos testes com um dongle USB *virtual* no kernel
7.3.0-23-generic do Ubuntu 26.10. Os efeitos de áudio foram medidos num PipeWire real, com um headset
simulado. Falta o teste no aparelho, abaixo.

## Instalar

Baixe o `.deb` em [Releases](https://github.com/thiagovespa/jblquantumonlinux/releases) e rode:

```sh
sudo apt install ./jblq610_0.2.0_amd64.deb
```

Desconecte e reconecte o dongle e abra **JBL Quantum 610** no menu de aplicativos. Para desinstalar,
desligue os efeitos no aplicativo e rode `sudo apt remove jblq610`.

O `.deb` é para o Ubuntu 26.10 de 64 bits (amd64). Em outras distribuições, extraia o `.tar.gz` e rode
`./instalar.sh` (`--remover` desinstala); ele compila o plugin do microfone e precisa de `make`, `gcc`,
librnnoise 0.2, libmysofa, GTK 4, libadwaita e PyGObject. Não use os dois métodos juntos.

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

Depois, os efeitos de áudio, no aplicativo:

1. Aba **Som**: com uma música tocando, ligue o equalizador e troque de preset. O som deve mudar sem parar.
2. Ligue o **surround** e use o botão de teste: o ruído deve dar uma volta em torno da sua cabeça.
3. Aba **Microfone**: use **Gravar** com a redução baixa e depois com a alta, com um ventilador ou teclado
   ao fundo. A voz deve continuar natural.
4. Tire e recoloque o dongle: o som deve voltar pelo headset.

Se algo falhar, mande a saída de `journalctl --user -u filter-chain -n 50`.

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
| `jblq610 surround on\|off\|teste` | surround 7.1 virtual |
| `jblq610 mic ruido off\|baixo\|medio\|alto\|maximo` | redução de ruído |
| `jblq610 mic gate off\|baixo\|medio\|alto` | silencia o microfone abaixo de um volume |
| `jblq610 mic eq natural\|bright\|powerful\|off` | presets da JBL; `custom` aceita 5 bandas |
| `jblq610 mic teste` | grava 5 s e toca de volta |

Tudo isso também está no aplicativo (`jblq610-gui`).

## Efeitos de áudio

No Windows, EQ, surround e redução de ruído rodam no QuantumENGINE, não no headset. Aqui rodam no PipeWire,
como dois dispositivos virtuais: **JBL Quantum 610 (Efeitos)** e **JBL Quantum 610 (Microfone)**. Eles
viram o padrão quando ligados; se um programa usar outro dispositivo, escolha-os nele.

| Efeito | O que vem da JBL | O que é diferente |
|---|---|---|
| EQ e EQ do microfone | bandas e presets | volume reduzido em vez de limiter |
| Surround | posição das 8 caixas e correção do driver | HRTF livre (MIT KEMAR), **não** o algoritmo QuantumSURROUND ou DTS |
| Redução de ruído | níveis baixo, médio e alto (40, 60, 80 %) | RNNoise, livre, no lugar do algoritmo da JBL; `maximo` é acréscimo nosso |
| Noise gate | limiares (-54, -48, -42 dB) | |

- **O surround não vai soar igual ao do Windows.** Para ouvir os lados e as costas, configure o jogo para
  **7.1**; com som estéreo, só simula duas caixas à frente.
- O volume cai com o EQ e o surround (até uns 12 dB no surround) para não distorcer. Aumente o do sistema.
- O microfone processado tem 30 ms de atraso.

## O que não tem

- **DTS, compressor de volume e os recursos de IA do QuantumENGINE.**
- **Mudar mudo e dial Game/Chat por software:** só leitura; no 610 são controles físicos.
- **Atualizar firmware e reset de fábrica:** bloqueados de propósito.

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
docker run --rm -u $(id -u):$(id -g) -v $PWD:/src -w /src jblq610-vm sh empacotar.sh   # gera o .deb em dist/
docker run --rm --device /dev/kvm -v $PWD:/src:ro jblq610-vm sh /src/tests/vm.sh       # instala e testa na VM
docker run --rm -v $PWD:/src:ro jblq610-vm python3 /src/tests/mic_plugin.py
for e in saida mic; do                                # mede os efeitos no PipeWire
  docker run --rm -v $PWD:/src:ro jblq610-vm sh -c "install -D /src/build/jblq610_mic.so /usr/lib/ladspa/jblq610_mic.so
    dbus-run-session -- python3 /src/tests/audio_pipewire.py $e"
done
```

Protocolo e fontes: [docs/PROTOCOLO.md](docs/PROTOCOLO.md).

Licença [MIT](LICENSE). Usa, sem redistribuir, RNNoise e libmysofa (BSD). Projeto independente, sem vínculo com a JBL/Harman.
