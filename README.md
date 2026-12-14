# Anotador de reuniões (meet-notes)

App para Windows que grava o áudio de uma reunião (por exemplo, no Roam pelo navegador),
transcreve no próprio PC com o Whisper e gera um resumo com o Claude Code instalado no PC,
usando a sua assinatura do Claude (sem chave de API). O áudio nunca sai do computador:
só o texto da transcrição vai para o Claude.

Um servidor MCP ("reunioes") deixa o Claude Desktop e o Claude Code lerem e pesquisarem
as reuniões salvas, para você perguntar coisas como "o que ficou decidido sobre o orçamento?".

## Aviso aos participantes

Avise no início da reunião que um assistente está tomando notas. A LGPD pede transparência
no tratamento de dados pessoais, e a gravação envolve a voz de outras pessoas.

## Requisitos

- Windows 10 ou 11
- Python 3.12 (python.org, marque "Add python.exe to PATH")
- Git for Windows (git-scm.com): para baixar o projeto; o Claude Code também usa
- Placa NVIDIA com driver atualizado (opcional; sem ela, a transcrição roda na CPU, mais devagar)
- Claude Code instalado e com login feito (precisa de uma assinatura do Claude que inclua o Claude Code)
- **Fone de ouvido** durante a reunião. Com caixas de som, o microfone capta a voz dos outros
  e o app precisa descartar o eco.

## Instalação

```powershell
git clone https://github.com/luiznocencio/meet.git
cd meet
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -e ".[gpu]"
```

Os comandos chamam o Python do `.venv` direto, sem "ativar" o ambiente (o PowerShell
costuma bloquear o script de ativação).

## Claude Code (para os resumos)

1. Instale o Claude Code (instruções em code.claude.com/docs). No PowerShell:

   ```powershell
   irm https://claude.ai/install.ps1 | iex
   ```

2. Rode `claude` uma vez no terminal e faça login com a sua conta do Claude.
3. Confira com `claude --version`. Se aparecer "não é reconhecido", feche e abra o
   PowerShell de novo; se continuar, acrescente `%USERPROFILE%\.local\bin` ao PATH
   (Configurações → Sistema → Sobre → Configurações avançadas do sistema → Variáveis de
   ambiente) e reabra o app.

O app chama `claude -p` sem ferramentas e sem MCP, numa pasta vazia
(`%LOCALAPPDATA%\meet-notes\claude-cwd`). Os resumos contam no limite de uso da sua
assinatura. Sem o Claude Code, o app grava e transcreve normalmente, e o resumo fica
pendente.

## Servidor MCP "reunioes" (para conversar sobre as reuniões)

Ele só lê a pasta `Reuniões`; não grava nem apaga nada. Ferramentas: `listar_reunioes`,
`ler_resumo`, `ler_transcricao` e `buscar`.

**Claude Desktop:** no Claude Desktop, abra Configurações → Desenvolvedor → "Editar configuração".
Isso abre o `claude_desktop_config.json`. Acrescente o trecho abaixo, trocando o caminho pelo
da sua pasta, salve e reinicie o Claude Desktop. Se o arquivo já tiver uma chave
`"mcpServers"`, acrescente só o bloco `"reunioes": {...}` dentro dela.

```json
{
  "mcpServers": {
    "reunioes": {
      "command": "C:\\Users\\SEU_USUARIO\\meet\\.venv\\Scripts\\python.exe",
      "args": ["-m", "meet_notes.mcp_server"]
    }
  }
}
```

**Claude Code:**

```powershell
claude mcp add --scope user reunioes -- C:\Users\SEU_USUARIO\meet\.venv\Scripts\python.exe -m meet_notes.mcp_server
```

Depois é só pedir, por exemplo: "liste minhas últimas reuniões" ou "busque nas reuniões o
que foi falado sobre o contrato".

## Uso

```powershell
.venv\Scripts\pythonw -m meet_notes
```

