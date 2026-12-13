Option Explicit

Dim WshShell, fso, baseDir, pythonExe, logFile, appUrl, checkUrl, cmd, i, isReady

Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
pythonExe = fso.BuildPath(baseDir, ".venv\Scripts\python.exe")
logFile = fso.BuildPath(baseDir, "server.log")
appUrl = "http://127.0.0.1:8000"
checkUrl = appUrl & "/api/meta"

Function IsServerUp(url)
    Dim http, reqUrl, statusCode
    IsServerUp = False
    statusCode = 0
    reqUrl = url & "?_=" & CStr(CLng(Timer))
    On Error Resume Next
    Set http = CreateObject("MSXML2.ServerXMLHTTP.6.0")
    If Err.Number <> 0 Then
        Err.Clear
        Set http = CreateObject("MSXML2.ServerXMLHTTP")
    End If
    If Err.Number = 0 Then
        http.setTimeouts 500, 500, 1000, 1000
        http.Open "GET", reqUrl, False
        http.Send
        If Err.Number = 0 Then
            statusCode = http.Status
            If Err.Number = 0 Then
                If statusCode = 200 Then
                    IsServerUp = True
                End If
            End If
        End If
    End If
    Err.Clear
    On Error GoTo 0
End Function

' 1. If server is already listening and responding 200 OK, open browser directly
If IsServerUp(checkUrl) Then
    WshShell.Run appUrl, 1, False
    WScript.Quit 0
End If

' 2. Verify virtualenv Python exists
If Not fso.FileExists(pythonExe) Then
    MsgBox "No se encontro .venv\Scripts\python.exe en la carpeta del proyecto.", vbCritical, "Catalogo Star Wars Canon"
    WScript.Quit 1
End If

' 3. Launch uvicorn silently in background, redirecting stdout and stderr to server.log
WshShell.CurrentDirectory = baseDir
WshShell.Environment("PROCESS")("PYTHONUTF8") = "1"
cmd = "cmd.exe /d /c """"" & pythonExe & """ -X utf8 -m uvicorn app.main:app --host 127.0.0.1 --port 8000 > """ & logFile & """ 2>&1"""
WshShell.Run cmd, 0, False

' 4. Wait up to 15 seconds (checking every 500 ms) until HTTP 200 OK
isReady = False
For i = 1 To 30
    WScript.Sleep 500
    If IsServerUp(checkUrl) Then
        isReady = True
        Exit For
    End If
Next

' 5. Open browser ONLY if server confirmed 200 OK; otherwise notify user to check server.log
If isReady Then
    WshShell.Run appUrl, 1, False
Else
    MsgBox "No se pudo iniciar el servidor local en " & appUrl & " tras 15 segundos." & vbCrLf & _
           "Revisa el archivo server.log en la carpeta del proyecto para ver el motivo.", vbExclamation, "Catalogo Star Wars Canon"
End If
