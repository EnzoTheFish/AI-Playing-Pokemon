# AI Playing Pokémon

Um agente de LLM (Google Gemini) que joga Pokémon FireRed no emulador mGBA, olhando só
para a tela. Feito para pesquisa acadêmica com pouco custo: cada turno é registrado em
log, a execução pode ser retomada de onde parou e existe um teto de gasto por execução e
por mês.

## Como um turno funciona

1. O mGBA roda o jogo com o script `bridge/bridge.lua`, que abre uma conexão TCP local.
2. O Python tira um print da tela, lê a RAM (só para logs e métricas) e monta o prompt:
   objetivo atual, anotações do agente, resumo do passado e os últimos 15 turnos.
3. O Gemini responde chamando ferramentas: `press_buttons` (1 a 5 botões),
   `update_notes` (memória de longo prazo) e `set_goal` (objetivo atual).
4. Os botões são apertados no emulador, o turno é gravado e o ciclo recomeça.

No modo `puro` (padrão) o agente vê só a tela. No modo `assistido` ele recebe também
mapa, posição e time lidos da RAM.

A cada 25 turnos o agente resume o que aconteceu. A cada jogada, o programa compara a tela
antes e depois, só pelos pixels. Se as últimas 3 jogadas não mudaram a tela, ou se as últimas
12 só alternaram entre poucas telas, o agente recebe um aviso com a lista do que já tentou e
o pedido para anotar isso. Não há nenhuma dica do jogo: é o retorno que um humano teria só
de olhar.

## Estrutura

```
main.py                 linha de comando
config.toml             todas as configurações
bridge/bridge.lua       script do mGBA (servidor TCP: botões, prints, RAM, savestates)
agent/                  o agente (loop, Gemini, memória, logs, métricas, checkpoints)
prompts/system_v1.md    prompt do sistema (sem dicas do jogo)
scripts/                compilação do mgba-headless para Linux
tests/                  testes (pytest)
roms/                   sua ROM fica aqui (ignorada pelo Git)
runs/                   uma pasta por execução (ignorada pelo Git)
tools/                  mgba-headless compilado (ignorado pelo Git)
```

## 1. Teste rápido, sem chave e sem ROM

Precisa de Python 3.11 ou mais novo.

```
pip install -r requirements-dev.txt
python main.py --mock
pytest
```

`--mock` usa um emulador falso e uma LLM falsa. Serve para ver a pasta da execução em
`runs/` e conferir que tudo funciona antes de gastar qualquer coisa.

## 2. Chave do Gemini

1. Entre em https://aistudio.google.com com a sua conta Google e crie uma chave de API
   ("Get API key").
2. Copie `.env.example` para `.env` e cole a chave:

```
GEMINI_API_KEY=sua-chave-aqui
```

O `.env` é ignorado pelo Git. Nunca coloque a chave no `config.toml` nem em commits.

### Nível gratuito e créditos

- Sem cobrança ativada, o projeto usa o nível gratuito do Gemini, com limite de pedidos
  por minuto e por dia. O Google pode usar os dados do nível gratuito para melhorar os
  produtos dele; com cobrança ativada isso não acontece. Para esta pesquisa (prints de
  um jogo) isso costuma não ser problema, mas a decisão é sua.
- A cota diária do Gemini volta à meia-noite do horário do Pacífico, que é 05:00 em
  Fortaleza. Quando ela acaba, o agente salva um checkpoint e para (`stop_on_quota`).
- O plano Google AI Pro inclui US$ 10 por mês de crédito no Google Cloud para
  desenvolvedores. No AI Studio, procure "Claim Google Cloud Credits". Pelo que a
  página do Google diz, o resgate pede um perfil no Google Developer Program e uma conta
  de cobrança do Google Cloud. Confira no AI Studio se o plano universitário dá direito
  e quais são as condições antes de aceitar qualquer termo.
- Confira os limites do seu projeto em AI Studio > Usage, e ajuste
  `max_requests_per_minute` no `config.toml` para ficar abaixo deles.

### Modelo e custo

