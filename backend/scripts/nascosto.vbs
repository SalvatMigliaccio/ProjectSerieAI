' Lancia uno script .cmd SENZA finestra, per le attivita' pianificate di Windows.
' Uso: wscript.exe //B //Nologo nascosto.vbs <script.cmd> [argomenti...]
' Aspetta la fine dello script (bWaitOnReturn = True) e ne restituisce il codice
' di uscita, cosi' il limite di durata e l'esito dell'attivita' restano veri.
Option Explicit
Dim sh, cmd, i, codice
If WScript.Arguments.Count = 0 Then WScript.Quit 2
cmd = """" & WScript.Arguments(0) & """"
For i = 1 To WScript.Arguments.Count - 1
    cmd = cmd & " """ & WScript.Arguments(i) & """"
Next
Set sh = CreateObject("WScript.Shell")
codice = sh.Run("cmd.exe /c """ & cmd & """", 0, True)
WScript.Quit codice
