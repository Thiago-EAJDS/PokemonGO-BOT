# PokemonGO-BOT

Bot para Pokémon GO no **Windows**, rodando no emulador **MuMu Player** com **PGSharp (gratuito)**.
Ele trabalha só com a tela: tira print do emulador, reconhece o que aparece (OpenCV, OCR e uma rede
neural pequena) e toca via ADB. **Não** lê a memória do jogo, **não** intercepta a rede e **não** mexe
no GPS. O movimento usa o "Andar Automático" do próprio PGSharp.

Prioridade do bot: bater uma **meta diária de capturas** (padrão 1.000) sem passar de um teto de
encontros, girando pokéstops, limpando a bolsa e transferindo Pokémon fracos no caminho.

> **Aviso importante.** Usar PGSharp, emulador e qualquer automação **viola os Termos de Serviço da
> Niantic** e pode resultar em advertência, suspensão ou **banimento permanente** da conta. Use apenas
> numa **conta secundária** que você aceite perder. Este projeto não tem relação com a Niantic, a
> Nintendo, a The Pokémon Company nem com o PGSharp; "Pokémon" e "Pokémon GO" são marcas dos seus donos.
> O software é fornecido "como está", sem garantia (licença AGPL-3.0, veja `LICENSE`). Você é o único responsável pelo uso.

## O que você precisa

