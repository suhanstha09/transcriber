Set WshShell = CreateObject("WScript.Shell")
Do While True
    ' Launch pythonw.exe silently; it will start the worker and run until exit
    result = WshShell.Run("""C:\CallTranscriber\venv\Scripts\pythonw.exe C:\CallTranscriber\worker_windows.py""", 0, True)
    ' If the worker exits (unexpected error), wait and retry after 5 seconds
    WScript.Sleep(5000)
Loop