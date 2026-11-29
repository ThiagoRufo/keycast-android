# KeyCast

![CI](https://github.com/ThiagoRufo/keycast-android/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6?logo=windows&logoColor=white)
![Android](https://img.shields.io/badge/Android-USB%20ADB-3DDC84?logo=android&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-10B981)

> **Use o teclado do seu notebook Windows no Android via cabo USB, espelhe a tela do jogo em até 60/120 FPS com áudio e jogue com mapeamento visual multi-touch (`WASD` + botões) — sem instalar nenhum aplicativo no celular.**

---

## Principais Recursos

- **Plug & Play via USB (`ADB track-devices`):** detecção instantânea de conexão/desconexão sem polling pesado (0% CPU em repouso).
- **Teclado Físico Virtual USB (`UHID`) com ABNT2 completo:**
  - Descritor USB HID estendido até `0xA4` suportando todas as teclas ABNT2 (`ç`, `~^`, `´\``, `\|` `0x64`, `/?°` `0x87`, ponto numérico `0x85`) e filtro do `Left Ctrl` sintético gerado pelo `AltGr` no Windows.
  - Fallback automático para **Modo Compatibilidade (Layout Windows / SDK)** com compositor de acentos (*dead keys*) para aparelhos sem `/dev/uhid` ou uso imediato sem configurar o Android.
- **Espelhamento de Tela em 60/120 FPS + Áudio do Jogo:**
  - Acelerado por GPU via `scrcpy v5.0.1` em janela limpa **`KeyCast — Tela do Jogo`**, pronta para compartilhar no **Discord, Google Meet ou OBS** (os marcadores visuais do overlay ficam visíveis somente para você!).
  - Suporte a áudio USB de baixa latência (Android 11+, com fallback automático para vídeo em versões anteriores) e opção de apagar a tela física do celular durante a partida para economizar bateria.
- **Keymapper Multi-Touch Visual para Jogos de Toque:**
  - Analógico virtual `W A S D` de 8 direções normalizadas (compatível com joysticks fixos e flutuantes) + botões independentes simultâneos (`Espaço`, `Q`, `E`, `R`, `F`, `Shift`, `1`, `2`, etc.).
  - **Editor Visual Arrastar-e-Soltar** direto sobre a tela do jogo + perfis salvos por jogo.
  - Troca instantânea durante a partida com **`F8`**: alterne entre **Modo Jogo (`WASD → Toques`)** e **Chat/Digitação ABNT2** em um toque.
- **Produtividade & Segurança:**
  - Atalho global **`Ctrl + Alt + K`** (personalizável), **Área de Digitação Direta**, captura automática ao clicar na janela do jogo (`Alt + Tab` devolve ao PC), sincronização de área de transferência (`Ctrl + C` / `Ctrl + V`), bandeja do sistema, barra HUD flutuante e liberação automática imediata ao desconectar o cabo USB.
- **Manual completo integrado** na aba `Manual` do app e em PDF ilustrado: [`docs/Manual_KeyCast.pdf`](docs/Manual_KeyCast.pdf).

---

## Instalação Rápida (Windows 10 / 11)

### Opção A — Instalador Windows (sem precisar de Python)
1. Baixe o arquivo **`KeyCast-Setup-v1.1.0.exe`** na aba **[Releases](https://github.com/ThiagoRufo/keycast-android/releases)**.
2. Execute o instalador (não exige permissão de administrador — já inclui tudo: KeyCast, ADB, `scrcpy v5.0.1` e Manual em PDF).
3. Abra pelo atalho **KeyCast** na Área de Trabalho ou Menu Iniciar.

### Opção B — Rodar pelo Código-Fonte (Desenvolvedores)
> **Pré-requisito:** [Python 3.10 ou superior](https://www.python.org/downloads/) instalado no Windows.

1. Clone o repositório:
   ```bash
   git clone https://github.com/ThiagoRufo/keycast-android.git
   cd keycast-android
   ```
2. Execute o instalador automático (cria `.venv`, instala dependências e baixa os binários oficiais do ADB e `scrcpy v5.0.1` em `bin/`):
   ```bat
   setup.bat
   ```
3. Inicie o **KeyCast**:
   - **Uso normal (sem console):** dê dois cliques em `Iniciar_KeyCast.vbs`
   - **Com terminal (diagnóstico):** dê dois cliques em `Iniciar_KeyCast.bat`

### Gerar o Instalador Localmente (`KeyCast-Setup.exe`)
Com `pyinstaller` e [Inno Setup 6](https://jrsoftware.org/isinfo.php) instalados:
```bat
.\.venv\Scripts\python.exe packaging\build_installer.py
```
O instalador será gerado em `dist\installer\KeyCast-Setup-v1.1.0.exe` (também compilado automaticamente pelo GitHub Actions ao criar uma tag `v*`).

---

## Configuração Única no Celular Android (Depuração USB)

> **Atenção:** não confunda com *Configurações do desenvolvedor* dentro do **TalkBack (Acessibilidade)**. Use o menu **Opções do desenvolvedor** real do Android:

- **Samsung Galaxy (One UI):** `Configurações` → `Sobre o telefone` → `Informações do software` → toque **7x** em `Número de compilação` → volte ao final de `Configurações` → `Opções do desenvolvedor` → ative **Depuração USB**.
- **Motorola / Android Padrão:** `Configurações` → `Sobre o telefone` → toque **7x** em `Número da versão` → `Sistema` → `Opções do desenvolvedor` → ative **Depuração USB**.
- **Xiaomi / Redmi / Poco:** `Configurações` → `Sobre o telefone` → toque **7x** em `Versão do SO / MIUI` → `Configurações adicionais` → `Opções do desenvolvedor` → ative **Depuração USB** e **Depuração USB (Configurações de segurança)**.

Ao conectar o cabo USB (em *Transferência de arquivos*), marque **Sempre permitir** e toque em **Permitir**.

---

## Atalhos Principais

| Atalho / Ação | Função |
| --- | --- |
| `Ctrl + Alt + K` | Alterna captura global do teclado (**Notebook ↔ Celular**) |
| `F8` | Alterna **Modo Jogo (`WASD → Toques`) ↔ Teclado Normal (Chat)** durante a partida |
| `Alt + Tab` | Sai da janela do jogo / área direta e devolve o teclado ao notebook |
| `Ctrl + C` / `Ctrl + V` | Sincroniza área de transferência entre Windows e Android |
| Desconectar USB | Solta todas as teclas/toques e devolve o teclado ao notebook imediatamente |

---

## Arquitetura do Projeto

```text
keycast-android/
├── main.py                    # Ponto de entrada + trava de instância única (Mutex Win32)
├── setup.bat                  # Instalador automático (.venv + dependências + binários oficiais)
├── Iniciar_KeyCast.vbs        # Inicializador silencioso (sem janela de console)
├── Iniciar_KeyCast.bat        # Inicializador com terminal para diagnóstico
├── assets/
│   └── keycast.ico            # Ícone oficial multi-resolução (Windows/Instalador)
├── docs/
│   └── Manual_KeyCast.pdf     # Manual ilustrado em PDF (3 páginas)
├── packaging/
│   ├── build_installer.py     # Script de build completo (PyInstaller + Inno Setup)
│   ├── installer.iss          # Script do instalador Windows (Inno Setup 6)
│   ├── keycast.spec           # Especificação PyInstaller (--onedir)
│   └── make_icon.py           # Gerador do ícone assets/keycast.ico
├── src/
│   ├── adb_manager.py         # Monitoramento USB em tempo real (host:track-devices + wm size)
│   ├── binaries.py            # Verificação e download automático do ADB e scrcpy v5.0.1
│   ├── config.py              # Persistência de configurações em JSON
│   ├── controller.py          # Orquestração central, clipboard bidirecional e fallback UHID → SDK
│   ├── game_overlay.py        # Overlay transparente click-through + editor visual Drag-and-Drop
│   ├── hid_keymap.py          # Descritor USB HID (ABNT2 até 0xA4), Android KeyEvent e dead keys
│   ├── hud.py                 # Barra flutuante discreta (WS_EX_NOACTIVATE)
│   ├── keyboard_hook.py       # Hook global Win32 WH_KEYBOARD_LL não-bloqueante + filtro AltGr
│   ├── keymapper.py           # Motor multi-touch (analógico WASD + botões) e perfis de jogo
│   ├── paths.py               # Resolução de caminhos (código-fonte vs .exe instalado)
│   ├── screen_mirror.py       # Espelhamento GPU 60/120 FPS + áudio e rastreamento Win32
│   ├── scrcpy_protocol.py     # Cliente Python puro do protocolo de controle scrcpy v5.0.1
│   ├── tray.py                # Ícone dinâmico e menu na bandeja do sistema
│   └── ui.py                  # Interface dark-mode CustomTkinter (Controle, Tela & Jogos, Config, Manual, Logs)
└── tests/
    ├── test_controller.py     # Testes do orquestrador, captura, desconexão e fallback
    ├── test_gaming.py         # Testes do protocolo multi-touch, orientação, keymapper e perfis
    ├── test_hid_keymap.py     # Testes do descritor HID ABNT2, filtro AltGr e compositor de acentos
    └── test_protocol.py       # Testes da serialização binária scrcpy v5.0.1 e parser ADB
```

---

## Executando os Testes

```bash
.\.venv\Scripts\pytest.exe -v
```

---

## Créditos e Licenças de Terceiros

- Este projeto é distribuído sob a licença **[MIT](LICENSE)**.
- Utiliza o protocolo e os binários oficiais do **[scrcpy](https://github.com/Genymobile/scrcpy)** (Genymobile, licença Apache-2.0) e do **Android Debug Bridge (ADB)** (Android Platform Tools), baixados automaticamente da release oficial durante a execução do `setup.bat` ou na primeira inicialização — sem versionar binários no repositório.