1. Um ícone cinza aparece na bandeja do Windows.
2. Na reunião, aperte `Ctrl+Alt+R` (ou clique no ícone → Iniciar gravação). O ícone fica vermelho.
3. No fim, aperte `Ctrl+Alt+R` de novo. Uma janelinha pede um título (opcional; fecha sozinha em 60 s).
4. Alguns minutos depois, a notificação "Resumo pronto" abre o arquivo.

Os arquivos ficam em `Documentos\Reuniões`:
- `AAAA-MM-DD HHhMM - <título>.md`: o resumo
- `AAAA-MM-DD HHhMM - <título> - transcrição.md`: a transcrição completa

Para iniciar com o Windows: aperte `Win+R`, digite `shell:startup` e, na pasta que abrir,
crie um atalho com o destino abaixo (trocando pelo caminho da sua pasta):

```
C:\Users\SEU_USUARIO\meet\.venv\Scripts\pythonw.exe -m meet_notes
```

Se o app já estiver aberto, uma segunda abertura só avisa e fecha. Para sair, use o menu do
ícone → Sair: se uma reunião estiver sendo processada, o app espera terminar antes de fechar.

## Configuração

Copie `config.example.toml` para `%APPDATA%\meet-notes\config.toml` e ajuste. No PowerShell,
na pasta do projeto:

```powershell
New-Item -ItemType Directory -Force "$env:APPDATA\meet-notes"
Copy-Item config.example.toml "$env:APPDATA\meet-notes\config.toml"
notepad "$env:APPDATA\meet-notes\config.toml"
```

- Caminhos do Windows: use barras normais (`"D:/Reuniões"`) ou aspas simples (`'D:\Reuniões'`).
  Com aspas duplas, a barra invertida torna o arquivo inválido; nesse caso o app avisa e usa os
  valores padrão.
- Não aponte `pasta_saida` para uma pasta sincronizada pelo OneDrive (ou similar): o áudio da
  reunião em andamento fica em `.em-andamento\` e subiria para a nuvem.

## Quando algo dá errado

- **Resumo pendente** (sem internet, Claude Code sem login ou limite de uso atingido): a
  transcrição já está salva. Clique no ícone → "Reprocessar reuniões pendentes".
- **App fechou no meio da reunião**: o áudio até aquele ponto fica guardado. Ao abrir o app de
  novo, ele avisa e oferece o reprocessamento.
- **Log técnico**: `Documentos\Reuniões\.logs\app.log` (não contém o conteúdo das reuniões).

## Desenvolvimento

```powershell
.venv\Scripts\python -m pip install -e ".[gpu,dev]"
.venv\Scripts\python -m pytest                    # testes rápidos (rodam em qualquer SO)
.venv\Scripts\python -m pytest -m integration     # Whisper de verdade + vozes sintetizadas (Windows)
```

## Checklist de teste manual (no notebook)

- [ ] Chamada de teste no Roam **com fone**: resumo com falas de "Você" e "Outros" separadas.
- [ ] Chamada **sem fone** (caixas de som): falas dos outros não aparecem duplicadas como "Você".
      (Alguns ecos podem escapar quando o Whisper corta a frase de jeitos diferentes nas duas
      trilhas; por isso o fone é o recomendado.)
- [ ] Desconectar o fone no meio: a gravação continua e a transcrição não tem buraco de tempo.
- [ ] Desligar o Wi-Fi antes de parar: notificação "Resumo pendente"; religar e usar "Reprocessar".
- [ ] Fechar o app à força (Gerenciador de Tarefas) durante a gravação: ao reabrir, aviso de
      reunião pendente; o reprocessamento gera o resumo.
- [ ] Reunião de menos de 1 minuto de fala: só a transcrição, aviso "Nada relevante gravado".
- [ ] Claude Desktop com o MCP configurado: "liste minhas reuniões" mostra a reunião de teste e
      "busque 'orçamento' nas reuniões" encontra a fala.