O padrão é `gemini-3.1-flash-lite` (US$ 0,25 por milhão de tokens de entrada e US$ 1,50
de saída, segundo a página de preços em dezembro de 2026). Antes de rodar, confira o
nome e o preço em https://ai.google.dev/gemini-api/docs/models e
https://ai.google.dev/gemini-api/docs/pricing, e atualize `model` e a tabela
`[llm.prices]` se mudaram. A tabela tem o preço de cada modelo, e o gasto e o teto de gasto
usam o preço do modelo que está rodando; um modelo que não está nela não roda. Também dá
para trocar só numa execução, inclusive ao retomar (no GitHub, o campo "modelo"):

```
python main.py --model NOME-DO-MODELO
python main.py --resume runs/PASTA --model NOME-DO-MODELO --more-cost 0.10
```

Ao retomar com outro modelo, o `config.json` da execução guarda a troca em `models`.

Estimativa grosseira: um turno usa alguns milhares de tokens de entrada (a imagem de
480x320 mais o texto), então 1000 turnos devem custar perto de US$ 1 a 2 no Flash-Lite.
O custo real de cada turno fica no log; confira depois das primeiras execuções.

## 3. A ROM

A ROM é sua e nunca vai para o Git. Use a sua cópia de Pokémon FireRed (EUA, versão 1.0,
código BPRE) e coloque em:

```
roms/firered.gba
```

Os endereços de RAM em `agent/ram.py` são dessa versão. Outra versão roda, mas as
métricas de mapa, time e insígnias vão sair erradas.

**Atenção:** a versão antiga deste repositório tinha a ROM e o emulador dentro do Git.
Este PR tira os dois da árvore, mas eles continuam no histórico. Se o repositório for
público ou ficar público, vale apagar do histórico com `git filter-repo` ou BFG. Isso
reescreve o histórico de todo mundo, então é uma decisão sua.

## 4. O emulador

O agente fala com o mGBA pela porta TCP 8888. Há três jeitos de rodar.

### Linux, servidor ou WSL: `headless` (recomendado)

Sem janela, roda o mais rápido possível e espera o agente a cada frame. O mGBA estável
(0.10) não tem esse modo com scripts, então o script compila o mGBA de desenvolvimento
numa versão fixa, com um pequeno patch para os prints funcionarem:

```
bash scripts/build_mgba_headless.sh --install-deps   # instala dependências com sudo apt
python main.py --smoke                               # testa a ponte, sem LLM
python main.py                                       # roda com o Gemini
```

Sem `--install-deps`, instale antes: `build-essential cmake git pkg-config
liblua5.4-dev libpng-dev zlib1g-dev libsqlite3-dev`. O binário vai para
`tools/mgba/bin/mgba-headless`.

`--smoke` grava `runs/smoke/antes.png`, `depois.png` e `recarregado.png` para você ver
que o print, os botões e os savestates funcionam.

### Windows com janela: `gui`

1. Baixe o mGBA 0.10.5 (ou mais novo) em https://mgba.io/downloads.html.
2. No `config.toml`, use `mode = "gui"` e coloque o caminho do executável em
   `gui_binary`, por exemplo `"C:/mGBA/mGBA.exe"`.
3. Rode `python main.py`. O mGBA abre com a ROM.
4. No mGBA, abra Tools > Scripting..., depois File > Load script e escolha
   `bridge/bridge.lua`. O agente espera até 5 minutos por isso e então começa.

No mGBA 0.11 ou mais novo, `gui_supports_script_flag = true` carrega o script sozinho.

Se o mGBA já estiver aberto com o script carregado, use `mode = "attach"` (ou
`--emulator attach`), e o agente só se conecta.

Nesse modo o jogo roda em tempo real (60 fps), então a execução é mais lenta que no
headless. Ainda não foi testado no Windows; veja as limitações abaixo.

## 5. Rodar na nuvem do GitHub, pelo celular

O repositório tem um workflow (`.github/workflows/agente.yml`) que roda o agente nas
máquinas do GitHub. Em repositório público isso não custa nada, e você começa e
acompanha tudo pelo navegador do celular, com o computador desligado. Cada rodada pode
durar até umas 5 horas.

### Uma vez só: os dois segredos

Os segredos ficam guardados no GitHub e nunca aparecem nos logs nem para quem vê o
repositório. Abra o github.com no navegador do celular (o app do GitHub não mostra essa
tela; se preciso, peça a "versão para computador").

