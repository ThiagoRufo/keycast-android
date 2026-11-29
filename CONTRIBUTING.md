# Contribuindo com o KeyCast

Contribuições, sugestões de melhorias e relatos de bugs são muito bem-vindos!

## Ambiente de Desenvolvimento

1. Clone o repositório e execute `setup.bat` (ou crie um `.venv` manualmente e rode `pip install -r requirements.txt`).
2. Execute a suíte de testes antes de abrir um Pull Request:

```bash
pytest -v
```

## Boas Práticas

- Mantenha a compatibilidade com Windows 10/11 (Python 3.10+) e teclados ABNT2.
- Nunca faça commit da pasta `bin/`, `.venv/` ou de arquivos pessoais (`config.json`, `game_profiles.json`).
- Adicione testes unitários em `tests/` para novos mapeamentos de teclas, protocolos ou recursos do keymapper.
