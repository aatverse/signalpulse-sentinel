' Silent Windows launcher: delegates directly to pythonw launcher.py
Option Explicit
Dim fso, shell, dir, scriptPath, ok
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
scriptPath = dir & "\launcher.py"

If Not fso.FileExists(scriptPath) Then
    MsgBox "Could not find launcher.py in:" & vbCrLf & dir, vbCritical, "SignalPulse"
    WScript.Quit 1
End If

shell.CurrentDirectory = dir
ok = False

On Error Resume Next
shell.Run "pythonw " & Chr(34) & scriptPath & Chr(34), 0, False
If Err.Number = 0 Then
    ok = True
Else
    Err.Clear
    shell.Run "pyw -3 " & Chr(34) & scriptPath & Chr(34), 0, False
    If Err.Number = 0 Then ok = True
End If
On Error GoTo 0

If Not ok Then
    MsgBox "Could not start Python (pythonw/pyw not found). Please run install_autostart.bat or install Python 3.10+ from python.org.", vbCritical, "SignalPulse"
    WScript.Quit 1
End If