1. No repositório, vá em **Settings > Secrets and variables > Actions > New repository
   secret**.
2. Crie `GEMINI_API_KEY` com a sua chave do Gemini.
3. Coloque a sua ROM no Google Drive (no app do Drive: **+ > Upload**). Pode ser o
   `.gba` ou um `.zip` com o `.gba` dentro.
4. No Drive, toque nos três pontos do arquivo > **Compartilhar** > em "Acesso geral"
   escolha **Qualquer pessoa com o link** > **Copiar link**.
5. Volte ao GitHub e crie o segredo `ROM_URL` com esse link.

Só quem tem o link baixa a ROM, e o link fica guardado como segredo. Depois dos testes
você pode voltar o compartilhamento para "Restrito" no Drive; aí as próximas rodadas
param no passo "Baixar a ROM" até você liberar de novo. Também funciona um link do
Dropbox ou qualquer link direto para o arquivo.

### Começar uma rodada

1. O workflow só aparece depois que este código estiver no branch `main`.
2. Abra a aba **Actions** > **Agente (Gemini)** > **Run workflow**.
3. Preencha e toque em **Run workflow**:
   - **turnos:** quantos turnos rodar agora (padrão 100)
   - **custo_max:** gasto máximo desta rodada em US$ (padrão 0,20)
   - **continuar:** marcado continua a última execução do checkpoint; desmarcado começa
     do zero
   - **minutos:** para sozinho, com checkpoint, depois desse tempo
   - **modelo** e **modo:** opcionais
   - **llm:** `mock` usa uma LLM falsa, sem custo, para testar o resto (o jogo é o de verdade; sempre começa do zero)
   - **publicar** e **diario:** página com vídeo e destaques no fim (veja abaixo)

### Acompanhar e ver os resultados

- Durante a rodada, abra o passo **Rodar o agente** para ver o progresso (uma linha a
  cada 10 turnos).
- No fim, a página da rodada mostra um resumo: turnos, gasto, onde o agente está,
  marcos, os últimos turnos com o motivo de cada um e as anotações do agente.
- Tudo o que foi gravado (logs, prints, métricas, savestates) fica no artefato
  `execucoes`, no fim da página, por 30 dias. A rodada seguinte baixa esse artefato e
  continua dele, então o teto mensal de gasto também segue valendo.
- Só uma rodada roda por vez; se você começar outra, ela espera a anterior acabar.

### Vídeo e destaques de cada rodada

Com **publicar** marcado (padrão), cada rodada termina com uma página em **Releases**
(link também no resumo da rodada), feita para abrir no celular:

- **gameplay.mp4:** o vídeo da sessão, 720x720, com a tela do jogo em cima e embaixo o
  turno, o que o agente disse, por que apertou cada botão e quais botões. Lugares novos
  e marcos aparecem numa faixa no topo. Os momentos em que ele pensa não entram, então
  o vídeo anda no ritmo do jogo.
- **Momentos:** os turnos mais interessantes (lugar novo, marco, objetivo novo, anotação,
  pergunta, saída de um travamento), cada um com o print, o que ele pensou e o que fez.
- **Perguntas que ele se fez** e **o que ele anotou**.
- **Diário:** com **diario** marcado, o Gemini escreve no topo um texto curto contando a
  sessão, citando frases reais do agente. Custa menos de 1 centavo e entra no teto mensal.
- **mosaico.png:** os prints dos destaques numa imagem só.

Os mesmos arquivos ficam no artefato `gameplay` da rodada. Para gerar no seu computador
(precisa do `ffmpeg`):

```
python scripts/make_showcase.py runs/PASTA                    # vídeo, destaques e mosaico
python scripts/make_showcase.py runs/PASTA --diario           # + diário escrito pelo Gemini
python scripts/make_showcase.py runs/PASTA --desde 101 --ate 200 --rapido 2
```

A gravação fica em `runs/PASTA/video/` (1 frame a cada 2, uns 2,5 MB por turno) e pode
ser desligada com `record_video = false` no `config.toml`. No GitHub ela não vai para o
artefato `execucoes`, só o vídeo pronto.

**Atenção:** num repositório público, qualquer pessoa vê os logs das rodadas, as páginas
em Releases e qualquer conta do GitHub baixa o artefato. Eles têm prints do jogo e o raciocínio do agente, mas
não a chave nem a ROM.

