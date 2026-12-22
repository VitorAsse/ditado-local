# Changelog

Todas as alterações relevantes serão documentadas neste arquivo.

## 0.4.25 - 2026-12-22

- Correção rápida troca o texto na hora: salvar não redesenha mais a lista inteira, que
  travava a tela por segundos com muitas correções.
- A troca no lugar funciona quando a seleção é lida pela área de transferência e preserva
  o espaço que o duplo clique inclui.
- Sem nada selecionado, a última ocorrência inteira da forma errada no campo em foco é
  localizada e substituída.
- A dica de grafia enviada ao Whisper respeita o limite do modelo; antes, as correções
  mais novas eram descartadas em silêncio.

## 0.4.24 - 2026-12-14

- Pedido para guardar algo vai ao Fynd sem dizer "Fynd": "anota pra eu comer salada hoje
  de noite", "anota aí que...", "não deixa eu esquecer de...", "coloca pra eu...",
  "registra que preciso...", "..., anota". Frases de obrigação com data sem pedido
  explícito ("preciso pagar o boleto amanhã") passam por um classificador local de saída
  fechada; se ele falhar ou demorar, o pedido fica no agente local.
- O agente local nunca mostra que anotou, salvou, criou, agendou ou que vai lembrar. Essa
  resposta é descartada e o pedido original vai ao Fynd; sem Fynd conectado, ou se ele
  falhar, aparece que nada foi salvo. Rascunhos de texto podem dizer "anotei seu pedido".
- Perguntas, ideias e reescrita de texto continuam no agente local.

## 0.4.23 - 2026-12-14

- Pedidos de tarefa, reunião, lembrete ou agenda vão ao assistente do Fynd sem precisar
  dizer "Fynd" ("anota duas reuniões hoje, uma às duas e outra às três"). O modo agente
  continua sendo o agente geral: melhorar texto, perguntar e escrever ficam no agente
  local. "Fynd" em qualquer posição do pedido manda ao Fynd.
- No mini chat do Fynd aberto, o atalho só continua com ele a confirmação ("sim") e
  respostas curtas ("desfaz", "muda pra 15h"); outros pedidos voltam ao agente local.
- Privacidade: com o Fynd conectado, o texto transcrito desses pedidos vai ao Fynd. O áudio
  nunca sai do computador e o ditado comum continua local. O interruptor "Mandar pedidos do
  agente ao Fynd sem dizer Fynd" (ligado por padrão) volta à regra antiga do gatilho.
- Sem conta conectada, nada é enviado: pedido de tarefa mostra "Conecte o Fynd nas
  configurações para eu criar tarefas." e o resto continua no agente local.
- Se o agente local pedir detalhes de uma tarefa ou disser que gravou, o pedido é reenviado
  ao Fynd. Uma resposta que só repete o pedido nunca aparece como resposta.
- O atalho do agente funciona sem texto selecionado, em vez do erro "Não consegui ler uma
  seleção"; sem Fynd, a resposta do agente local abre no mini chat.

## 0.4.22 - 2026-12-13

- Pedido de tarefa sem "Fynd" ("me lembra de ligar pro contador amanhã", "o que eu tenho
  pra hoje?") não passa mais pelo agente local, que não grava nada no Fynd e podia responder
  "anotado" sem criar tarefa. O Ditado avisa que nada foi salvo e sugere repetir começando
  com "Fynd". O pedido continua no computador. Uma resposta do agente local que afirme ter
  criado, concluído ou mudado tarefa também é trocada por esse aviso.
- Testes garantem que a resposta do Fynd aparece no mini chat exatamente como veio e que o
  "sim" de uma confirmação vai ao Fynd mesmo com texto selecionado.

## 0.4.21 - 2026-12-11

- O pedido falado no modo agente vai para a área de transferência antes de seguir ao
  agente local ou ao Fynd. Se o agente falhar, basta colar com Ctrl+V para não perder o
  prompt. Vale também para a voz dentro do mini chat, mesmo que ele tenha sido fechado.
  A cópia acontece depois da leitura da seleção, que também usa a área de transferência.

## 0.4.20 - 2026-12-08

- Tarefas no Fynd pelo modo agente: comece o pedido com "Fynd" ("Fynd, adiciona ligar
  pro contador amanhã às 10", "Fynd, o que eu tenho pra hoje?", "Fynd, desfaz") e a
  resposta aparece no mini chat, sem precisar de seleção. As próximas mensagens da
  conversa vão para o Fynd até o mini chat fechar.
- Bloco Fynd na aba Agente para conectar (OAuth com PKCE pelo navegador) e desconectar.
  Os tokens ficam no Cofre de Credenciais do Windows.
- Botão `Abrir no Fynd` no mini chat e no aviso flutuante abre a tarefa citada na
  resposta no app do Fynd instalado pelo Chrome (ou no navegador, sem o app). O aviso
  mostra a primeira frase da resposta, sem link, cortada em palavra inteira.
- Privacidade: só pedidos com o gatilho do Fynd, ou a continuação de uma conversa com
  ele, saem do computador, e só com a conta conectada, como texto. O áudio continua
  local.

## 0.4.19 - 2026-11-24

- O modelo do agente passa a ser liberado do Ollama após 5 minutos sem uso em
  instalações novas (antes 2 horas). Com o padrão antigo, cada uso do agente
  mantinha cerca de 6 GB de memória de vídeo e 9 GB de memória reservada presos
  por duas horas. A primeira resposta depois de uma pausa pode levar alguns
  segundos a mais, enquanto o modelo é recarregado.
- Quem já tem o Ditado instalado mantém o valor salvo; para mudar, ajuste
  `agent_keep_alive` na configuração.

## 0.4.18 - 2026-11-17

- Ctrl+Espaço não fica mais preso quando a nuvem está inacessível. Cada falha da
  sincronização automática recriava todas as listas de configurações e travava o
  app por 3 a 9 segundos a cada 30 s; o atalho esperava na fila e o ditado falhava.
- Falhas que não alteraram nada no PC não recriam mais as telas; tentativas
  seguidas sem sucesso se espaçam de 30 s até 10 min; as listas pesadas só são
  recriadas com a janela do Ditado aberta.

## 0.4.17 - 2026-11-08

- A colagem automática espera até 1,5 s o Ctrl (e demais modificadores) ser
  solto antes de enviar Ctrl+V. Antes, se o Ctrl do atalho ainda estivesse
  pressionado quando a transcrição terminava, o texto ficava só copiado.

## 0.4.16 - 2026-10-24

- Ctrl+Espaço confere se o Ctrl está realmente pressionado antes de ditar. Jogos
  e apps em tela cheia que engolem a soltura do Ctrl não fazem mais o Espaço
  sozinho abrir o microfone e silenciar o som.

## 0.4.15 - 2026-10-23

- Frase de ativação personalizada para ditar e para o agente: falas curtas
  seguidas de pausa são transcritas localmente e comparadas com a frase digitada,
  sem modelo treinado. Frases longas não são transcritas.
- A palavra do agente envia ao chat o texto selecionado no app em foco, junto com
  a pergunta falada, inclusive para continuar a conversa aberta.
- Escolha da saída de som e do microfone padrão do Windows na aba Ditado; o Ditado
  mantém esses dispositivos como padrão e avisa quando estão ausentes.
- O PortAudio só é reiniciado quando o Windows informa microfones diferentes,
  em vez de a cada gravação, evitando acionar o modo de chamada de caixas e
  fones Bluetooth.
- Todas as preferências sincronizam com a conta: 24, incluindo ativação por voz e
  dispositivos. Preferência nunca escolhida em um PC atualizado não substitui a
  escolha feita em outro.

## 0.4.14 - 2026-10-23

- Ativação por voz com uma palavra para cada ação: por padrão `Hey Jarvis` dita
  no app em foco e `Alexa` fala com o agente, as duas escutadas ao mesmo tempo.
  `Desligado` desativa uma ação; escolher a palavra da outra troca as duas.
- A palavra do agente continua a conversa do chat aberto em vez de abrir uma
  nova e perder o contexto; fechar o chat começa outra conversa. Durante a
  resposta do agente, a palavra é ignorada com aviso.
- A configuração de palavra única da 0.4.13 é convertida automaticamente,
  mantendo a palavra escolhida na mesma ação.

## 0.4.13 - 2026-10-23

- Ativação por voz opcional na aba Ditado: `Hey Jarvis` ou `Alexa` iniciam o
  ditado ou uma pergunta ao agente, com fim automático após uma pausa, `Esc` ou
  `Cancelar` para descartar e descarte quando nada é dito. Começa desligada.
- Detecção local com modelos openWakeWord em onnxruntime, baixados na primeira
  ativação e verificados por SHA-256. A escuta pausa durante gravações,
  processamento e com a tela bloqueada, e reabre o microfone com espera crescente
  após falhas. Preferências ficam no dispositivo, sem mudar as 16 sincronizadas.

## 0.4.12 - 2026-09-27

- Revisões preservam o idioma português ou inglês do rascunho independentemente
  do idioma do comando; continuações mantêm o idioma da última versão e pedidos
  explícitos de tradução continuam prevalecendo.
- Botão Anexar no agente para imagens, PDF inclusive escaneado, DOCX e textos.
  O modelo recebe texto e imagens reais; os anexos acompanham o histórico protegido
  e sua sincronização cifrada para perguntas seguintes.
- Verificação de suporte a visão, orçamento de contexto visual, limites explícitos
  e erros sem cortes silenciosos. Até quatro arquivos por mensagem, 20 MB por
  arquivo, 24.000 caracteres extraídos por mensagem, oito imagens/páginas e 12 MB
  de imagens codificadas por conversa. Imagens normalizadas a até 2.048 pixels.
- DOCX com gráficos ou objetos incorporados exige exportação para PDF. Leitura
  visual depende da legibilidade do material; detalhes incertos não são garantidos.
- Dependência pypdfium2 5.13.0 adicionada ao instalador com hashes fixados.
  Sem migrações de banco ou novas variáveis de ambiente.
- 247 testes locais aprovados e leitura real de imagem, PDF escaneado e TXT no
  Ollama validada; envio pela interface instalada confirmou código e cor da imagem.

## 0.4.11 - 2026-09-24

- Mensagens do usuário e do agente permitem selecionar trechos com o mouse
  e copiá-los com Ctrl+C, mantendo o conteúdo protegido contra edição.
- Altura das mensagens acompanha a quebra de linha e a largura da janela;
  a roda do mouse continua rolando a conversa. Copiar resposta mantém a cópia integral.
- Teste de seleção parcial, cópia e proteção contra edição nos dois tipos de mensagem.
- Sem migrações ou novas variáveis de ambiente. Arraste real com o mouse ainda
  não validado: controle visual interrompido pelo usuário.

## 0.4.10 - 2026-09-24

- Identificadores como `$json` e conteúdo de expressões, código e templates
  deixam de ser confundidos com instruções de formato JSON para a resposta.
- Conversas livres preservam o pedido literal, inclusive em continuações,
  com orientação para editar o material fornecido mantendo sua sintaxe.
- Mensagens de erro com quebra de linha e espaço próprio, preservando os
  botões de envio e cópia; falhas conhecidas mostram o motivo específico.
- Testes de regressão para expressões, pedidos explícitos de JSON e continuação.
- Sem migração de dados ou novas variáveis de ambiente. Validação visual final
  da janela instalada pendente; geração real no Ollama e testes automatizados aprovados.

## 0.4.9 - 2026-09-23

- Combinação de até quatro skills por pedido, incluindo tarefas e complementos,
  com teto de 8.000 caracteres nas instruções somadas e aviso antes da geração
  quando um limite é excedido, sem cortes silenciosos.
- Tarefas com gatilhos distintos podem trabalhar juntas; gatilhos sobrepostos
  continuam exigindo escolha explícita. Ajustes complementares preservam as
  skills da conversa, dentro do limite.
- Biblioteca pública com 18 skills genéricas de automação, planilhas, código,
  dados, comunicação, copy e inglês, adicionável pela aba Skills.
- Importação atômica que preserva versões pessoais e skills pausadas, respeita
  o limite de 30 por perfil e mantém a sincronização criptografada existente.
- Guia de ativação incluído no pacote e checksum SHA-256 publicado com o ZIP.
- Novas instalações continuam sem identidade ou contextos pessoais; nenhuma
  migração de banco ou nova variável de ambiente é necessária.

## 0.4.8 - 2026-09-23

- Corrigida a seleção de microfone após conectar ou desconectar dispositivos:
  a lista de áudio é atualizada antes de gravar, preservando o microfone escolhido.
- Evita abrir o microfone Bluetooth no lugar da webcam por reutilização de índice,
  situação que podia alterar a qualidade da música durante a gravação.
- Microfone salvo indisponível agora gera aviso, sem trocar automaticamente para
  outro dispositivo nem sobrescrever a preferência.
- Testes de regressão para mudanças na lista de dispositivos e microfone ausente.

## 0.4.7 - 2026-09-22

- Sincronização criptografada das 16 preferências, incluindo microfone, inicialização,
  perfil de transcrição, processamento, vocabulário, modelo do agente e keep-alive.
- Inclusão dos valores existentes na próxima sincronização sem migração de schema.
- Testes de atualização e recuperação das configurações em outro perfil.
- Recuperação em outro PC requer login e chave de recuperação; modelos, drivers e
  atalhos do Windows continuam exigindo instalação/configuração local.

## 0.4.6 - 2026-09-18

- Agente orientado a executar pedidos de edição e devolver o conteúdo completo
  pronto para substituir a seleção, sem explicações ou delimitadores extras.
- Continuação de edições preserva as alterações anteriores; perguntas e pedidos
  de análise continuam recebendo a resposta solicitada.
- Preservação de pontuação e espaços em saídas de formato automático ou estrutura
  preservada, evitando alterações indevidas em código sem delimitadores Markdown.
- Limite de geração adaptável entre 1400 e 16384 tokens, com reserva correspondente
  no contexto, para permitir respostas completas em edições de textos maiores.
- Testes de regressão para integridade de artefatos, histórico e limites do modelo.

## 0.4.5 - 2026-09-15

- Instalação opcional das bibliotecas NVIDIA com `install.ps1 -EnableGpu`,
  verificando SHA-256 e preservando licenças, para habilitar o Whisper na GPU.
- Quantização `int8_float16` configurável e dicas de vocabulário separadas das
  correções obrigatórias, incluindo português com termos técnicos em inglês.
- Agente padrão atualizado para Qwen3.5 9B, com geração direta sobre a fonte
  original e permanência configurável no Ollama, evitando a etapa de notas.
- Melhorias na identificação do destinatário, na preservação do idioma e nas
  verificações de negações, números, ambientes e termos durante revisão gramatical.
- Compatibilidade com conversas anteriores do agente e diagnóstico operacional
  local de backend e duração, sem registrar áudio, transcrições ou prompts.
- Novas instalações continuam sem identidade, correções, regras ou skills pessoais.

## 0.4.4 - 2026-09-11

- Contexto do agente cresce conforme o tamanho do pedido, de 8192 até 65536 tokens,
  respeitando a capacidade informada pelo modelo instalado no Ollama.
- Mini agente aceita até 32000 caracteres por mensagem e preserva textos grandes
  no histórico e nas continuações, sem cortes silenciosos.
- Pedidos grandes têm mais tempo para responder. A capacidade do modelo é
  verificada antes do envio quando o pedido exige contexto adicional.

## 0.4.3 - 2026-09-11

- Corrigido o pré-preenchimento do mini agente quando aplicativos como Slack não
  disponibilizam a seleção pela acessibilidade. A captura agora usa a cópia normal
  como alternativa, após soltar as teclas, sem aproveitar conteúdo antigo.
- Ao salvar uma correção rápida, o formulário fecha e o app tenta substituir a
  seleção original em um campo editável, preservando o restante do texto.
- Seleções alteradas, campos somente leitura ou incompatíveis não são sobrescritos.
  Nesses casos, a correção continua salva e a grafia correta fica copiada com aviso.

## 0.4.2 - 2026-09-11

- Cadastro rápido de correções por Ctrl + clique direito, com formulário discreto
  e Enter para salvar, sem abrir a janela principal.
- Gesto configurável na aba Correções, aplicado imediatamente e sincronizado com
  a conta, assim como as correções adicionadas pelo formulário rápido.
- Botão de fechar na opção inicial e botão Cancelar no formulário. Esc ou clicar
  fora também descartam o rascunho sem cadastrar uma correção.

## 0.4.1 - 2026-09-11

- Regra global de escrita natural no Agente e na revisão de transcrição: evitar
  travessões e hífens como separadores no meio das frases, usando pontuação comum.
- Normalização final também cobre ditado sem revisão gramatical, falhas do modelo,
  continuações do chat e correções pessoais que reintroduzam esses separadores.
- Marcadores de listas, palavras compostas, intervalos numéricos, números negativos,
  links, código e dados estruturados mantêm sua pontuação necessária.

## 0.4.0 - 2026-09-11

- Novo chat do Agente por voz ou texto, mesmo sem seleção. O atalho padrão
  `Ctrl + Windows` abre o texto selecionado como rascunho editável, sem enviar.
  O atalho pode ser alterado na aba Agente, com aviso em caso de conflito.
- A captura da seleção começa ao acionar o agente por voz. Depois do aviso de
  captura, é possível usar o mouse e mudar de janela enquanto o agente trabalha.
- Resultados ficam na área de transferência. Quando não há colagem no campo
  original, uma notificação discreta aparece no canto inferior direito sem tirar o foco.
- Melhorias nas instruções do agente para preservar contexto, autoria, motivo do
  contato e idioma, com parágrafos legíveis e formatos específicos para listas,
  respostas de uma linha, código e JSON.
- Skills podem combinar uma tarefa com um estilo complementar. Limites de contexto
  e de cadastro passam a avisar o usuário em vez de cortar conteúdo silenciosamente.
- Nome e aliases usados nas conversas, atalho do chat, skills completas e
  preferências adicionais acompanham a conta na sincronização criptografada.
- Corrigidas a persistência da fila offline, a leitura paginada da nuvem e a
  separação dos dados ao trocar de conta. Conversas livres também ficam no histórico.

## 0.3.3 - 2026-09-09

- Corrigida a inserção do caractere `₢` ao segurar `Ctrl + Alt` no modo
  Agente em teclados brasileiros ABNT2.
- A gravação continua iniciando com o mesmo atalho; a cópia do texto selecionado
  aguarda a liberação das teclas para não gerar `Ctrl + Alt + C`.
- Capturas pendentes são canceladas ao trocar de sessão, encerrar o aplicativo
  ou ocorrer um erro, evitando cópias atrasadas.

## 0.3.2 - 2026-09-04

- O modo Agente agora diferencia Ollama ausente, serviço fechado e modelo ainda não
  baixado, com mensagens claras e ações específicas para cada situação.
- A aba Agente e o aviso flutuante permitem instalar o Ollama pelo WinGet, iniciar o
  serviço local e baixar o modelo padrão sem sair do Ditado Local.
- O modo Agente voltou a funcionar com o modelo local padrão, inclusive nas
  continuações pelo mini chat, sem impedir o ditado comum quando o Ollama está ausente.
- O aplicativo, a bandeja do sistema e os atalhos do Windows agora usam um novo ícone.

## 0.3.1 - 2026-08-31

- Correções ortográficas adicionadas ou removidas passam a iniciar uma sincronização
  imediata quando a conta Supabase está conectada.
- A interface informa quando a alteração foi enviada à nuvem, ficou salva somente no
  computador ou aguardará a próxima sincronização.

## 0.3.0 - 2026-08-29

- `Ctrl + Espaço` passa a ter uma sessão própria e sempre prevalece sobre eventos
  antigos do atalho do agente.
- A revisão gramatical aceita somente JSON estruturado e preserva perguntas literais,
  impedindo que o modelo responda à fala no modo de transcrição.
- Nova aba `Nuvem` com contas separadas, troca de perfil, fila offline e sincronização
  automática de correções, regras, skills, preferências e histórico.
- Conteúdo sincronizado recebe criptografia ponta a ponta AES-256-GCM, chave de
  recuperação e proteção local pelo DPAPI do Windows.
- Dispositivos ficam associados à sessão Supabase correspondente; a remoção revoga a
  sessão e as políticas RLS rejeitam tokens cuja sessão não está mais ativa.
- Schema dedicado inclui grants explícitos, RLS por `auth.uid()`, tombstones e
  resolução determinística de conflitos.
- A saída de áudio padrão é memorizada antes de abrir o microfone e restaurada somente
  depois de fechar a captura, evitando trocas de endpoint causadas por perfis Bluetooth.
- Novo bootstrap de terminal lê o token de administração como `SecureString`, aplica e
  verifica o schema e configura somente a chave publicável no aplicativo.
- O instalador passa a habilitar a inicialização com o Windows por padrão e remove o
  atalho quando essa opção é desativada explicitamente.

## 0.2.2 - 2026-08-14

- A revisão gramatical trata a fala transcrita como texto literal, inclusive quando contém frases no imperativo.
- Respostas que resumem, explicam, mudam números ou transformam o formato são descartadas antes de substituir a transcrição.
- Quando a revisão local se afasta do conteúdo falado, o aplicativo preserva automaticamente o texto bruto do Whisper.

## 0.2.1 - 2026-08-12

- `Ctrl + Espaço` sempre inicia o ditado, mesmo quando existe um estado antigo de `Alt`.
- A gravação do agente muda com segurança para ditado quando o atalho de ditado prevalece.
- Eventos de teclado gerados pelo próprio aplicativo não reativam os atalhos globais.
- A captura de texto selecionado é cancelada sem publicar conteúdo antigo ao trocar de modo.

## 0.2.0 - 2026-07-28

- Conversas do agente podem ser retomadas pelo Histórico em um mini chat local.
- O overlay da primeira resposta oferece o botão clicável `Continuar no chat`.
- A continuação acontece no mini chat digitado, sem exigir a janela principal.
- O menu da bandeja abre diretamente a conversa mais recente em `Conversar com o agente`.
- Skills específicas continuam fora do prompt até que um gatilho explícito corresponda.
- O histórico criptografado preserva o texto original e os turnos da conversa.
- A interface passa a carregar DM Sans, a mesma família dos apps Agencify e Agencify Ops.
- Cabeçalho, navegação, estados e mini chat recebem uma paleta mais consistente.

## 0.1.0

- Primeira versão pública do Ditado Local.
- Ditado global com Faster Whisper.
- Ações por voz em texto selecionado usando Ollama.
- Idioma automático ou selecionável.
- Correções personalizadas, regras permanentes e skills acionáveis.
- Histórico local protegido pelo Windows.
- Captura de conteúdo copiado por outros aplicativos desativada por padrão.
- Instalador local sem inclusão de modelos ou dados pessoais.
- Dependências reproduzíveis verificadas por hashes no instalador e na CI.
