Set WshShell = CreateObject("WScript.Shell")
ProjectDir = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
WshShell.CurrentDirectory = ProjectDir
WshShell.Run """" & ProjectDir & "\venv\Scripts\pythonw.exe"" -m backend.main", 0, False