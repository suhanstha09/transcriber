NEPAL POLICE CALL TRANSCRIBER - WINDOWS DEPLOYMENT

REQUIREMENTS
- Windows 10 or 11, 64-bit, with at least 8 GB RAM
- Python 3 installed and available as the Python launcher (py.exe) or python.exe
- Linphone Desktop and a headset; set the headset as the default Windows audio device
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
- Open C:\CallTranscriber\web\index.html in Edge or Chrome.
- The worker connects locally at ws://127.0.0.1:8766. The softphone hook
  listener is bound to 127.0.0.1:8767; neither listener is exposed to the LAN.
- Audio is captured from the default microphone and Windows playback device.
- Use the incoming softphone integration to start/end calls. The UI also has
  manual start/end controls for operator workflows.
- Set the language to Nepali or Hindi. Incident category and dispatch are
  detected automatically and can be overridden in the UI.
- Transcript edits and recognized speech are saved automatically.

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
  device and Linphone audio is routed through that output.
- If the page shows disconnected, confirm the worker is running and open the
  installed page from C:\CallTranscriber\web\index.html.
- If recognition models are missing, restore models\ne\model.int8.onnx,
  models\hi\model.int8.onnx, and models\tokens.txt from the deployment bundle.
