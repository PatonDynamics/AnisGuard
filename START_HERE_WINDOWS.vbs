' AnisGuard Pro - One-Click Launcher
' Double-click this file. No console windows will appear.
' Your browser opens automatically when the app is ready.

Dim fso, shell, scriptDir
Set fso   = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)

Dim serverPS1
serverPS1 = scriptDir & "\server.ps1"

' Catch "still inside the ZIP" before anything else
If Not fso.FileExists(serverPS1) Then
    MsgBox "AnisGuard could not find server.ps1." & vbCrLf & vbCrLf & _
           "You may still be inside the ZIP file." & vbCrLf & _
           "Right-click the ZIP, choose Extract All..." & vbCrLf & _
           "then open the extracted folder and double-click this file again.", _
           vbCritical, "AnisGuard - Setup Required"
    WScript.Quit 1
End If

If Not fso.FolderExists(scriptDir & "\ui") Then
    MsgBox "AnisGuard could not find the 'ui' folder." & vbCrLf & vbCrLf & _
           "The ZIP may be incomplete. Re-download and extract it.", _
           vbCritical, "AnisGuard - Setup Required"
    WScript.Quit 1
End If

' Start the server completely hidden.
' server.ps1 opens the browser automatically once it is ready.
shell.Run "powershell.exe -ExecutionPolicy Bypass -NoProfile -WindowStyle Hidden " & _
          "-File """ & serverPS1 & """", 0, False
