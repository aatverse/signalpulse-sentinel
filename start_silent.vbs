' SignalPulse Silent Launcher (runs completely hidden with no console window)
Option Explicit
Dim fso, shell, dir, bat, ret, logFile
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

dir = fso.GetParentFolderName(WScript.ScriptFullName)
bat = dir & "\start.bat"

If Not fso.FileExists(bat) Then
    MsgBox "Could not find start.bat next to start_silent.vbs." & vbCrLf & "Folder: " & dir, vbCritical, "SignalPulse"
    WScript.Quit 1
End If

shell.CurrentDirectory = dir
' Using CurrentDirectory avoids cmd.exe /c double-quote stripping bugs on paths with spaces
ret = shell.Run("cmd.exe /c start.bat silent", 0, True)

If ret <> 0 Then
    logFile = dir & "\data\signalpulse.log"
    MsgBox "SignalPulse failed to start silently." & vbCrLf & vbCrLf & _
           "Check log: " & logFile & vbCrLf & _
           "Or run start.bat in cmd to see the error.", vbCritical, "SignalPulse"
End If