## 6. Rodar numa VM gratuita do Google Cloud

Útil para deixar rodando com o computador desligado. O nível "Always Free" do Google
Cloud inclui uma VM e2-micro por mês. Confira as condições atuais em
https://cloud.google.com/free antes de criar.

1. No console do Google Cloud, crie uma instância em Compute Engine:
   - região `us-west1`, `us-central1` ou `us-east1` (só essas entram no gratuito)
   - tipo `e2-micro`
   - Ubuntu 24.04 LTS, disco "Standard persistent disk" de até 30 GB
2. Entre por SSH (botão SSH no console) e crie 2 GB de swap, porque a e2-micro tem 1 GB
   de RAM e a compilação precisa de mais:

```
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon /swapfile
```

3. Instale e compile:

```
sudo apt update && sudo apt install -y python3-pip python3-venv tmux
git clone https://github.com/EnzoTheFish/AI-Playing-Pokemon.git
cd AI-Playing-Pokemon
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
bash scripts/build_mgba_headless.sh --install-deps
```

4. Envie a ROM do seu computador (comando rodado no seu computador, com o gcloud
   instalado; troque o nome e a zona da VM):

```
gcloud compute scp "Pokemon FireRed.gba" NOME-DA-VM:~/AI-Playing-Pokemon/roms/firered.gba --zone us-central1-a
```

5. Na VM, crie o `.env` com a chave (`nano .env`) e rode dentro do tmux, para continuar
   depois que você fechar o SSH:

```
tmux new -s pokemon
. .venv/bin/activate
python main.py --smoke
python main.py --max-turns 1000
```

Saia com `Ctrl+B` e depois `D`. Volte com `tmux attach -t pokemon`.

6. Quando a cota diária acabar, retome no dia seguinte, depois das 05:00 de Fortaleza:

```
python main.py --resume runs/NOME-DA-PASTA
```

O tráfego de saída gratuito da VM é limitado (1 GB por mês para a maioria dos
destinos). Cada print enviado ao Gemini tem uns 5 KB, então 1000 turnos dão uns 5 a 10
MB. Ainda assim, confira a fatura nas primeiras semanas.

## Comandos

```
python main.py                       # execução normal (config.toml)
python main.py --mock                # tudo falso, sem custo
python main.py --llm mock            # emulador de verdade, LLM falsa (testa o mGBA)
python main.py --smoke               # só testa a ponte com o mGBA
python main.py --max-turns 300 --max-cost 0.30 --label teste
python main.py --mode assistido      # agente recebe também dados da RAM
python main.py --resume runs/2026-12-16_101500_gemini-3.1-flash-lite
python main.py --resume runs/PASTA --more-turns 100 --more-cost 0.20   # mais 100 turnos a partir de onde parou
python main.py --max-minutes 60      # para com checkpoint depois de 60 minutos
```

`Ctrl+C` para com calma: termina o turno, salva um checkpoint e escreve o índice.

## Configuração (`config.toml`)

