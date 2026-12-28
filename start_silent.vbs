' SignalPulse Silent Launcher (runs completely hidden with no console window)
Option Explicit
Dim fso, shell, dir, cmd
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
cmd = "cmd /c """ & dir & "\start.bat"" silent"
shell.Run cmd, 0, False
