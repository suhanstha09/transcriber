=== Nepal Police Call Transcriber - Windows Operator Checklist ===

1. PREREQUISITES
   - Windows 10/11 (8 GB RAM minimum)
   - Linphone Desktop for Windows
   - Headset with microphone and Linphone audio routed through the default playback device

2. ONE-TIME SETUP (run as Administrator PowerShell)
   powershell -ExecutionPolicy Bypass -File .\deploy\install_windows.ps1

   This will:
   • Create C:\CallTranscriber\venv\ isolated Python environment
   • Install: sherpa-onnx, pyaudiowpatch, numpy, websockets, rapidfuzz, psutil
   • Copy the transcriber files and configure automatic startup
   • Copy StartTranscriber.vbs to Windows Startup folder (auto-launch at login)
   • Launch the worker automatically

3. FIRST RUN
   - After install, the worker auto-launches (no terminal window visible)
   - Web UI available at: open web/index.html in your browser
   - WebSocket: ws://127.0.0.1:8766
   - UDP hook listener: 127.0.0.1:8767

4. OPERATION
   - The worker continuously monitors the default microphone and Windows playback (WASAPI loopback)
   - Transcription starts when speech is detected on both sides within 10 seconds; operator speech alone will not start it
   - A 15-second quiet period on both sides ends the detected call and closes its transcript
   - The web UI "Pick Up / Start Call" and "End Call" controls remain available for manual operation
   - Playback monitoring includes audio from all apps routed to the default output device
   - Speaker indicators show CALLER/OPERATOR labels
   - Incident auto-classifies via keyword matching (8 Nepal Police categories)
   - Press "Save Note" for operator annotations
   - Click "Open Txt" to view/export the .txt transcript

5. TRANSCRIPTS
   - Saved to: %USERPROFILE%\Desktop\CallTranscripts\Call_YYYY-MM-DD_HH-MM-SS_<CallerID>.txt
   - All recognized lines during one detected call are appended to that call's single file
   - UTF-8-sig encoding with BOM header, incident label, dispatch info
   - Auto-saved every 400ms debounce + on call-end flush

6. LANGUAGE SWITCHING
   - Web UI: use "Set Lang" → "ne" (Nepali) or "hi" (Hindi)
   - Models: models/ne/model.int8.onnx and models/hi/model.int8.onnx
   - Tokens: models/tokens.txt (shared)

7. TROUBLESHOOTING
   - No audio: Verify headset is selected as default playback device in Windows Sound Settings
   - No automatic start: Confirm Linphone playback is routed to the default Windows output device and both caller/operator audio are audible
   - Transcription stalls: Ensure 8 GB RAM is available; sherpa-onnx INT8 models are lightweight
   - Wrong language: Switch lang via UI; models must be present in ./models/

=== End of Checklist ===