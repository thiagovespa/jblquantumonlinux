# Protocolo HID do JBL Quantum 610 Wireless

## Fontes

- **[QE]** QuantumENGINE 2.8.6 para Windows, baixado da Harman
  (`appstorage.onecloud.harman.com/quantum_platform/sota/JBL_QuantumENGINE_Installer_2.8.6_x64.exe`,
  SHA-256 `f3af68849b38234caf0d82130c735bb92e9f6c4bcc354f1e79bfae6421878723`). Classes .NET lidas em
  `QuantumServer.dll` (`ProductQ610`, `HIDV1*Prop`, `HIDV1LightingFeature`) e `QuantumEngine.dll`
  (`Q610/ProductUI`). O binário e o código descompilado não fazem parte deste projeto.
- **[610]** Medições num 610 real publicadas por
  [Tymon3310/jbl-quantum-linux](https://github.com/Tymon3310/jbl-quantum-linux) (docs/QUANTUM610_PACKETS.md).
  Usadas como referência; nenhum código foi copiado.
- **[inferido]** Dedução nossa, a confirmar.

## Transporte

- Dongle `0ecb:205c`; o headset no cabo USB aparece como `0ecb:205b` [QE].
- Interface HID 5, usage page `0xFF13` [610; a usage page também em QE: 65299].
- Feature reports: byte 0 = ID, depois o payload. O app usa hidapi [QE]; aqui, `HIDIOCGFEATURE` e
  `HIDIOCSFEATURE` em `/dev/hidrawN`.
- Ler um ID não implementado **não falha**: volta o report de outro ID. Conferir sempre o byte 0 [610].

## Reports

| Função | GET | SET | Evento | Payload | Fonte |
|---|---|---|---|---|---|
| Bateria | `49` | | `08` | 0-100 % | QE, 610 |
| Luz ligada | `4A` | `4B` | `07` | 0/1 | QE, 610 |
| Animação | | `4C` | | grupo, velocidade, nº de quadros | QE, 610 |
| Quadro de cor | | `4D` | | grupo, índice, R, G, B, efeito, segmento | QE, 610 |
| Versão de hardware | `50` | | | minor, major | QE, 610 |
| Versão de firmware | `51` | | | 4 x (build, minor, major) | QE, 610 |
| Sidetone | `5C` | `5D` | | 0 off, 1 baixo, 2 médio, 3 alto | QE; no 610 só 0 e 1 medidos |
| Dial Game/Chat | `62` | `6C` (sem efeito no 610) | `10` | 0-16 | QE, 610 |
| Microfone | `67` | `67` (sem efeito no 610) | `06` | 0 mudo, 1 ativo | QE, 610 |
| Headset conectado | `68` | | `09` | 0/1 | QE, 610 |
| Auto-off | `75` | `75` | | unidades de 5 min; app oferece 0, 6, 12, 24 | QE; no 610 só 5 e 6 medidos |

**Direção do dial: em aberto.** O widget do QuantumENGINE põe 16 no lado Game e 0 no lado Chat, e a
ferramenta segue isso. As notas [610] dizem o contrário. O `jblq610 teste` resolve a dúvida.

**Carga:** o dongle não informa. Só dá para saber se o cabo está neste mesmo PC (presença de `205b`).

## Iluminação

Grupo 0 = logos (única zona do 610). Efeitos: 0 respirar, 1 sólido, 2 onda, 3 glitch. Os efeitos 4 a 6
são para modelos com anel; o app não os oferece no 610 e há relato de travarem o firmware [610].

Sequência usada, medida em aparelho real [610]: `4B 00`, `4C`, todos os `4D`, `4C` de novo, `4B 01`.
O app envia sem apagar antes [QE]. Segmento inicial do quadro *i* de *n*: `ceil(10*i/n)`, fórmula
[inferida] que reproduz os quatro presets de fábrica.

## IDs que nunca devem ser escritos

`53`-`58` (gravação de firmware), `59` (reboot), `5A` (número de série), `60` (reset de fábrica). A
ferramenta só escreve `4B`, `4C`, `4D`, `5D` e `75`; qualquer outro ID é recusado no código.

## Equalizador

Roda no PC, não no headset [QE]: 10 filtros peaking, Q = 1, em 31, 62, 125, 250, 500, 1k, 2k, 4k, 8k e
16 kHz. O app usa um limiter contra saturação; aqui o ganho é reduzido pelo pico da curva, então os
presets soam mais baixos que sem EQ.
