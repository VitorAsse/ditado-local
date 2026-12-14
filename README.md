# Ditado Local

Ditado e transformação de texto por voz no Windows, com processamento local usando
Faster Whisper e Ollama.

![Tela de regras permanentes do Ditado Local](assets/ditado-local.png)

## O que o aplicativo faz

- Segure `Ctrl + Espaço` para ditar em qualquer aplicativo.
- Selecione um texto e segure `Ctrl esquerdo + Alt esquerdo` para transformá-lo por voz.
- Escolha detecção automática ou fixe o idioma da transcrição.
- Cadastre correções de grafia para nomes, marcas e termos técnicos.
- Crie regras permanentes para preferências que devem valer em todas as ações.
- Crie skills acionadas por nome ou frase para fluxos específicos.
- Continue respostas do agente em um mini chat aberto pela aba `Histórico`.
- Anexe imagens, PDFs, DOCX e textos no modo agente pelo botão **Anexar**.
- Revise textos em português ou inglês preservando o idioma do rascunho; peça explicitamente quando quiser traduzir.
- Use CPU automaticamente quando a aceleração por GPU não estiver disponível.
- Mantenha um histórico local protegido pela conta atual do Windows.
- Sincronize opcionalmente correções, regras, skills e histórico entre PCs, com
  contas separadas e criptografia ponta a ponta.

Novas instalações não recebem regras, termos ou preferências pessoais do autor.

No agente, **Anexar** aceita até quatro arquivos por mensagem (20 MB por arquivo):
PNG, JPEG, WebP, BMP, PDF, DOCX e texto UTF-8/UTF-16, incluindo TXT, Markdown,
CSV, JSON e código. São até oito imagens/páginas e 24.000 caracteres extraídos por
mensagem, sujeitos ao limite de contexto; a conversa inteira aceita até oito
imagens/páginas e 12 MB de imagens codificadas. PDF é lido como texto e imagem de cada
página, inclusive quando escaneado; exige modelo com visão. Imagens são ajustadas
a até 2.048 pixels no maior lado; envie um recorte se os detalhes forem pequenos.
DOCX preserva texto, tabelas como parágrafos e imagens; gráficos/objetos incorporados
exigem exportação para PDF. Formatos, codificações ou tamanhos incompatíveis dão erro
sem envio parcial ou corte silencioso. Remova os anexos pelo botão **Remover anexos**.

O modelo recebe o conteúdo, não apenas o caminho. Anexos acompanham o histórico
protegido e sua sincronização cifrada quando habilitada, e continuam disponíveis
nos próximos turnos. Não há cópia dos arquivos originais: ficam o texto extraído e
as imagens normalizadas. A leitura visual pode falhar em texto ilegível; o agente
deve apontar incertezas. Ele não executa instruções ou código contidos nos anexos.

## Instalação rápida

### 1. Requisitos

- Windows 10 ou Windows 11 de 64 bits.
- Python 3.11 ou 3.12 disponível pelo comando `py` ou `python`.
- Microfone.
- Conexão com a internet durante a instalação e no primeiro download dos modelos.

Ollama é opcional para o ditado básico e necessário para revisão gramatical, regras,
skills e ações sobre texto selecionado. Se ele não estiver instalado, a aba Agente
explica o problema e oferece o botão **Instalar Ollama**. O aplicativo usa o WinGet
do Windows para instalar o pacote oficial, inicia o serviço local e baixa o modelo
padrão. Se o Ollama já estiver instalado ou faltar apenas o modelo, a ação muda para
**Iniciar Ollama** ou **Baixar modelo**.

