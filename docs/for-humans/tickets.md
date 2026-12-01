# Where the tickets stand

Last updated: 2026-11-29. Keep this page up to date whenever a ticket is opened, closed or changes place in the order. The reasons behind each decision are in the comments of the tickets and in `docs/agents/memory.md`.

Ticket links: `https://github.com/BimBim134/vibe-audioModem/issues/<number>`.

## Done

- **v1 is finished.** The spec (#1) is closed. Release `v1.0` carries the Windows and macOS archives. On the conference day, the application was tried between two pocket radios (VHF and UHF) with an audio interface, and the signals were received perfectly.
- Closed along the way: the Windows archive (#22), the Listening band (#27), the 3 to 4 dB investigation (#28).
- **v1.1 is published** (2026-11-27, with the Windows and macOS archives): settings kept (#52), Callsign (#53), TX blanking (#49), Lead-in (#45), PTT through Hamlib (#42), warning when a Signal is arriving (#54), history with a CSV export (#39), the log file (#60), and the manual drafted (#51, to be proofread). All closed except #51. Still to do for them: the loopback latency measure of the sound card (in #23) and the real radios.
- **v1.2 is published** (2026-11-29, with the Windows and macOS archives): parallel Signals (#64), the Preset and the number of Signals next to the message, TX blanking that can be turned off, the listening band with one frequency and a Reset, the zip of the receptions, the composer as pictures. Parallel Signals through a real radio limiter is still to be tried (#64, #23).

## Now, in this order

| Order | Ticket           | What it does                                                                                                                                                                                     | Waits for                             |
| :---- | :--------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | :------------------------------------ |
| 8     | #51              | (drafted and published, to proofread) The manual (French and English, F1); the PDF for the releases is still to build                                                                                 | #52                                   |
| 9     | #29              | The page reachable from other devices on the local network, with a QR code and a token                                                                                                           | #52                                   |
| 11    | #46, then #56    | Bench scenarios for impulsive noise and carriers, then the processing in front of the receiver if it is worth it                                                                                 | #56 waits for #46                     |

- **#57, choose where the history database and the kept receptions are stored** (new, `needs-triage`). Open question: `settings.json` lives in the receptions folder today, so it would have to move to a fixed place.

- **#55, the wide-band study, is done and closed** (2026-11-29): a wide Signal does not buy sensitivity, the place of the Signal does (up to 16 dB), and 8 tones of 20 ms give about 40 bit/s at -10 dB. Report: `docs/measurements/wide-band/report.html`. Ideas that come from it: help the operator to choose the quietest place to send, a faster Preset to try on radios, and parallel Signals (a bench experiment first, then a `v2` ticket).

- **#64, parallel Signals** (new, 2026-11-29): the Frames of a long Message go out side by side on up to N Signals, a tone spacing and a half apart. Implemented on `dev` (setting, estimate, sending, receiving, page, manual); to confirm on real radios (the limiter) and to optimise (the quiet places).

## Waiting for hardware or the field

- **#23, the field campaign.** Stays open for the systematic campaign. It now also holds the measure of the tail of a real radio (PTT release, squelch tail) with a borrowed interface, since there is no Digirig at home.

## Later (label `v2`)

- **Several Signals at once**, in this order: #30 (measure how they disturb each other), #31 (search rules that know about frequency), #32 (successive interference cancellation), then #34 (remove the Listening band). #44 (receive the three Presets without choosing one) and #43 (images, behind the wider Preset) come after.
- **The protocol**, to rework together: #33 (telling stations apart), #37 (locator), #47 (rooms like an IRC chat), #48 (mesh). The Callsign stays a setting that prefixes the text until then.
- **#50**, the translation of the page (French, English, then machine-translated languages), moved to `v2` on 2026-11-27 to reach the turbo bench (#55) sooner.
- **#40**, a Linux package (.deb, AppImage or another format).
- **#58**, a command line: send, listen and run the application from a terminal, with no browser (new, `needs-triage`). To narrow first: a headless mode, or real commands.
- **#66**, an Android app: a spike with Chaquopy (the Python engine inside an APK, the page in a WebView) and an external USB sound card (new, 2026-12-01, `needs-info`). It waits for the phone and sound card models of the radio amateurs who asked for it.

## Decisions in a nutshell

- First users: FM on VHF and UHF, in a group, so one transmitter at a time on a channel. HF and several Signals at once come later.
- TX blanking is always on. Its margin is the end of playback, plus the output latency, plus 250 ms, adjustable.
- The Lead-in is off by default.
- PTT goes through Hamlib; VOX stays the default.
- The remote access is off by default, local network only, protected by a token, with no HTTPS.
- A slow, wide mode over the whole 2,400 Hz was considered and dropped: little gain, and FM threshold effects make the receiver the limit.

The words used here (Lead-in, TX blanking, Callsign, Signal, Preset...) are defined in `GLOSSARY.md`.