| Item | Detalhe |
|---|---|
| Windows 10/11 64 bits | 8 GB de RAM ou mais recomendado |
| [MuMu Player](https://www.mumuplayer.com/) | versão Global (testado na 6.x com Android 15) |
| Resolução do MuMu | Configurações → Exibição: modo **Tablet, 1280 x 720, DPI 240**. O Pokémon GO gira a tela para retrato e o bot vê 720 x 1280, que é a resolução da calibração que vem pronta. |
| ADB do MuMu ligado | Configurações → Outros → ADB. A porta da 1ª instância costuma ser `16384`. |
| PGSharp (versão gratuita) | instalado no MuMu, com a conta logada |
| Android do MuMu em **português** | o jogo segue o idioma do sistema e os textos reconhecidos (OCR) estão em português; o bot avisa se não estiver |
| Velocidade do PGSharp | **9,3 km/h** (o bot confere e corrige) |

Python, Tesseract e os modelos já vêm dentro do pacote: não precisa instalar nada além do MuMu.

## Instalação

1. Baixe o `PokemonGO-BOT-vX.Y.Z-windows.zip` mais recente em **[Releases](../../releases/latest)**.
2. Extraia numa pasta sua (ex.: `C:\PokemonGO-BOT`). Evite `Arquivos de Programas`: o bot grava
   configuração, prints e histórico dentro da própria pasta. Ela fica assim:

   ```
   PokemonGO-BOT/
   ├─ PokemonGO-BOT.exe      <- abra este
   └─ arquivos/              programa (Python, Tesseract, modelos) e documentos
      └─ usuario/            seus dados: config.json, dados/, prints/, calibracao/ (criada no 1º uso)
   ```
3. Abra **`PokemonGO-BOT.exe`**. Se o Windows SmartScreen avisar, clique em *Mais informações → Executar
   assim mesmo* (o executável não é assinado).

Para atualizar, extraia a versão nova por cima: `arquivos/usuario/` (sua configuração, prints e histórico) é
mantida. Vindo da v1.1.0, os dados que ficavam ao lado do .exe são movidos sozinhos para `arquivos/usuario/`;
depois disso pode apagar a pasta `_internal` e os arquivos `.bat` antigos.

## Primeiro uso

1. Abra o MuMu com o PGSharp e a conta logada, no mapa.
2. Abra o bot. Ele confere sozinho, em segundo plano, onde o MuMu está instalado, a porta ADB, a
   resolução e se o Pokémon GO está instalado, e só mostra um aviso no topo da janela se algo
   precisar de você (ex.: MuMu não instalado, resolução diferente ou Android fora do português).
   O aviso fica no topo até o problema ser resolvido. Sem aviso, está tudo certo.
   O botão **Verificar ambiente** (em **Avançado**) mostra a lista completa, se quiser conferir.
3. Deixe **Somente observar** ligado (padrão; fica em **Avançado → Geral**) e clique em **Iniciar**. Jogue manualmente e acompanhe no
   log o que o bot *faria* em cada tela (`[OBSERVAR] ...`). Nesse modo nenhum toque é enviado.
4. Se o log reconhecer as telas certas, desligue **Somente observar** e inicie de novo.

Se alguma tela não for reconhecida (o log diz qual), recalibre só ela pelo botão **Calibração**
(seção abaixo). Isso pode acontecer com outro tema, outra versão do jogo ou do PGSharp. A tela de
mapa usa também um recorte do avatar como variante: se o seu mapa não for reconhecido, grave uma
âncora nova em `mapa` com um print seu.

Se faltar alguma opção no `config.json` depois de uma atualização, a janela acrescenta sozinha ao abrir
(seus valores não mudam).

## Calibração

Nada de coordenada ou aparência está fixo no código: cada tela e cada elemento vem de prints calibrados
(pasta `calibracao/`). O pacote já traz a calibração de captura, pokéstops, bolsa e caixa para o MuMu em 1280 x 720 / DPI 240 (jogo em 720 x 1280).
Para recalibrar algo ou calibrar o que falta, abra o botão **Calibração** na janela.

1. **Capturar do emulador** (salva em `prints/`) ou **Abrir print…**.
2. Escolha o item na lista da esquerda; a descrição embaixo diz exatamente o que marcar.
   ✔ = calibrado, ✖ = obrigatório faltando, ○ = opcional.
3. Marque no print:
   - **Tela (âncora):** arraste um retângulo sobre algo que **só** existe naquela tela e sempre no mesmo
     lugar (ex.: no mapa, a Pokébola do menu). Pode gravar várias âncoras; todas precisam bater.
   - **template:** retângulo justo em volta do botão/ícone. "Folga de busca" é quanto ele pode se mover.
     Marque "procurar na tela inteira" para coisas que aparecem em lugares variados (ex.: ovos).
   - **ponto:** um clique.
   - **regiao:** retângulo cobrindo a área de texto/barra.
   - **cor:** retângulo pequeno **dentro** da cor (ex.: dentro de um pokéstop azul).
4. **Gravar no item**. Use **Testar neste print** para ver qual tela o bot reconhece (e a nota de cada
   uma) e quais templates ele acha. Teste em vários prints de cada tela.

Prints de que você vai precisar (pelo menos um de cada): mapa (com pokéstop azul ao alcance), encontro
(normal e **shiny**), lista de bolas, lista de frutas, tela pós-captura, pokéstop azul e girado, menu
principal, bolsa e diálogo de descarte, caixa de Pokémon, página de um Pokémon (normal, shiny, favorito,
companheiro), menu do Pokémon, confirmação de transferência, avaliação (com as barras), ovos, ovo
selecionado, escolha de incubadora, ovo chocando, perfil, companheiro (com fome), amigos, página de amigo,
presente para abrir, escolha de presente, e as telas de erro/aviso que aparecerem.
Telas que o bot não reconhece em uso são salvas em `prints/desconhecidas/`, prontas para calibrar.

**Mínimo para iniciar:** tela `mapa` + `botao_fechar`. Cada função mostra no log o que falta calibrar e
fica desligada até ter tudo.

## Funções

| Função | Como funciona |
|---|---|
| Meta diária | Roda até bater a meta (padrão 1.000) e desliga sozinho. Para também no teto de encontros (padrão 8.000). Contadores ficam em `dados/historico.sqlite` e sobrevivem a reinícios. |
| Captura | Toca em um anel de pontos ao redor do avatar (ou no template `pokemon_mapa`, se calibrado), arremessa até capturar, fugir ou atingir o máximo de arremessos. Bola, reservas e fruta configuráveis. |
| Modo de captura | **capturar_tudo** (padrão) ou **filtro_iv** (lê o IV do PGSharp e foge abaixo do mínimo). Se a projeção não fechar a meta dentro do teto, o mínimo baixa aos poucos até "capturar tudo" (registrado no log e no histórico). |
| Shiny | Sempre capturado, em qualquer modo, com a bola de shiny. Detecção experimental (ainda não confirmada num shiny real): template `encontro_shiny` e/ou texto ("shiny"/"brilhante") na região `encontro_info_shiny`. |
| Pokéstops | Detecta a cor do pokéstop azul ao alcance, toca e gira. Sem pokébolas, só gira até repor o mínimo. |
| Limpeza da caixa | Dispara a cada N capturas e quando a caixa está cheia ou quase. Transfere só IV lido e ≤ corte. Nunca transfere shiny, lendário, mítico, Ultracriatura, favorito, companheiro, 100% ou espécie protegida; IV ou nome ilegível = mantém. Começa em **modo de confirmação**. |
| Bolsa | Descarta o excesso acima do limite de cada item (tabela na aba Bolsa, com o nome como aparece no jogo). Confere a quantidade no diálogo por OCR antes de confirmar; se não bater, cancela. |
| Presentes (precisa calibrar) | Uma vez por dia: abre e envia presentes percorrendo a lista de amigos. |
| Incubadora (precisa calibrar) | Coloca ovos em incubadoras livres (opção: só a infinita) e trata a animação de ovo chocando. |
| Companheiro (precisa calibrar) | Alimenta com a fruta escolhida quando o indicador de fome aparece. |
| Movimento | **andar_automatico**: liga o "Andar Automático" do PGSharp (rota em **Loop** pelos pokéstops) e religa se parar; o estado vem da cor do ícone no menu do PGSharp (azul = ligado), e o bot só toca nele depois de ver "desligado" em dois prints seguidos. Sem calibração ou após 3 falhas, usa o modo reserva (padrão: toque) por 10 min. **toque**: toca no mapa perto do avatar (andar por toque do PGSharp). **joystick**: arrasta o joystick do PGSharp. **nenhum**: não mexe. |

### Modo de confirmação da limpeza

Na primeira passada o bot só **revisa** (abre cada Pokémon, lê, decide) e mostra uma janela com a lista do
que transferiria. Enquanto você não responde, ele continua capturando. Ao aprovar (pode desmarcar itens),
na próxima ida à caixa ele transfere só os aprovados, conferindo de novo nome + PC + IV na hora. Quando
estiver confiante, desmarque "Modo de confirmação" na aba Caixa.

## Rodar sem a janela (supervisor)

**Avançado → Modo supervisor** liga o bot sem a janela, com um supervisor: blocos de 1 h (cada bloco
recomeça limpo e retreina o detector), reinicia se o bot cair, para ao bater a meta do dia
(`meta_capturas_dia`) e **nunca** reinicia depois de um alerta de conta. Horário final opcional:
`PokemonGO-BOT.exe --supervisor --ate 06:40` (padrão 23:30). Logs e o resumo de cada bloco ficam em
`arquivos/usuario/dados/logs/`. Pelo código: `rodar_bot.bat`.

## Ensinar o detector

O detector de Pokémon no mapa só aprende sozinho com o que ele toca; os Pokémon que ele ignora
não viram exemplo. Para ensinar esses: abra **Avançado → Rotular prints** e clique em **todos** os Pokémon de
cada print (clique direito desmarca; Enter salva). Com o bot rodando, clicar você mesmo num
Pokémon que ele ignorou também ensina (aparece "Aprendi com o SEU toque" no log). Para treinar com
tudo de uma vez, pare o bot e use **Avançado → Treinar detector** (30 a 60 min de processador).

## Segurança e recuperação

- Para e avisa (som, janela e, se configurado, Telegram/Discord) em: aviso de conta, atividade suspeita,
  tela de login, tela não reconhecida por mais de 2 min, falta de pokébolas com giro desligado.
- Tela desconhecida: tenta fechar, voltar e tocar no centro; na metade do limite reinicia o jogo.
- Tela presa além do tempo máximo: volta ao mapa (ou reinicia o jogo).
- Jogo fechado ou tela congelada: reabre o jogo e continua.
- MuMu caiu (ex.: tempo limite do driver de vídeo): espera o MuMu voltar; se estiver fechado, abre pelo
  `MuMuManager.exe`; se ficar "pronto" sem responder por 1 min, reinicia. Depois reconecta, reabre o jogo e
  o andar automático é religado. Máximo de 3 recuperações por hora (aba Geral); no modo observar só espera.
- Diálogos do PGSharp: "Parar Andar Automático?" → CANCELAR; "Parar/Pausar Andar Automático?" → voltar do
  Android (nunca PARAR/PAUSAR). Cada mudança na leitura do andar salva um print em `prints/andar_auto/`.
- Reides, ginásios, Equipe Rocket, pesquisas, notícias e pop-ups do PGSharp: fecha e volta ao mapa.

## Estatísticas

**Ver estatísticas** abre o painel: capturas, encontros, fugas, shinies, pokéstops, transferidos, ovos,
melhor IV, pokébolas restantes, tempo rodando, capturas por hora; histórico por dia com gráfico; lista
de shinies e de IV 100%; **Exportar CSV**.

## Ferramentas (janela Avançado)

| Botão | O que faz |
|---|---|
| Calibração | calibração de telas e elementos |
| Verificar ambiente | diagnóstico completo (MuMu, Tesseract, modelos, config) |
| Rotular prints | marcar Pokémon nos prints para o detector aprender |
| Treinar detector | treina o detector (bot parado) |
| Modo supervisor | bot sem janela, com supervisor (joga de verdade; a janela fecha) |

As mesmas ferramentas abrem pela linha de comando: `PokemonGO-BOT.exe --calibrar`, `--verificar`,
`--rotular`, `--treinar`, `--supervisor [--ate HH:MM]`.

## Desenvolvimento (rodar pelo código)

Pré-requisitos: Python 3.12, [Tesseract](https://github.com/UB-Mannheim/tesseract/wiki) com o idioma
português (`por.traineddata`) e o MuMu.

```
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy config.exemplo.json config.json
.venv\Scripts\python.exe verificar_ambiente.py
iniciar.bat
```

Atalhos: `iniciar.bat` (janela), `calibrar.bat` (calibração), `verificar.bat` (ambiente),
`testar.bat` (testes automáticos).

Gerar o pacote do Windows (precisa do Tesseract instalado, de onde ele copia o necessário):

```
.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.venv\Scripts\python.exe empacotamento\empacotar.py
```

O resultado fica em `dist/PokemonGO-BOT-vX.Y.Z-windows.zip`. Antes de gerar o `.zip`, o empacotamento roda
o `.exe` pronto com `src/autoteste.py`, que carrega tudo o que o bot usa ao jogar (PyTorch/torchvision,
as duas redes do detector, o ONNX e o Tesseract). Se algo falhar, o `.zip` não é gerado.

```
testar.bat
```

Os testes usam um simulador (telas sintéticas + dispositivo falso + relógio virtual) e exercitam a
máquina de estados de ponta a ponta: meta, teto, fugas, filtro com relaxamento, shiny, alertas,
recuperação, reabertura do jogo, modo observar (garante que nenhum toque é enviado), pokéstops e a
limpeza da caixa com confirmação.

### Estrutura

```
src/
  dispositivo.py        ADB: print, toque, arrasto, texto, abrir/fechar jogo
  visao/                catálogo de telas/elementos, calibração, reconhecimento, OCR
  bot/maquina.py        máquina de estados, recuperação e segurança
  bot/modulos/          captura, pokestops, caixa, bolsa, presentes, incubadora, companheiro, movimento
  iv.py, meta.py        regras de IV/transferência e ritmo da meta (lógica pura, testada)
  banco.py              histórico SQLite
  gui/                  janela principal, calibração, estatísticas
calibracao/             calibracao.json + recortes (versionados)
modelos/                detectores treinados que vêm prontos (copiados para dados/modelos)
empacotamento/          PyInstaller: empacotar.py gera o .zip do Releases
lancador.py             ponto de entrada do .exe
prints/, dados/         locais, fora do Git
```

`prints/`, `dados/` e `config.json` (que pode ter tokens) nunca vão para o Git.

## Licença

Copyright (C) 2026 Thiago Emanuel

Este programa é software livre: você pode redistribuí-lo e/ou modificá-lo sob os termos da
**GNU Affero General Public License versão 3** (AGPL-3.0), publicada pela Free Software Foundation.
Ele é distribuído na esperança de ser útil, mas **sem nenhuma garantia**. Texto completo em `LICENSE`.
Quem distribuir uma versão modificada (inclusive o .exe) precisa disponibilizar o código-fonte dela
sob a mesma licença. Componentes de terceiros e suas licenças: `AVISOS_DE_TERCEIROS.md`.
