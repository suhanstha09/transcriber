NEPAL POLICE CALL TRANSCRIBER - WINDOWS DEPLOYMENT

REQUIREMENTS
- Windows 10 or 11, 64-bit, with at least 8 GB RAM
- Python 3 installed and available as the Python launcher (py.exe) or python.exe
- MicroSIP and a headset; set the headset as the default Windows audio device
- Both bundled recognition models and models\tokens.txt (approximately 400 MB total)
- Internet access to install Python packages, or compatible offline wheels in deploy\wheels

INSTALLATION
1. Copy/extract the complete deployment folder, including models, onto the PC.
2. Sign in as the Windows operator account, then open PowerShell as Administrator.
3. From the extracted folder, run:
   powershell -ExecutionPolicy Bypass -File .\deploy\install_windows.ps1

The installer creates C:\CallTranscriber with an isolated Python environment,
copies only the Windows runtime files and model assets, installs dependencies,
and adds a hidden auto-start launcher to the current user's Startup folder.
It also starts the worker immediately unless one is already running. Re-running
the installer does not start a duplicate worker.

STARTING AND USING
- Use the Call Transcriber Chrome extension for the transcription dashboard.
- The worker connects locally at ws://127.0.0.1:8766. The softphone hook
  listener is bound to 127.0.0.1:8767; neither listener is exposed to the LAN.
- Audio is captured from the default microphone and Windows playback device.
- Set up MicroSIP call commands as described below to send caller ID and call
  state to the worker. The UI also has manual start/end controls.
- Set the language to Nepali or Hindi. Incident category and dispatch are
  detected automatically and can be overridden in the UI.
- Transcript edits and recognized speech are saved automatically.

CHROME EXTENSION FOR THE INCIDENT REPORTING SYSTEM
- In Chrome, open chrome://extensions and turn on Developer mode.
- Select "Load unpacked" and choose C:\CallTranscriber\chrome_extension.
- Click the Call Transcriber toolbar button to open its full dashboard. It
  replaces the separate web page as the main UI; keep the local worker running.
- Start MicroSIP once so it creates its settings file, then close it and run:
  powershell -ExecutionPolicy Bypass -File C:\CallTranscriber\deploy\configure_microsip.ps1
  The configurator backs up `microsip.ini` and sets MicroSIP's incoming,
  connected, and ended call commands. Portable installs can pass their INI
  path with `-ConfigPath`. Restart MicroSIP after configuration. MicroSIP
  documents these command settings at https://www.microsip.org/help#advanced.
- MicroSIP passes the incoming SIP user/number to its incoming-call command.
  The helper sends that value only to the local transcriber worker.
- To fill an IRS form, open the form and click the extension toolbar button.
  The dashboard opens or focuses in another tab and remembers the form tab.
- The dashboard reads the active transcript locally and drafts a description
  from the longest caller sentence. The draft is editable; click "Fill IRS
  form" to fill a visible field labeled Description.
- The extension also fills a matching phone/caller-number field with the
  incoming MicroSIP number. If no number field or caller ID is found, the
  dashboard reports that and fills only the description.
- If multiple description fields are found, choose the intended field. Review
  the filled form yourself; the extension never submits it.
- To update the extension after reinstalling, open chrome://extensions and
  select the extension's reload button.

TRANSCRIPTS AND UPDATES
- Transcripts are saved under the signed-in user's Desktop\CallTranscripts
  folder as UTF-8 text files.
- The Startup launcher starts the worker at each login and retries if it exits.
- To update, rerun the installer. If the worker was already running, restart
  it or sign out and back in for the updated code to take effect.
- To uninstall, remove StartTranscriber.vbs from the current user's Startup
  folder and then remove C:\CallTranscriber when the worker is stopped. Copy
  any required transcripts elsewhere before removing the installation.

TROUBLESHOOTING
- If installation fails, read the PowerShell error and check that Python 3,
  disk space, and package download access are available.
- If audio is missing, verify the headset is the default Windows input/output
  device and MicroSIP audio is routed through that output.
- If the page shows disconnected, confirm the worker is running and open the
  Call Transcriber dashboard from the Chrome extension.
- If recognition models are missing, restore models\ne\model.int8.onnx,
  models\hi\model.int8.onnx, and models\tokens.txt from the deployment bundle.