| Seção | Chave | O que faz |
|---|---|---|
| emulator | `mode` | `headless`, `gui`, `attach` ou `mock` |
| emulator | `rom` | caminho da sua ROM |
| emulator | `hold_frames`, `wait_frames` | quanto tempo cada botão fica apertado e a espera depois |
| emulator | `move_hold_frames` | quanto tempo as setas ficam apertadas (13: cada seta vira e anda um quadrado) |
| emulator | `start_savestate` | começar de um savestate seu |
| llm | `model` | nome do modelo do Gemini |
| llm | `[llm.prices]` | preço por milhão de tokens `[entrada, saída]` de cada modelo, usado no gasto e no teto |
| llm | `thinking_level` | raciocínio do modelo (`""` desliga) |
| llm | `max_requests_per_minute` | limite de pedidos por minuto |
| budget | `max_turns` | teto de turnos da execução |
| budget | `max_cost_usd` | teto de gasto da execução |
| budget | `monthly_cap_usd` | teto somado do mês (guardado em `runs/spend.json`) |
| budget | `stop_on_quota` | parar quando a cota diária acabar |
| budget | `max_minutes` | parar com checkpoint depois de N minutos (0 = sem limite) |
| agent | `mode` | `puro` (só a tela) ou `assistido` |
| agent | `history_turns`, `summary_every` | memória curta e frequência dos resumos |
| agent | `loop_repeat_threshold` | quantas telas iguais contam como travamento |
| agent | `change_threshold` | fração dos pixels que precisa mudar para a jogada contar como "mudou a tela" (0,005 = 0,5%) |
| agent | `still_turns` | jogadas seguidas sem mudar a tela antes do aviso (0 desliga) |
| agent | `circle_window`, `circle_max_screens` | avisa quando as últimas N jogadas só alternaram entre poucas telas (andando em círculo) |
| agent | `text_box_min` | se a caixa de texto fecha no meio das teclas, as que sobram não são apertadas (um A a mais reabriria a conversa); 0 desliga |
| agent | `text_settle_max_frames` | com a caixa de texto aberta, espera até esse tanto de frames o texto terminar de aparecer antes do print |
| agent | `grid` | desenha na imagem que o agente vê uma grade de quadrados (1 passo cada) e, na borda, a quantos passos cada coluna e linha está do personagem; o print salvo e o vídeo ficam sem a grade |
| run | `checkpoint_every` | checkpoint a cada N turnos (além dos marcos) |
| run | `save_frames` | salvar o print de cada turno |
| run | `record_video`, `record_every_frames` | gravar a gameplay para o vídeo |

## O que fica gravado

Cada execução cria `runs/AAAA-MM-DD_HHMMSS_modelo[_label]/`:

| Arquivo | Conteúdo |
|---|---|
| `config.json` | configuração usada, modelo, versão do prompt, commit do Git |
| `turns.jsonl` | uma linha por turno: print, raciocínio, ferramentas chamadas, botões, objetivo, RAM, tokens, custo, latência, erros |
| `frames/` | o print de cada turno (`000001.png`, ...) |
| `notes/` | anotações do agente a cada 100 turnos e no fim |
| `summaries.jsonl` | os resumos feitos a cada 25 turnos |
| `events.jsonl` | mapas novos, marcos, mudanças no time, insígnias, paradas, erros |
| `metrics.csv` | por turno: mapa, posição, mapas e quadrados visitados, time, insígnias, dinheiro, custo |
| `checkpoints/` | savestate + estado do agente, a cada 100 turnos e em cada marco |
| `video/` | a gameplay gravada (PNG), que vira vídeo com `scripts/make_showcase.py` |
| `showcase/` | vídeo, destaques e mosaico gerados por `scripts/make_showcase.py` |

E `runs/index.csv` tem uma linha por execução: modelo, prompt, modo, turnos, custo,
melhor marco, insígnias e motivo da parada. Os marcos acompanhados são: descer a escada,
sair de casa, pegar o inicial, Route 1, Viridian, Viridian Forest, Pewter e vencer o
Brock.

Todas as linhas são gravadas no disco na hora, então uma queda de energia perde no
máximo o turno em andamento.

## Testes

```
pytest
```

O teste de integração com o mGBA de verdade só roda com as variáveis:

```
MGBA_HEADLESS=tools/mgba/bin/mgba-headless POKEMON_ROM=roms/firered.gba pytest
```

## Limitações e o que ainda não foi testado

- Nenhuma chamada real ao Gemini foi feita (não havia chave). O cliente foi testado com
  respostas simuladas. Se o modelo recusar o campo de raciocínio, o cliente tenta de
  novo sem ele.
- O modo `gui` no Windows com o mGBA 0.10.5 não foi testado.
- Só o mapa do quarto do jogador (4,1) foi conferido rodando o jogo. Os outros
  números de mapa vêm do projeto de decompilação (pret/pokefirered) e podem precisar de
  ajuste.
- O desempenho numa e2-micro não foi medido.
- O workflow do GitHub Actions ainda não rodou de verdade (só os comandos dele foram testados aqui).
- Não foi confirmado se o tráfego para a API do Gemini conta no limite de saída
  gratuito da VM.

## Próximos passos

- Adaptadores para outros modelos (Ollama local, Claude) usando a mesma interface de
  `agent/llm.py`.
- Um painel para ver as execuções e comparar modelos e prompts pelo `runs/index.csv`.
