@echo off
setlocal
pushd "%~dp0"

echo ============================================
echo   KeyCast - Instalacao Automatica (Windows)
echo ============================================
echo.

where py >nul 2>nul
if %errorlevel%==0 (
    set "PY_CMD=py -3"
) else (
    where python >nul 2>nul
    if %errorlevel%==0 (
        set "PY_CMD=python"
    ) else (
        echo [ERRO] Python 3.10+ nao encontrado. Instale em https://www.python.org/downloads/
        pause
        popd
        exit /b 1
    )
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Criando ambiente virtual .venv...
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [ERRO] Falha ao criar .venv.
        pause
        popd
        exit /b 1
    )
) else (
    echo [1/3] Ambiente virtual .venv ja existe.
)

echo [2/3] Instalando dependencias Python...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ERRO] Falha ao instalar dependencias.
    pause
    popd
    exit /b 1
)

echo [3/3] Verificando/baixando componentes oficiais (ADB + scrcpy)...
".venv\Scripts\python.exe" -c "from src.binaries import ensure_binaries; ensure_binaries(print)"
if errorlevel 1 (
    echo [ERRO] Falha ao baixar componentes em bin/. Verifique sua conexao com a internet.
    pause
    popd
    exit /b 1
)

echo.
echo ============================================
echo   Instalacao concluida com sucesso!
echo   Abra o KeyCast clicando em Iniciar_KeyCast.vbs
echo ============================================
pause
popd
