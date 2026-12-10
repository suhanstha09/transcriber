Option Explicit

Dim callerId, pattern, shell, command
callerId = ""
If WScript.Arguments.Count > 0 Then callerId = CStr(WScript.Arguments(0))

If Len(callerId) > 0 Then
    Set pattern = New RegExp
    pattern.Pattern = "^[A-Za-z0-9+*#(). _-]{1,64}$"
    If Not pattern.Test(callerId) Then WScript.Quit 2
End If

Set shell = CreateObject("WScript.Shell")
command = """C:\CallTranscriber\venv\Scripts\pythonw.exe"" ""C:\CallTranscriber\deploy\softphone_hook.py"" call_start"
If Len(callerId) > 0 Then command = command & " """ & callerId & """"
shell.Run command, 0, False
