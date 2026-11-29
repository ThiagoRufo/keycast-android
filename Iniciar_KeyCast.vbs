Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
pythonw = baseDir & "\.venv\Scripts\pythonw.exe"
mainPy = baseDir & "\main.py"

If Not fso.FileExists(pythonw) Then
    MsgBox "Ambiente virtual (.venv) nao encontrado. Execute setup.bat primeiro para instalar as dependencias.", vbExclamation, "KeyCast"
    WScript.Quit 1
End If

shell.CurrentDirectory = baseDir
shell.Run """" & pythonw & """ """ & mainPy & """", 0, False
