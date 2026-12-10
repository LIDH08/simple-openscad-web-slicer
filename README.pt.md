# simple-openscad-web-slicer

Escreve OpenSCAD no telemóvel, renderiza no teu servidor, fatia e envia para a impressora, tudo pelo browser.

🇬🇧 [Read in English](README.md) · Projeto irmão: [simple-arduino-web-compiler](https://github.com/LIDH08/simple-arduino-web-compiler)

Dois contentores Docker que funcionam em conjunto:

| Serviço | Porta | O que faz |
|---|---|---|
| **OpenSCAD Web** | 8096 | Colar ou editar código `.scad`, separador de parâmetros (Customizer), render no servidor, visualizador 3D com medidas, STL / 3MF (SVG / DXF em 2D) |
| **Slicer Web** | 8097 | Fatia STL / 3MF / OBJ / STEP com o PrusaSlicer, mostra tempo e filamento, pré-visualização camada a camada, descarrega o G-code ou envia para Klipper (Moonraker) ou OctoPrint |

Fluxo: escreves o código → **▶ Render** → **🔪 Fatiar** → escolhes impressora, qualidade e filamento → **Fatiar** → **📡 Enviar** ou **▶ Enviar e imprimir**.

> [!WARNING]
> **Usa por tua conta e risco.** É um projeto feito à pressa para resolver um problema concreto: desenhar um STL e fatiá-lo usando só o telemóvel, sem computador. Funciona nas minhas impressoras, mas não foi testado além disso. Confirma o G-code antes de imprimir, sobretudo o G-code inicial e o tamanho da mesa.
>
> Feito com a ajuda do [Claude](https://claude.ai) (Anthropic), que escreveu a maior parte do código a partir dos meus requisitos e testes.

## Funcionalidades

**OpenSCAD Web**
- Editor pensado para o telemóvel: cores no código, barra de símbolos, e tocar num erro salta para a linha
- Os parâmetros no topo do ficheiro aparecem como barras, listas e caixas (sintaxe do Customizer do OpenSCAD)
- Usa o motor Manifold quando existe, por isso os renders são rápidos
- BOSL2 e MCAD incluídos (`include <BOSL2/std.scad>`); outras bibliotecas em `data/openscad/libraries/`
- Projetos guardados no servidor; importa `.scad` ou `.zip` com vários ficheiros; acrescenta STL/SVG/DXF para `import()`

**Slicer Web**
- Impressora, qualidade e filamento escolhidos com botões; altura de camada, paredes, topo/fundo, enchimento e padrão, suportes, brim, rotação, cópias, escala, temperaturas
- O que alteras fica marcado e guardado para cada impressora; um toque repõe o perfil
- Estado da impressora (Moonraker): pronta / a imprimir %, temperaturas
- **Verificação do G-code inicial**: depois de fatiar, cada macro do início (ex.: `PRINT_START`, `LEVEL_BED`) é comparada com as macros que o Klipper tem; o "Enviar e imprimir" fica bloqueado se faltar alguma ou se a impressora estiver ocupada
- Perfis em `.ini` do PrusaSlicer: editas na página ou copias configurações exportadas do PrusaSlicer

## Instalar

Precisa de Docker com o compose, em qualquer máquina Linux da tua rede (corre bem ao lado do Frigate ou do Home Assistant).

```bash
git clone https://github.com/LIDH08/simple-openscad-web-slicer.git /opt/simple-openscad-web-slicer
cd /opt/simple-openscad-web-slicer
nano docker-compose.yml          # muda APP_PASSWORD
docker compose up -d --build
```

O primeiro build demora uns minutos (OpenSCAD, PrusaSlicer, BOSL2, MCAD). Depois abre `http://IP-DO-SERVIDOR:8096`.

## Configurar as impressoras

Depois do primeiro arranque edita `data/slicer/printers.json`:

```json
"voron": { "name": "Voron 2.4", "profile": "Voron 2.4.ini", "default_filament": "ASA.ini",
           "type": "moonraker", "url": "http://192.168.1.XXX:7125", "api_key": "" }
```

- `type`: `moonraker` (Klipper / Mainsail / Fluidd), `octoprint` (precisa de `api_key`) ou `none` (só descarregar)
- Não é preciso reiniciar: a página lê o ficheiro em cada carregamento

Os perfis ficam em `data/slicer/profiles/{printer,print,filament}/*.ini`. Os incluídos são **exemplos**:

- `Voron 2.4.ini`: Klipper, 350×350, `PRINT_START` / `PRINT_END`
- `Tronxy X5SA 330.ini`: Klipper com extrusor direto, retração 0,8 mm com wipe, macro `LEVEL_BED` no G-code inicial

⚠️ **Confirma o tamanho da mesa, o G-code inicial e final e os nomes das macros da tua impressora antes da primeira impressão.**

## Parâmetros no OpenSCAD

```openscad
/* [Dimensões] */
// Largura em mm
largura = 40;      // [10:1:150]
tipo = "A";        // [A, B, C]
com_furo = true;
/* [Hidden] */
$fn = 64;
```

## Motor OrcaSlicer (ramo `orca`, experimental)

O ramo `orca` acrescenta um terceiro serviço, o **Orca Web** na porta **8098**, que fatia com o OrcaSlicer.
Em vez de perfis `.ini`, **importas o perfil a partir de um G-code fatiado no OrcaSlicer do PC**: o Orca escreve
no fim do ficheiro todas as definições que usou (`CONFIG_BLOCK`), e o Orca Web reconstrói daí os perfis de
impressora, processo e filamento. Assim fatia igual ao teu OrcaSlicer. O botão "🔪 Fatiar" do OpenSCAD Web
abre o Orca Web; o serviço com o PrusaSlicer continua na 8097 para comparar.

## Usar com um assistente de IA

Podes pedir ao Claude (ou a outro assistente de IA) modelos que se importam diretamente no OpenSCAD Web.
Cola isto no início do pedido:

```text
Escreve um modelo OpenSCAD para o "simple-openscad-web-slicer". Regras:
- Um único ficheiro .scad. Se forem precisos vários ficheiros, dá um .zip com main.scad
  e os outros ficheiros referidos com include/use em caminhos relativos.
- Unidades em mm. A peça assenta em Z=0 na posição de impressão (face plana maior para baixo),
  evitando suportes sempre que possível.
- Todas as medidas ajustáveis são variáveis no topo, antes do primeiro module, com comentários
  do Customizer do OpenSCAD: uma linha de descrição por cima, "// [min:passo:max]" para números,
  "// [a, b, c]" para escolhas, true/false para opções, em grupos /* [Grupo] */.
  O $fn e as constantes internas ficam em /* [Hidden] */.
- Usa uma variável "folga" (por omissão 0.2) para encaixes, furos e insertos.
- Várias peças: acrescenta peca = "todas"; // [todas, peca1, peca2] e, em "todas", põe-nas lado a lado.
- Só há BOSL2 (include <BOSL2/std.scad>) e MCAD. Nenhuma outra biblioteca.
- Primeira linha: um comentário com as definições de impressão sugeridas, ex.:
  // Impressão: PLA, camada 0,2 mm, 3 paredes, 20% enchimento, sem suportes
- Faz echo() das medidas gerais da peça.
```

Depois cola o código no editor (ou importa o `.scad` / `.zip` com 📥), carrega em **▶ Render** e **🔪 Fatiar**.

## Segurança

Só na rede local ou atrás de VPN. A senha é simples (HTTP Basic), o servidor corre qualquer código OpenSCAD que receba e o "Enviar e imprimir" arranca a impressora à distância.

## Atualizar

```bash
cd /opt/simple-openscad-web-slicer && git pull && docker compose up -d --build
```

Se a imagem `openscad/openscad:dev` falhar:
`docker compose build --build-arg BASE=debian:bookworm-slim openscad-web` (versão mais antiga e lenta, mas estável).

## Licença

MIT. O OpenSCAD, PrusaSlicer, BOSL2, MCAD, three.js e CodeMirror são descarregados no build e mantêm as suas licenças.