Também é possível fazer a configuração manual pelo
[instalador oficial do Ollama](https://ollama.com/download/windows) e pelo comando:

```powershell
ollama pull qwen3.5:9b
```

### 2. Baixe e instale

Baixe o arquivo `DitadoLocal-<versão>.zip` na página de Releases, extraia e execute:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

Para uma GPU NVIDIA compatível, instale também as bibliotecas privadas de aceleração:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1 -EnableGpu
```

Depois da preparação inicial, confira se a interface mostra `CUDA • GPU`. Sem as
bibliotecas ou sem uma GPU compatível, o aplicativo usa Whisper Small na CPU.

O instalador habilita a inicialização automática com o Windows por padrão. Para
instalar sem esse comportamento:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1 -StartWithWindows:$false
```

O instalador cria um ambiente Python isolado em
`%LOCALAPPDATA%\faster-whisper`, preserva configurações existentes e adiciona
`Ditado Local` ao menu Iniciar e à pasta Inicializar.

## Como usar

### Ditado

1. Coloque o cursor no campo em que deseja escrever.
2. Segure `Ctrl + Espaço`.
3. Fale e solte `Espaço`.
4. O texto é copiado e, quando habilitado, colado se o campo original ainda estiver ativo e permitir edição.

Se você mudar de janela ou não houver um campo compatível para colar, uma pequena
notificação aparece no canto inferior direito: o resultado está na área de
transferência e pode ser colado com `Ctrl + V`. O aviso não tira o foco, desaparece
após oito segundos e também funciona para resultados do agente.

### Ativação por voz

Na aba **Ditado > Ativação por voz**, ligue o recurso para começar a gravar sem
teclado. Cada ação tem sua palavra, e as duas ficam escutando ao mesmo tempo:

- **Para ditar no app em foco** (padrão `Hey Jarvis`): funciona como `Ctrl + Espaço`.
- **Para falar com o agente** (padrão `Alexa`): abre o chat e envia a pergunta falada.
  Se houver texto selecionado no app em foco, ele entra no chat junto com a pergunta.
  Com o chat aberto, a palavra continua a mesma conversa; feche o chat para começar
  outra. Enquanto o agente responde, a palavra é ignorada.

Escolher para uma ação a palavra da outra troca as duas; `Desligado` desativa só
aquela ação.

**Frase personalizada:** escolha `Personalizado`, digite a frase no campo abaixo
(por exemplo `Ok computador`) e pressione `Enter`. Não há modelo treinado para ela:
falas curtas, de até 2,5 segundos e seguidas de uma pausa, são transcritas localmente
pelo mesmo Whisper do ditado e comparadas com a frase. Frases normais mais longas não
são transcritas. Use duas ou mais palavras ou sílabas fortes; a sensibilidade define
quanto a transcrição pode diferir. Fixar o idioma da transcrição deixa a detecção
mais rápida e precisa. Diga a palavra, espere o aviso `Ouvindo...` e fale. A gravação termina
sozinha depois de uma pausa de cerca de 1,2 segundo; `Esc` ou o botão `Cancelar`
descartam o áudio. Se nada for dito em seis segundos, a gravação é descartada.

- **Sensibilidade:** `Alta` aceita pronúncias menos claras e dispara por engano com
  mais facilidade; `Baixa` exige uma pronúncia mais clara.
- O menu da bandeja tem `Ativação por voz` para ligar ou desligar rapidamente.

Com o recurso ligado, o microfone fixo fica aberto enquanto o app está ocioso e o
Windows mostra o indicador de microfone em uso. O áudio é analisado em memória, só
neste PC, e nada é gravado até a palavra ser reconhecida. A escuta pausa durante
gravações, processamento e com a tela bloqueada. O detector usa cerca de 2% de um
núcleo do processador. Evite fones Bluetooth como microfone fixo: manter o
microfone aberto força o modo de chamada e piora o áudio do fone.

Na primeira ativação, os modelos openWakeWord (cerca de 3 MB) são baixados do
GitHub oficial do projeto e conferidos por SHA-256 em
`%LOCALAPPDATA%\faster-whisper\models\wakeword`. As preferências desta seção
sincronizam com a conta, como todas as outras.

### Dispositivos de som

Na aba **Ditado**, além do microfone fixo usado pelo Ditado, escolha a **saída de som
do Windows** e o **microfone padrão do Windows** usado por jogos e outros apps. Com
um nome escolhido, o Ditado torna esse dispositivo o padrão do Windows ao abrir, ao
mudar a opção e quando um dispositivo é conectado; `Não alterar` mantém a escolha do
Windows. Um dispositivo ausente é avisado e nada é trocado. As escolhas sincronizam
com a conta e valem nos seus outros PCs quando o dispositivo existir neles.

Prefira um microfone padrão que não seja Bluetooth. Quando um app (gravador de clipes,
chat de voz de jogo) abre o microfone de um fone ou caixa Bluetooth, o Windows muda o
dispositivo para o modo de chamada e o som do jogo pode sair mono, baixo ou sumir.
O Ditado só reinicia a lista de dispositivos de áudio quando o Windows informa
microfones diferentes, para não acionar esse modo ao gravar.

### Agente local

**Para abrir o chat:** pressione `Ctrl + Windows`. Se houver texto selecionado,
ele aparece no campo de mensagem, preservando as quebras de linha, **sem enviar**.
Você pode editar, acrescentar instruções e só depois clicar em `Enviar` ou usar
`Ctrl + Enter`. Sem seleção, o campo abre vazio. Se já houver um rascunho no chat,
a seleção é acrescentada ao final, preservando o que você escreveu.

Na aba **Agente > Atalho para abrir o Agente**, escolha ou digite outra combinação
e clique em **Salvar atalho**. A mudança vale imediatamente e acompanha sua conta
na nuvem. `Ctrl + Windows` aceita as teclas de ambos os lados, em qualquer ordem.
Você também pode escolher `F8` ou combinações como `Ctrl + Shift + Enter`.
Se a combinação estiver ocupada, o app avisa e mantém o atalho anterior ativo.
O menu da bandeja também tem `Nova conversa com o agente`. `Ctrl + Espaço`
continua sendo o atalho de ditado, e `Ctrl + Alt` continua sendo o agente por voz.

Você também pode clicar em `Falar`, falar seu pedido e clicar em `Parar e enviar`.
Você pode continuar por voz ou texto.
Fechar a janela durante a gravação desliga o microfone. As respostas ficam no chat,
sem colar em outro aplicativo, e a conversa é salva no histórico e sincronizada
quando a conta está conectada.

**Para agir sobre uma seleção:**

1. Selecione um texto.
2. Segure apenas `Ctrl esquerdo + Alt esquerdo`.
3. Diga algo como `deixe mais curto` ou `transforme em uma lista`.
4. Solte uma das teclas.
5. Quando a primeira resposta ficar pronta, clique em `Continuar no chat` no overlay.
6. Digite os próximos ajustes no mini chat e use `Ctrl + Enter` ou `Enviar`, ou clique em `Falar`.
7. Clique em `Copiar resposta` quando estiver satisfeito.

A captura da seleção começa ao acionar o atalho, sem esperar soltar Ctrl ou Alt.
Quando aparecer **Seleção capturada**, você pode desfazer a seleção, usar o mouse
ou mudar de janela: o agente continua trabalhando com a cópia inicial. O aplicativo
usa a seleção exposta pela acessibilidade do Windows e, em campos de texto nativos,
a cópia nativa. Se o aplicativo de origem não disponibilizar a seleção, ele avisa
sem usar um texto antigo da área de transferência. A colagem não reabre nem
traz a janela anterior para frente.

O atalho `Ctrl + Alt` fala com o agente local: com seleção, ele age sobre o texto; sem
seleção, responde no mini chat. Pedidos de tarefa, reunião, lembrete ou agenda vão ao Fynd
quando ele está conectado (veja "Tarefas no Fynd").
O atalho do chat abre o chat para editar a seleção ou começar sem texto. Se o overlay já tiver desaparecido, use
`Histórico` > `Continuar` ou a opção `Conversar com o agente` na bandeja. O mini chat
não cola automaticamente uma nova versão em outro aplicativo.

Ao redigir mensagens a partir de conversas, o agente recebe orientações para
preservar o motivo do contato, encaminhamentos relevantes e a perspectiva de quem
envia, com tom natural de comunicação interna. Contexto e pedido devem ficar em
parágrafos curtos separados por uma linha em branco. Pedidos explícitos de outro
formato continuam valendo. Na aba Agente, informe seu nome e aliases para reconhecer
suas falas; a identificação é opcional e acompanha sua conta na nuvem.
O harness separa pedido, fonte, identidade, destinatário, idioma e formato.
Mensagens novas com vários participantes e identidade conhecida recebem uma preparação
local de contexto antes da redação. Outras tarefas usam uma geração. Verificações
objetivas podem solicitar um único reparo; quebras de parágrafo usam formatação que
preserva as palavras. Não há revisão geral automática de cada resultado.
Pedidos e históricos longos demais são recusados antes da geração, sem cortes silenciosos.
A qualidade semântica depende do modelo local: essas verificações não garantem autoria,
atribuição ou fidelidade em todos os casos. Veja [o contrato do harness](docs/AGENT_HARNESS.md).

Para abrir somente o mini chat sem mostrar a janela principal, clique com o botão
direito no ícone do Ditado Local na bandeja e escolha `Conversar com o agente`.

Agente e transcrição seguem uma regra global de escrita natural: não usar
travessões ou hífens como separadores no meio das frases. A normalização funciona
também com a revisão gramatical desligada ou indisponível. Listas, palavras
compostas, intervalos numéricos, links, código e JSON preservam sua pontuação.

### Tarefas no Fynd

O modo agente continua sendo o agente geral: melhorar texto, perguntar, escrever. Com a
conta do Fynd conectada (aba `Agente`, bloco `Fynd`, botão `Conectar`), o pedido que é
claramente de tarefa, reunião, lembrete ou agenda vai ao mesmo assistente do app do Fynd,
sem precisar dizer "Fynd": "anota duas reuniões hoje, uma às duas e outra às três", "me
lembra de ligar pro contador amanhã às 10", "o que eu tenho pra hoje?", "conclui a tarefa
do contador", "marca uma call com o João quinta às 3". Pedidos para guardar algo também vão:
"anota pra eu comer salada hoje de noite", "anota aí que preciso comprar ração", "não deixa
eu esquecer de pagar o contador sexta", "coloca pra eu ligar pro João amanhã". Frases de
obrigação com data ("preciso pagar o boleto amanhã") passam por um classificador local.

O resto fica no agente local (Ollama), inclusive pedidos de escrita que citam reunião ou
tarefa ("escreve um e-mail chamando o time pra reunião de sexta"). Com seleção,
"transforma isso em tarefa" vai ao Fynd com a seleção junto (até 2000 caracteres).
"Fynd" em qualquer posição ("anota ... no Fynd") manda ao Fynd, mesmo com seleção; no
começo do pedido a palavra é retirada. O Whisper costuma escrever `Find`, `Fin` ou `Faind`.

O interruptor "Mandar pedidos do agente ao Fynd sem dizer Fynd" (ligado por padrão)
controla isso. Desligado, só vai ao Fynd o pedido que começa com "Fynd". Sem conta
conectada, nada é enviado: um pedido de tarefa mostra "Conecte o Fynd nas configurações
para eu criar tarefas.", e o resto continua no agente local. O agente local nunca mostra
que anotou, salvou, criou, agendou ou que vai lembrar: essa resposta é descartada e o pedido
original vai ao Fynd; sem Fynd, ou se ele falhar, aparece que nada foi salvo.

A resposta aparece no mini chat. Enquanto ele estiver aberto, as mensagens digitadas ou
faladas nele vão para o Fynd. Pelo atalho, continuam com o Fynd a resposta a uma
confirmação ("sim") e respostas curtas como "desfaz" ou "muda pra 15h"; outros pedidos
voltam ao agente local. Fechar o mini chat encerra a
conversa. O Fynd escolhe o workspace (Agencify por padrão; "no pessoal" muda), a data e
o título.
`Abrir no Fynd`, no mini chat e no aviso flutuante, abre a tarefa citada na resposta
no app do Fynd instalado pelo Chrome; sem o app, abre no navegador. Só links do próprio
Fynd são abertos.

A conexão usa OAuth com PKCE pelo navegador; o Ditado aparece no Fynd como o aparelho
"Ditado Local". Os tokens ficam no Cofre de Credenciais do Windows, entrada
`fynd@DitadoLocal`, nunca em configuração, histórico, log ou sincronização.
`Desconectar` revoga o acesso e apaga a entrada.

### Correções sem abrir a janela principal

Selecione uma palavra ou frase e use `Ctrl + clique direito`. Clique em
`Adicionar correção`, digite a grafia correta e pressione `Enter`. O formulário
fecha e o app tenta substituir a seleção original no campo editável. Se a seleção
mudou, o texto é somente leitura ou o aplicativo não permite verificar o campo,
a correção fica salva e a grafia correta é copiada, com um aviso.
`Esc` fecha
sem salvar. Você também pode usar o ×, o botão Cancelar ou clicar fora do
formulário para desistir. O clique direito normal continua pertencendo ao aplicativo de origem.

Em **Correções > Correção rápida**, escolha outro gesto com Ctrl, Shift ou Alt,
ou desative o recurso. A alteração vale imediatamente e acompanha a conta na
nuvem. O cadastro usa o mesmo dicionário e a mesma sincronização da aba Correções.
Quando estiver offline, fica salvo no PC até a próxima sincronização.

A captura do mini agente e da correção rápida tenta a acessibilidade e, se
necessário, a cópia normal do aplicativo, aguardando a liberação das teclas.
Uma cópia sem seleção não reutiliza o conteúdo anterior da área de transferência.
A substituição automática exige confirmar o campo editável e a seleção original.
Se ela não estiver disponível, o formulário permite colar a forma errada
manualmente; não reutiliza texto antigo da área de transferência.

### Regras permanentes

Regras são preferências sempre ativas, aplicadas na geração. Um pedido explícito de
idioma ou formato prevalece temporariamente sem alterar as preferências salvas.

Exemplos:

- `Preserve o idioma do texto, exceto quando eu pedir uma tradução.`
- `Não altere números, URLs ou nomes próprios.`
- `Mantenha um tom direto e evite linguagem promocional.`

As regras ficam no perfil do usuário, são sincronizadas quando há conta conectada
e não fazem parte do código.
Use regras apenas para preferências que devem valer em todas as conversas.

### Skills

A aba Skills inclui **Adicionar skills padrão**, uma biblioteca de 18 tarefas e
complementos genéricos distribuída com o aplicativo: planilhas, n8n, cron, código,
JSON, regex, HTTP/cURL, Git, prompts, listas, comunicação, copy e inglês.
A adição é opcional e respeita o limite de 30 skills por perfil. O botão só adiciona
IDs e nomes ausentes: não substitui versões pessoais, não reativa skills pausadas
e não atualiza instruções já importadas. Se faltar espaço, nada é importado.
Cada cópia pode ser editada, pausada ou excluída normalmente e sincroniza criptografada
na conta conectada. Atualizar o aplicativo não sobrescreve as cópias no perfil.
Contextos de empresas e instruções pessoais não fazem parte da biblioteca pública.

Skills são comportamentos ativados por nome ou frase. Use quando uma regra não deve
ser aplicada o tempo todo, como formatação de resumo semanal ou resposta profissional.
Sem um gatilho correspondente, nenhuma skill é adicionada ao agente generalista.
Até quatro skills podem ser carregadas por pedido, incluindo tarefas e complementos
de contexto ou estilo. Gatilhos distintos podem combinar várias tarefas. Quando tarefas
disputam o mesmo trecho do pedido, o agente não escolhe entre elas; diga
`Use a skill <nome>` para escolher, ou nomeie explicitamente as skills desejadas.
O limite é de quatro skills e 8.000 caracteres nas instruções somadas; excesso gera
um aviso antes da geração, sem cortar instruções. As regras e metadados continuam
sujeitos ao limite combinado de 12.000 caracteres e ao orçamento geral do modelo.
Gatilhos são reconhecidos no pedido, não no texto selecionado; não há identificação
semântica de projeto nem resolução automática de instruções contraditórias.
Tipo, formato padrão, instruções e gatilhos podem ser editados na aba Skills e são
sincronizados. Em uma continuação, a tarefa ativa é mantida até outra ser solicitada;
editar, pausar ou excluir uma skill é respeitado no próximo turno. Pedir apenas um
complemento preserva as skills anteriores, respeitando o teto de quatro; solicitar
uma nova tarefa substitui a combinação. Para remover complementos acumulados,
inicie uma nova conversa ou solicite a tarefa e os complementos desejados novamente.

### Nuvem e múltiplas contas

A aba `Nuvem` conecta um projeto Supabase dedicado, cria ou acessa uma conta e
sincroniza os dados automaticamente. Cada usuário possui um perfil isolado; o mesmo PC
pode guardar mais de uma conta e alternar entre elas. No primeiro acesso é exibida uma
chave de recuperação que deve ser guardada fora do computador.

O recurso exige que o responsável pelo aplicativo provisione o schema e informe a
Project URL e uma chave publicável. Veja o guia completo em
[`docs/CLOUD_SYNC.md`](docs/CLOUD_SYNC.md).

Um projeto existente também pode ser configurado por um terminal protegido:

```powershell
powershell -File .\scripts\configure-supabase-secure.ps1
```

O Personal Access Token é lido como `SecureString`, permanece apenas na memória do
processo e não é armazenado. O aplicativo recebe somente a URL e a chave publicável.

## Idiomas

O aplicativo oferece detecção automática e seleção explícita de português, inglês,
espanhol, francês, alemão, italiano e árabe. O Faster Whisper aceita outros códigos de
idioma por configuração manual.

## Privacidade

- O áudio é transcrito localmente.
- O texto e os turnos enviados ao agente usam o endpoint local do Ollama por padrão.
- Ao continuar uma conversa, o texto original e as respostas anteriores são reenviados
  ao mesmo endpoint para manter o contexto.
- O histórico é criptografado com a proteção de dados da conta atual do Windows.
- Quando a nuvem é ativada, textos são cifrados com AES-256-GCM antes do envio; áudio
  bruto e configurações de hardware continuam somente no dispositivo.
- A captura de textos copiados por outros aplicativos começa desativada.
- Não existe telemetria no aplicativo.
- PyPI e Hugging Face são acessados para baixar dependências e modelos.
- A ativação por voz começa desligada; ligada, analisa o microfone localmente sem
  gravar nem enviar áudio. Seus modelos vêm do GitHub do openWakeWord.
- O Supabase é acessado somente depois que uma conexão é configurada na aba `Nuvem`.
- Com o Fynd conectado, vai ao Fynd o texto transcrito dos pedidos do modo agente que são
  de tarefa, reunião, lembrete ou agenda, ou que citam o Fynd (mais a seleção, quando o
  pedido se refere a ela). O resto fica no Ollama. O áudio nunca sai do computador, e o
  ditado comum continua 100% local. Com o
  interruptor "Mandar pedidos do agente ao Fynd sem dizer Fynd" desligado, só vão os
  pedidos que começam com "Fynd" e a continuação de uma conversa com ele. Sem conta
  conectada, nada é enviado.

Se `DITADO_OLLAMA_URL` apontar para outra máquina ou serviço, o texto será enviado para
esse destino. O usuário é responsável pela privacidade desse endpoint.

## Configuração

O arquivo é criado em:

```text
%LOCALAPPDATA%\faster-whisper\config.json
```

Consulte [`config.example.json`](config.example.json) para ver a estrutura sem dados
pessoais.

Com uma conta conectada, as preferências ativas ficam em
`%LOCALAPPDATA%\faster-whisper\profiles\<id-da-conta>\config.json`.
Encerre o aplicativo antes de editar manualmente e abra novamente para aplicar
mudanças de modelo, quantização, vocabulário ou permanência do agente.

Variáveis opcionais:

| Variável | Padrão | Finalidade |
| --- | --- | --- |
| `DITADO_OLLAMA_URL` | `http://127.0.0.1:11434/api/chat` | Endpoint compatível com a API de chat do Ollama |
| `DITADO_OLLAMA_MODEL` | `agent_model` da configuração, inicialmente `qwen3.5:9b` | Modelo local usado para revisão e ações |

`agent_keep_alive` mantém o modelo preparado no Ollama (padrão `5m`). O agente usa
uma geração direta sobre a seleção original, sem substituir a conversa por um resumo
intermediário. A validação pode pedir uma correção adicional quando detecta uma falha.
O modo de raciocínio interno fica desativado para reduzir a demora. Em máquinas com
menos memória, `agent_model` pode ser `qwen3.5:4b` após baixar esse modelo.

Para ditado em português com vocabulário técnico, selecione Português e preencha
`transcription_vocabulary` com uma lista de grafias, por exemplo
`["pull request", "webhook", "refresh token"]`. São dicas de reconhecimento;
substituições obrigatórias continuam na lista de correções. Desativar a revisão
gramatical evita uma chamada adicional ao agente em cada ditado. A revisão opcional
recusa mudanças detectáveis em negações, números, ambientes e termos protegidos.

## GPU

O projeto fixa `ctranslate2==4.4.0` para manter compatibilidade com CUDA 12 e cuDNN 8.
Sem as bibliotecas NVIDIA compatíveis, o aplicativo utiliza automaticamente o modelo
Whisper Small em CPU com quantização INT8.

Os binários de CUDA, cuDNN e os pesos dos modelos não são incluídos no repositório.

Para instalar as bibliotecas privadas do aplicativo, use `install.ps1 -EnableGpu`.
Em uma instalação existente, com o aplicativo fechado:

```powershell
& "$env:LOCALAPPDATA\faster-whisper\.venv\Scripts\python.exe" .\scripts\install-gpu.py
```

O instalador verifica SHA-256 de wheels oficiais NVIDIA e guarda DLLs e licenças em
`%LOCALAPPDATA%\faster-whisper\gpu-libs`, sem alterar o driver ou o PATH global.
`transcription_compute_type` aceita `float16` (padrão) ou `int8_float16` para reduzir
o uso de memória da GPU. Verifique a qualidade com seus áudios antes de trocar.

O arquivo local `runtime-DitadoLocalFasterWhisper.json` registra o backend efetivo, prontidão e os
tempos da última transcrição. Não contém áudio, texto ou prompts e não é enviado
à nuvem. Se aparecer `degraded: true`, o aplicativo está usando o fallback em CPU.

## Desenvolvimento

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock
.\.venv\Scripts\python.exe -m unittest discover -v
.\.venv\Scripts\pythonw.exe .\ditado_local.pyw
```

Para montar o arquivo de uma Release:

```powershell
powershell -File .\scripts\package-release.ps1 -Version 0.4.8
```

## Licença

O código do Ditado Local usa a [licença MIT](LICENSE). Bibliotecas e modelos mantêm
suas próprias licenças, relacionadas em
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

Contribuições são bem-vindas. Leia [`CONTRIBUTING.md`](CONTRIBUTING.md).
