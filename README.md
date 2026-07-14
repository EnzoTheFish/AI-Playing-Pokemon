# Agente autonomo para Pokemon FireRed

O projeto inicia o mGBA, recebe memoria e capturas da tela por um script Lua, pede uma acao a um agente e devolve o botao ao emulador. A comunicacao e bidirecional pela pasta `ipc`.

## Teste sem chave

1. Execute `py main.py` (ou `python main.py`) na raiz do projeto.
2. No mGBA, abra **Tools > Scripting**.
3. Na janela de scripts, use **File > Load script** e selecione `script/pokemon.lua`.

O terminal exibira `Conexao com o jogo estabelecida` e as acoes executadas. O modo local serve para comprovar leitura e controle; ele nao joga de forma inteligente.

O mGBA guarda o script na lista de recentes. Nas proximas execucoes, ele pode ser reaberto por **Tools > Scripting > File > Load recent script**.

## Ativar os agentes de IA

As configurações são independentes. Você pode preencher somente a chave que pretende testar ou preencher ambas e escolher o provedor em cada execução.

### OpenAI

1. Copie `.env.example` para `.env`.
2. Preencha `OPENAI_API_KEY`.
3. Execute `py main.py --agent openai`.

### DeepSeek

1. No mesmo `.env`, preencha `DEEPSEEK_API_KEY`.
2. Execute `py main.py --agent deepseek`.

Sem `--agent`, o modo `auto` prefere OpenAI quando as duas chaves existem, usa DeepSeek quando somente a chave DeepSeek existe e usa o agente local quando não encontra nenhuma chave. Para uma comparação controlada, informe sempre `--agent openai` ou `--agent deepseek`.

A OpenAI recebe o estado e a captura da tela. O endpoint Chat Completions atual da DeepSeek recebe o estado estruturado e o histórico de ações; a captura continua sendo gerada e fica disponível para futuras versões multimodais do provedor.

O adaptador DeepSeek usa JSON mode, valida a ação pelo mesmo contrato usado pela OpenAI e repete automaticamente uma vez caso o provedor devolva conteúdo vazio.

### Controle da introdução

Enquanto as coordenadas permanecem `(0,0)`, o sistema marca a fase como `title_intro_or_name`, bloqueia movimentos e usa um controlador local para pressionar `START` e `A`. Isso atravessa o título e os diálogos, seleciona as opções padrão e confirma a tela de nome sem gastar chamadas de API. Quando coordenadas reais aparecem, o controle volta ao agente escolhido.

O estado enviado aos agentes também informa se a posição e a imagem mudaram desde a última decisão. Assim, uma posição repetida deixa de ser interpretada automaticamente como movimento bem-sucedido.

O controlador espera a captura ficar estável antes de avançar cada diálogo. Na tela de nome, o agente faz uma única escolha criativa e o teclado é controlado localmente para apagar tentativas anteriores, digitar o nome e confirmar. Isso evita gastar uma chamada por letra ou por frame de animação.

A estabilidade considera somente a área semântica do texto ou do nome. Setas coloridas piscando, cursores e animações do cenário são ignorados, e a verificação rápida ocorre a cada 250 ms enquanto o jogo aguarda uma resposta.

Ao chegar à etapa de gênero da introdução, o agente também faz uma única escolha entre `boy` e `girl`; o controlador aplica a direção e confirma localmente. Essa escolha e a escolha de nome são decisões separadas.

O fluxo reconhece separadamente o menu `BOY/GIRL` e a tela `YOUR NAME?`, impondo a ordem `gênero detectado e confirmado -> nome escolhido -> nome digitado`. A confirmação final do nome envia dois pulsos separados de `START` e depois `A` sobre `OK`, garantindo liberação do botão entre eles. A escolha de gênero não usa mais uma contagem aproximada de diálogos, pois isso podia disparar cedo demais durante a fala do Professor Oak.

O teclado de nomes possui duas etapas registradas separadamente: primeiro o protagonista e depois o rival. A DeepSeek recebe um pedido específico para criar o nome do rival e é impedida de repetir o nome do protagonista. A seleção de gênero usa pulsos mais longos de direção e confirmação para evitar que o mGBA ignore o movimento até `GIRL`.

## Comandos uteis

```powershell
py main.py                    # abre o mGBA e escolhe o agente automaticamente
py main.py --agent rule       # teste local, sem API
py main.py --agent openai     # exige a chave no .env
py main.py --agent deepseek   # usa a chave e o modelo da DeepSeek
py main.py --no-launch        # conecta a um mGBA que ja esta aberto
py main.py --no-launch --once # envia uma unica decisao
```

Pressione `Ctrl+C` no terminal para parar. O controlador envia `WAIT` ao encerrar, garantindo que nenhum botao continue pressionado.

## Estrutura

- `main.py`: interface de linha de comando.
- `launcher.py`: caminhos portaveis e inicializacao do mGBA.
- `pokemon_agent/`: configuracao, agentes, IPC e loop principal.
- `script/pokemon.lua`: leitura da memoria e aplicacao dos botoes.
- `ipc/`: estado, tela e acoes trocados em tempo de execucao.

O contrato para novos agentes e a classe `Agent` em `pokemon_agent/agents.py`. Basta implementar `decide(state, history) -> Action` e registrar a implementacao em `create_agent`.
