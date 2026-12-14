# Agente de anotações para reuniões no Roam: design

**Data:** 14/12/2026
**Status:** aprovado pelo usuário (revisado: resumo pelo Claude Code e servidor MCP)

## 1. Contexto e objetivo

O usuário participa de reuniões no [Roam](https://ro.am/) como **convidado**, pelo **navegador** (link de convidado), num **Windows** (notebook Dell G15, com GPU NVIDIA).

O Roam tem transcrição e resumo próprios (Magic Minutes) e uma API (webhook `meeting.ended`, endpoint `/transcript.info`). Os dois dependem do workspace do host e de um API Client criado por um administrador. Como convidado, o usuário não tem esse acesso. Por isso, a solução não depende do Roam: ela capta o áudio localmente no PC do usuário.

**Objetivo:** com um clique para iniciar e outro para parar, gerar automaticamente, alguns minutos depois da reunião, um resumo em Markdown com as informações importantes, salvo numa pasta local.

**Critérios de sucesso:**
- Uma reunião de 1 h vira resumo e transcrição em até ~10 min depois de parar a gravação, usando a GPU.
- O áudio nunca sai do PC. Só o texto da transcrição é enviado ao Claude, pelo Claude Code do próprio usuário (assinatura, sem chave de API).
- O usuário consegue consultar as reuniões antigas conversando com o Claude (Claude Desktop ou Claude Code), por um servidor MCP local.
- O resumo traz as seis seções definidas na §4, sem inventar informações.
- Nenhuma reunião se perde por travamento, falta de internet, limite de uso ou erro do Claude.

## 2. Decisões tomadas

| Tema | Decisão |
|---|---|
| Captura | App desktop em Python que grava o áudio do sistema (WASAPI loopback) e o microfone em **trilhas separadas** |
| Momento | Só depois da reunião (sem tempo real) |
| Transcrição | Local, com faster-whisper `large-v3-turbo` na GPU (CUDA, `float16`) |
| Resumo | Automático, pelo Claude Code em modo não interativo (`claude -p`), usando o login e a assinatura do usuário. Só texto, sem ferramentas e sem MCP, resposta estruturada por JSON Schema. Modelo configurável, padrão `opus` |
| Consulta | Servidor MCP local `reunioes` (stdio, só leitura) para o Claude Desktop e o Claude Code: listar, ler e buscar reuniões, e resumir sob demanda numa conversa |
| Saída | Arquivos `.md` numa pasta local `Reuniões/` |
| Idioma | Português, com detecção automática para trechos em outro idioma |
| Áudio bruto | Apagado depois do sucesso, por padrão. Dá para manter via configuração |

## 3. Arquitetura e componentes

Um único programa Python 3.11+ para Windows, dividido em módulos com responsabilidade única e interfaces simples:

| Módulo | Responsabilidade | Entrada → Saída |
|---|---|---|
| `windows_ui` | Ícone na bandeja (Iniciar/Parar, Abrir pasta, Reprocessar reuniões pendentes, Sair), atalho global (padrão `Ctrl+Alt+R`, alterna iniciar e parar), notificações, diálogo de título opcional | Eventos do usuário → chamadas ao `controller` |
| `controller` | Lógica do app sem interface: iniciar e parar a gravação, pedir o título, processar em segundo plano (uma reunião por vez), listar e reprocessar pendências | `toggle()`, `process_pending()` → chamadas ao `recorder` e ao `pipeline` |
| `recorder` | Grava duas trilhas em paralelo, escrevendo em disco enquanto grava: `outros.wav` (loopback da saída padrão) e `voce.wav` (microfone padrão), 16 kHz, mono, 16 bits. A captura vem de um backend injetável | `start(dir)` / `stop()` → dois arquivos `.wav` |
| `audio_backend_win` | Backend de captura no Windows (WASAPI): dispositivo padrão de cada trilha e leitura das amostras | tipo da trilha → amostras de áudio |
| `transcriber` | Transcreve uma trilha com faster-whisper e filtro VAD. Se não houver CUDA ou faltar memória, passa a usar CPU `int8` com modelo `small` | caminho `.wav` → lista de `Segment(start, end, text)` |
| `merger` | Junta as trilhas em ordem cronológica com o rótulo de quem falou e remove ecos (§3.1) | `segmentos_voce`, `segmentos_outros` → lista de `Utterance(start, speaker, text)` |
| `summarizer` | Monta o prompt (§4) e roda `claude -p` como subprocesso (transcrição pela entrada padrão, prompt de sistema em arquivo, `--json-schema`, `--tools ""`, `--strict-mcp-config`, `--disallowedTools "mcp__*"`, `--no-session-persistence`), numa pasta de trabalho vazia, com retentativas. Valida o `structured_output` e devolve o Markdown das seções e o título sugerido | transcrição em texto → `Summary(title, markdown)` |
| `writer` | Gera nomes de arquivo seguros e grava o resumo e a transcrição | `Summary`, `Utterance[]`, metadados → caminhos dos arquivos |
| `session` | Layout da pasta da sessão, lista de sessões pendentes e cache da transcrição (para reprocessar sem transcrever de novo) | diretório da sessão ↔ `SessionMeta`, `Utterance[]` |
| `pipeline` | Orquestra transcrever → juntar → resumir → gravar → limpar (§5) | diretório da sessão → resultado (sucesso, resumo pendente ou sem fala) |
| `config` | Lê `config.toml` (pasta de saída, atalho, modelo do Whisper, modelo do Claude, idioma, `manter_audio`). Não há chave de API: o resumo usa o login do Claude Code | arquivo → objeto `Config` |
| `library` | Lê a pasta `Reuniões/`: lista as reuniões (id = nome-base do arquivo), lê o resumo e a transcrição e busca um termo nas falas. Só aceita ids que existem na pasta, então não lê nada fora dela | pasta → `MeetingInfo[]`, texto |
| `mcp_server` | Servidor MCP `reunioes` (stdio) com quatro ferramentas só de leitura: `listar_reunioes`, `ler_resumo`, `ler_transcricao`, `buscar`. Logs vão para o stderr, nunca para o stdout | chamadas MCP → `library` |

**Bibliotecas previstas:** `soundcard` (loopback WASAPI e microfone; detecta a troca do dispositivo padrão e devolve silêncio quando nada toca), `soxr` (conversão para 16 kHz), `faster-whisper` (com `av>=14,<17`; o `av` 17+ é incompatível), `mcp>=2.3` (SDK Python do MCP), `pystray` + `Pillow` (bandeja), `keyboard` (atalho global), `tkinter` (diálogo de título), `win11toast` (notificações), `tomllib` (configuração). Pré-requisito externo: Claude Code instalado e com login feito (`claude` no PATH).

### 3.1 Remoção de eco (`merger`)

Se o usuário estiver usando caixas de som, o microfone capta a voz dos outros participantes. Regra: um segmento de "Você" é descartado quando existe um segmento de "Outros" que se sobrepõe a ele no tempo (tolerância de ±1,5 s) e tem texto com similaridade ≥ 0,8 (razão do `difflib.SequenceMatcher` sobre o texto normalizado). O README recomenda usar fone de ouvido.

## 4. Fluxo de dados e formato de saída

### 4.1 Fluxo

1. **Iniciar:** cria `Reuniões/.em-andamento/<AAAA-MM-DD_HHhMMmSS>/` e começa a gravar `outros.wav` e `voce.wav`. A notificação diz "Gravando…".
2. **Parar:** fecha os arquivos, grava `sessao.json` (início, fim e título, se houver) e abre um diálogo de título opcional, que não bloqueia: em 60 s sem resposta, segue sem título.
3. **Transcrever:** cada trilha separadamente, na GPU.
4. **Juntar:** gera a transcrição única com linhas `[MM:SS] Você: …` / `[MM:SS] Outros: …` (`HH:MM:SS` quando passar de 1 h).
5. **Resumir:** uma única execução de `claude -p` com a transcrição completa. Reuniões de até ~3 h cabem no contexto, então não há fatiamento.
6. **Gravar:** em `Reuniões/`:
   - `AAAA-MM-DD HHhMM - <título>.md` (resumo)
   - `AAAA-MM-DD HHhMM - <título> - transcrição.md`
7. **Limpar:** apaga a pasta da sessão em `.em-andamento/`. Quando `manter_audio = true`, move os `.wav` para `Reuniões/audio/` em vez de apagar.
8. **Notificar:** "Resumo pronto". O clique abre o arquivo do resumo.

Sem título informado, usa o título sugerido pelo Claude. O título é limpo de caracteres inválidos no Windows (`<>:"/\|?*`) e cortado em 80 caracteres.

### 4.2 Modelo do resumo

```markdown
# Reunião: <título>
**Data:** DD/MM/AAAA · HHhMM–HHhMM · **Duração:** N min

## Resumo geral
3 a 6 frases sobre os principais assuntos.

## Decisões
- …

## Tarefas e próximos passos
| Tarefa | Responsável | Prazo |
|---|---|---|

## O que é comigo
- **Pediram a mim:** …
- **Eu me comprometi a:** …

## Pendências, dúvidas e riscos
- …

## Números, datas, valores e nomes citados
- …

---
Transcrição completa: [<nome do arquivo>](<nome do arquivo codificado para URL>)
```

O cabeçalho (título, data, horário, duração) e o rodapé são gerados pelo `writer`. O Claude gera só o conteúdo das seis seções e o título sugerido.

### 4.3 Regras do prompt

- Registrar só o que foi dito. Nunca inventar responsável, prazo ou valor: usar "não mencionado".
- Seção sem conteúdo: "Nada registrado".
- "O que é comigo" usa as falas marcadas "Você" e os pedidos dirigidos ao usuário.
- Cada item de Decisões, Tarefas, O que é comigo e Pendências termina com o minuto aproximado da fala, no formato `(~MM:SS)`.
- Responder em português, mesmo que haja trechos em outro idioma.
- Formato de resposta estruturado (JSON com `titulo_sugerido` e uma chave por seção), validado pelo `summarizer` antes de virar Markdown. Se a resposta for inválida, conta como uma falha para fins de retentativa.

## 5. Tratamento de erros

Princípio: o áudio só é apagado depois que o resumo for gravado com sucesso.

| Situação | Comportamento |
|---|---|
| Nenhum dispositivo disponível ao iniciar | Notificação de erro e nada é gravado |
| Só uma trilha disponível | Avisa e grava só a disponível. O resumo informa "gravação parcial" |
| Dispositivo padrão muda durante a gravação | Reabre o stream no novo dispositivo e continua no mesmo arquivo, preenchendo o intervalo com silêncio para manter a linha do tempo. Registra no log |
| App fecha ou PC trava durante a gravação | Os `.wav` ficam em `.em-andamento/`. Na inicialização, o app detecta a sessão e oferece "Reprocessar reuniões pendentes" no menu |
| Sem CUDA ou sem memória na GPU | Passa a usar CPU com o modelo `small` e avisa que vai demorar mais |
| Falha do Claude Code, sem internet ou limite de uso | 1 execução inicial + até 3 retentativas com espera crescente (5 s, 20 s, 60 s) quando a falha pode ser temporária: tempo esgotado (600 s), código de saída diferente de 0, saída que não é JSON, `is_error` verdadeiro ou `structured_output` inválido. Resposta sem `structured_output` falha na hora. Se falhar, grava a transcrição, mantém a sessão e habilita "Reprocessar reuniões pendentes" no menu |
| Claude Code não instalado ou fora do PATH | Avisa ao iniciar o app. A gravação e a transcrição funcionam, e o resumo fica pendente (sem login, cai na linha anterior) |
| Menos de 60 s de fala detectada no total | Não chama o Claude. Grava a transcrição e avisa "nada relevante gravado" |

**Log:** `Reuniões/.logs/app.log`, com rotação. Só registra eventos técnicos, sem conteúdo da reunião.

## 6. Testes

- **Unitários** (qualquer SO, sem GPU nem rede):
  - `merger`: ordem cronológica, rótulos, remoção de eco (casos com eco, sem eco e falas simultâneas diferentes).
  - `writer`: nomes de arquivo, caracteres inválidos, corte do título, cabeçalho e rodapé.
  - `summarizer`: com o subprocesso simulado, linha de comando, montagem da mensagem, validação do JSON, "não mencionado", retentativas, falha final e `claude` ausente.
  - `library` e `mcp_server`: listagem, leitura, busca, id inexistente ou fora da pasta, ferramentas marcadas como só leitura.
  - `config`: valores padrão e falta de chave.
  - `pipeline`: recuperação de sessão pendente, apagar ou manter o áudio, caminho de reunião curta.
- **Integração:** um `.wav` de exemplo de ~30 s com duas vozes passa por transcrição real (modelo `tiny`, CPU) → junção → resumo simulado → arquivos gravados.
- **Manual no Dell G15** (checklist no README): chamada de teste no Roam com fone; outra sem fone (verificar a remoção de eco); desconectar o fone no meio; desligar o Wi-Fi antes de parar (verificar "Reprocessar reuniões pendentes"); fechar o app à força durante a gravação (verificar a recuperação); no Claude Desktop, pedir "liste minhas últimas reuniões" e "o que ficou comigo na última reunião?" (verificar o servidor MCP).

## 7. Fora do escopo

- Resumo ou transcrição em tempo real.
- Identificar qual participante, entre os "Outros", está falando (diarização).
- Envio por e-mail, Notion ou Google Docs.
- Início automático ao detectar uma reunião.
- Suporte a macOS ou Linux.
- Ferramentas MCP que alterem ou apaguem reuniões, ou que iniciem e parem a gravação.

## 8. Privacidade e consentimento

O README orienta o usuário a avisar os participantes no início da reunião de que um assistente está tomando notas, em linha com a LGPD. O áudio fica só no PC e é apagado por padrão. Só o texto vai para o Claude: a transcrição, pelo Claude Code, no resumo automático; e os trechos que o servidor MCP devolve quando o usuário consulta as reuniões numa conversa. O servidor MCP só lê a pasta `Reuniões/` e não altera nem apaga nada.
