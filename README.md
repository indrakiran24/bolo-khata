# Bolo Khata: voice ledger for kirana shops

Say "Ramesh ne 200 ka udhaar liya, kal dega" and it is recorded. Ask "Ramesh ka kitna baaki hai?" and it answers aloud.

## Run
    docker compose up --build
Open http://localhost:8080 in **Chrome or Edge** and allow the microphone.

## Core flow
Speak -> transcript -> parsed (name, amount, credit/repayment, due date) -> read back -> say "haan" to save -> ask balance.

## Voice commands
- `Ramesh ne 200 ka udhaar liya, kal dega` (credit)
- `Ramesh ne 100 wapas diye` (repayment)
- `Ramesh ka kitna baaki hai` (balance)
- `Ramesh ko reminder bhejo` (WhatsApp reminder link)
- `Aaj ka hisaab` (summary), `galat, hatao` (undo last)
Languages: Hindi, Telugu, English and mixed speech. Pick the language at the top.

## Notes
No API keys needed. Parsing is rule-based and runs in the browser; data stays in localStorage. Speech uses the browser Web Speech API (Chrome/Edge).
