# Manual iPhone Safari verification checklist

> **Status: PENDING.** No item below has been performed yet (as of 2026-10-28).

Automated tests cover desktop Chrome and an iPhone-sized viewport in Chromium, plus
server-side handling of MP4/AAC audio. None of that is a Safari test: an emulated
viewport or an MP4 test file says nothing about real iOS permission prompts,
recording, playback or Home Screen behaviour. Run this checklist on a physical iPhone
and record the results. Do not mark an item as passed unless you performed it.

Device / iOS version: ____________   Safari version: ____________   Date: ____________
SwissVoice URL: `https://____________.ts.net`   Tester: ____________

## 1. HTTPS access

- [ ] URL opens with a lock icon and no certificate warning
- [ ] `https://<host>/api/health` shows `{"status":"ok", ...}`
- [ ] The same URL does **not** open from a device outside the tailnet
- [ ] (If `SWISSVOICE_ACCESS_TOKEN` is set) the app asks for the token; a wrong token is rejected

## 2. Microphone permissions

- [ ] No permission prompt appears when the page loads (microphone is not requested automatically)
- [ ] First tap on the mic button shows the iOS permission prompt
- [ ] **Deny** → the app shows "Microphone access was denied…" and does not crash
- [ ] After allowing it in Settings → Safari → Microphone (or the aA menu → Website Settings), recording works
- [ ] Recording indicator (orange dot) disappears after stopping

## 3. Audio recording

- [ ] Timer counts up while recording; the button shows a stop icon and pulses
- [ ] Recording stops on tap; recording stops automatically at 2:00
- [ ] Double-tapping the mic button does not start two recordings
- [ ] Locking the screen or switching apps during recording does not leave the app stuck (note behaviour: ____________)
- [ ] Recording with AirPods / Bluetooth headset (optional): ____________

## 4. Audio playback

- [ ] The preview player appears after stopping and plays the recording audibly
- [ ] Duration shown in the player is plausible
- [ ] **Discard** removes the recording; a new recording can be made

## 5. Transcription

- [ ] Nothing is uploaded before pressing **Transcribe** (optional: check server log)
- [ ] Local Whisper: transcript appears; processing time is shown
- [ ] OpenAI (if configured): cloud notice and consent checkbox appear before the first upload; transcript appears
- [ ] Compare mode: both results appear for the same recording
- [ ] Server history shows the recording with `content_type` `audio/mp4` (Safari records MP4/AAC)
- [ ] Copy button copies the text (paste into Notes to check)
- [ ] Correct text → Save correction → WER/CER appear
- [ ] Delete in history removes the entry

## 6. Home Screen installation

- [ ] Share → Add to Home Screen shows the SwissVoice name and red microphone icon
- [ ] App opens full screen (no Safari address bar)
- [ ] Microphone permission works inside the Home Screen app
- [ ] Recording, transcription and history work inside the Home Screen app
- [ ] After a server update, reopening the app loads the new version

## 7. Screen layout

- [ ] Portrait: mic button visible without scrolling; no horizontal scrolling
- [ ] Text inputs do not zoom the page when focused
- [ ] Content is not hidden behind the notch / Dynamic Island or the home indicator
- [ ] Dark mode (Settings → Display) renders readable colours
- [ ] Landscape (optional): layout still usable
- [ ] Large text (Settings → Accessibility → Larger Text) remains usable

## Result

- Overall: ☐ pass ☐ pass with issues ☐ fail
- Issues found:
