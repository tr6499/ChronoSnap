# Histórico de versões

## 1.0.23 — 02/12/2026

### Corrigido

- Sincroniza biometrias recebidas do relógio para o cadastro central quando
  ainda não existem e envia apenas os templates ausentes aos demais relógios
  vinculados, preservando os outros dados e evitando duplicações.

## 1.0.22 — 02/12/2026

### Corrigido

- Ao sincronizar um funcionário já existente no relógio, envia as biometrias
  salvas somente quando o equipamento informa que ainda não possui nenhuma.
  Após o envio, confirma a quantidade no relógio para evitar duplicações e
  sucesso sem confirmação.

## 1.0.21 — 02/12/2026

### Corrigido

- Ao editar um funcionário ausente no relógio, uma colisão do Code permite que
  o terminal gere outro valor; o perfil da empresa é atualizado com o Code
  confirmado no equipamento.

## 1.0.20 — 02/12/2026

### Corrigido

- Antes de cadastrar um funcionário, verifica se o campo Code já está ocupado
  no relógio. Se o Code foi gerado automaticamente, escolhe outro disponível;
  se foi informado manualmente, apresenta um erro claro sem enviar um cadastro
  duplicado.

## 1.0.19 — 02/12/2026

### Corrigido

- Cadastro e sincronização localizam usuários já existentes no relógio pela
  matrícula ou, como alternativa, pelo CPF/PIS do leiaute. Isso evita tentar
  adicionar novamente a mesma pessoa quando a matrícula no relógio é diferente.

## 1.0.18 — 02/12/2026

### Corrigido

- Remover um funcionário de uma empresa exclui somente o vínculo e o usuário
  daquele relógio; o cadastro geral e os vínculos com outras empresas são
  preservados.
- A consulta de todas as empresas exibe cada funcionário uma única vez e exige
  a seleção de uma empresa para atualizar ou remover um vínculo.

### Melhorado

- Números das empresas exibidos em caixas com borda azul; indicadores de status
  dos funcionários usam formato retangular.

## 1.0.17 — 01/12/2026

### Melhorado

- Perfis operacionais de funcionários separados por empresa; CPF e PIS
  permanecem compartilhados entre os vínculos.
- Edição, listagem, sincronização com relógios e consulta do espelho de ponto
  passam a usar os dados da empresa selecionada.

## 1.0.16 — 01/12/2026

### Corrigido

- Indicador de operações em andamento também acompanha requisições
  XMLHttpRequest, usadas em algumas operações com relógios.
- Atualizado o endereço da folha de estilos para evitar que o navegador mantenha
  em cache a versão sem o visual do indicador.

## 1.0.15 — 01/12/2026

### Melhorado

- Indicador flutuante com animação durante operações em andamento e confirmação
  ao tentar sair da tela antes de uma solicitação assíncrona terminar.
- Botões de ação padronizados em azul com borda fina.

### Corrigido

- Espelho de ponto omite registros repetidos com o mesmo NSR, tipo, instante e
  identificador, mesmo quando o CRC diverge.

## 1.0.14 — 01/12/2026

### Adicionado

- Opção para selecionar ou desmarcar todas as empresas ao editar um funcionário.

### Corrigido

- Edição de funcionário deixa de reenviar biometrias já existentes aos relógios.
- Corrigida falha na identificação de matrículas com zeros à esquerda ao
  sincronizar funcionários, que podia duplicar cadastros e biometrias.
- CPFs iniciados em zero preservados ao sincronizar com relógios Portaria 671 e
  exibidos sem o zero de preenchimento no espelho de ponto.

## 1.0.11 — 05/11/2026

### Adicionado

- Backup administrativo em ZIP, com opções para gerar e restaurar cópias,
  configurar agendamento automático (desativado por padrão) e definir retenção.
- Cartão de métricas na dashboard com a quantidade de marcações e o espaço
  ocupado pelo banco de dados.
- Opção para selecionar todas as empresas no cadastro de funcionário.

### Melhorado

- Backups armazenados na pasta `backups` na raiz da instalação, com acesso de
  gravação para usuários do aplicativo e preservação ao desinstalar.
- Erros de validação no cadastro de empresas agora retornam ao formulário com
  uma mensagem clara, preservando os dados preenchidos.

### Corrigido

- Cabeçalhos de tabelas padronizados em todas as páginas: fundo branco, texto
  azul, borda azul fina e cantos retos.

## 1.0.10 — 04/11/2026

### Corrigido

- Espelho de ponto: ao consultar todas as empresas ou buscar um funcionário,
  omitir empresas sem marcações correspondentes no período, mesmo quando há
  registros de outros funcionários.
- Botões padronizados entre as páginas do sistema, seguindo o estilo de
  Empresas, com exceção dos controles especiais.
- Favicon disponibilizado nas rotas `/favicon.ico` e `/static/favicon.svg`.

## 1.0.9 — 04/11/2026

### Adicionado

- Página de atualizações para administradores, com notas das Releases do GitHub
  e seleção entre os modos manual e automático.
- Manager verifica novas versões; no modo automático, baixa o instalador e
  solicita confirmação local antes de instalar. O download é validado por
  checksum SHA-256.

### Corrigido

- Horário dos registros de auditoria exibido no fuso local do Brasil (UTC−3),
  em vez de mostrar diretamente o horário UTC armazenado no banco.
- Espelho de ponto: ao consultar todas as lojas, omitir as lojas sem marcações
  no período e os funcionários sem marcações no intervalo.
- Auditoria com ações em linguagem clara e detalhes técnicos recolhidos; as
  consultas do espelho e os downloads de AFD registram empresas e período.
- Inicialização do Manager compilado corrigida para manter ativa a verificação
  automática de atualizações.
- Consulta às atualizações do GitHub compatível com instalações sem certificados
  raiz no ambiente do Python, usando também o pacote confiável `certifi`.
- Janela de atualização do Manager reorganizada para que os botões se ajustem
  à largura disponível; a instalação encerra o servidor e atualiza a pasta
  existente, preservando os dados.
- Opção para iniciar o servidor automaticamente ao abrir o Manager.
- Versão do servidor, Manager e instaladores alinhada para 1.0.9.

## 1.0.8 — 31/10/2026

### Corrigido

- Exportação RM TOTVS com datas recebidas pela rota como `datetime`, evitando
  falha silenciosa ao comparar a data local do AFD e gerar um arquivo vazio.

## 1.0.7 — 31/10/2026

### Corrigido

- Período da exportação RM TOTVS filtrado pela data/hora local do AFD original,
  evitando incluir marcações do dia anterior ou omitir marcações no fim do dia
  quando o banco de dados normaliza o fuso horário.

## 1.0.6 — 31/10/2026

### Corrigido

- Exportação RM TOTVS: uso do horário local preservado no AFD original,
  evitando acréscimos de fuso ao exportar marcações armazenadas no banco.
- Exportação RM TOTVS baseada nas marcações carregadas no banco, sem consultar
  o relógio quando não há dados para o período; a leitura direta do AFD também
  respeita o leiaute configurado para a empresa.

## 1.0.5 — 29/10/2026

### Adicionado

- Manual ilustrado de operação para o perfil Usuário, disponível em PDF e
  incluído no instalador Windows.

### Corrigido

- Gráfico de status do dashboard: a contagem de empresas para verificar agora
  inclui estados desatualizados e timeouts; o gráfico também se ajusta melhor a
  telas intermediárias e exibe corretamente o estado sem empresas.
- Ícone do ChronoSnap exibido na lista de aplicativos do Windows e na tela de
  desinstalação, agora usando `chronosnap-program.ico`.

## 1.0.4 — 28/10/2026

### Adicionado

- Importação manual de marcações AFD com seleção explícita da empresa e
  detecção automática dos leiautes Legado/595 e Portaria 671.
- Deduplicação das marcações importadas por empresa.

### Corrigido

- Layout da página de configuração de banco de dados no instalador Windows,
  com posicionamento dos campos ajustado para evitar cortes em diferentes
  escalas de tela.
- Status dos relógios verificado pela API Control iD, em vez de uma resposta
  genérica a ping/HTTPS. Falhas de autenticação ou da API não são confundidas
  com relógios offline; timeout ou estado antigo aparecem como
  “Sem verificação recente”. O horário da última verificação também fica
  visível no gerenciamento de empresas.

## 1.0.3 — 28/10/2026

### Adicionado

- Página “Sobre o ChronoSnap” com nome do autor, versão, texto integral da
  GNU GPL v3 e link para a página oficial da GNU.
- Menu “Sobre” no Manager, com acesso ao texto da licença incluído na
  instalação e à página oficial da GNU.

### Melhorado

- Cartões de seleção de empresas na geração do AFD reorganizados para facilitar
  a leitura; os números das empresas deixaram de aparecer nos cartões.
- Alinhamento e espaçamento dos botões e do checkbox na configuração do banco
  de dados.
- Documentação da instalação pelo instalador e da execução manual para
  desenvolvimento.
