@echo off
pushd "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" main.py %*
) else (
    echo Ambiente .venv nao encontrado. Execute setup.bat primeiro ou tentando Python global...
    py -3 main.py %*
)
if errorlevel 1 pause
popd
