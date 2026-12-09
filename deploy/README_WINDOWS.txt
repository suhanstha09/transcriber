=== Nepal Police Call Transcriber - Windows Operator Checklist ===

1. PREREQUISITES
   - Windows 10/11 (8 GB RAM minimum)
   - MicroSIP installed (Windows version) OR Linphone installed (Linux version)
   - Headset with microphone (WASAPI Loopback on playback headset for caller audio)

2. ONE-TIME SETUP (run as Administrator PowerShell)
   powershell -ExecutionPolicy Bypass -File .\deploy\install_windows.ps1

   This will:
   • Create C:\CallTranscriber\venv\ isolated Python environment
   • Install: sherpa-onnx, pyaudiowpatch, numpy, websockets, rapidfuzz, psutil
   • Copy: worker_windows.py, incident_classifier.py, nepali_normalizer.py
   • Locate %APPDATA%\MicroSIP\microsip.ini and inject softphone hook commands:
        cmdIncomingCall  -> deploy\softphone_hook.py incoming
        cmdCallAnswer    -> deploy\softphone_hook.py call_start
        cmdCallStart     -> deploy\softphone_hook.py call_start
        cmdCallEnd       -> deploy\softphone_hook.py call_end
   • Copy StartTranscriber.vbs to Windows Startup folder (auto-launch at login)
   • Launch the worker automatically

3. MICROSIP CONFIGURATION (after install)
   - Edit %APPDATA%\MicroSIP\microsip.ini if auto-injection missed any commands
   - Ensure these lines exist (or add them under a [Commands] section):
        cmdIncomingCall="C:\CallTranscriber\deploy\softphone_hook.py" incoming
        cmdCallAnswer="C:\CallTranscriber\deploy\softphone_hook.py" call_start
        cmdCallStart="C:\CallTranscriber\deploy\softphone_hook.py" call_start
        cmdCallEnd="C:\CallTranscriber\deploy\softphone_hook.py" call_end
   - Restart MicroSIP application after editing

4. FIRST RUN
   - After install, the worker auto-launches (no terminal window visible)
   - Web UI available at: open web/index.html in your browser
   - WebSocket: ws://127.0.0.1:8766
   - UDP hook listener: 127.0.0.1:8767

5. OPERATION
   - The worker continuously monitors the default microphone and Windows playback (WASAPI loopback)
   - Transcription starts automatically when speech is detected on both sides within 10 seconds
   - Transcription ends after 15 seconds without detected speech on either side
   - The web UI "Pick Up / Start Call" and "End Call" controls remain available for manual operation
   - Playback monitoring includes audio from all apps routed to the default output device
   - Speaker indicators show CALLER/OPERATOR labels
   - Incident auto-classifies via keyword matching (8 Nepal Police categories)
   - Press "Save Note" for operator annotations
   - Click "Open Txt" to view/export the .txt transcript

6. TRANSCRIPTS
   - Saved to: %USERPROFILE%\Desktop\CallTranscripts\Call_YYYY-MM-DD_HH-MM-SS_<CallerID>.txt
   - UTF-8-sig encoding with BOM header, incident label, dispatch info
   - Auto-saved every 400ms debounce + on call-end flush

7. LANGUAGE SWITCHING
   - Web UI: use "Set Lang" → "ne" (Nepali) or "hi" (Hindi)
   - Models: models/ne/model.int8.onnx and models/hi/model.int8.onnx
   - Tokens: models/tokens.txt (shared)

8. TROUBLESHOOTING
   - No audio: Verify headset is selected as default playback device in Windows Sound Settings
   - MicroSIP not responding: Check that softphone hook commands in microsip.ini point to the correct absolute path
   - Transcription stalls: Ensure 8 GB RAM is available; sherpa-onnx INT8 models are lightweight
   - Wrong language: Switch lang via UI; models must be present in ./models/

=== End of Checklist ===