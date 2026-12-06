# CTF Writeup Studio

An automated documentation companion for Capture The Flag (CTF) players and security researchers. Capture solving workflows, preserve evidence, generate clear technical writeups, check competition rules, and export submission-ready reports.

## Features

- **Live Session Recorder**: Track commands, exit codes, and terminal outputs from PowerShell, CMD, Bash, or WSL with automatic secret and credential redaction, plus live screen recording proof.
- **Evidence Vault**: Store screenshots, Burp HTTP request/response pairs, Wireshark captures, exploit outputs, and logs with SHA-256 cryptographic hashing.
- **Tool Integrations (Burp Suite, Wireshark & Host CLI)**: Import Burp Suite XML exports or paste raw HTTP pairs, dissect `.pcap`/`.pcapng`/`tshark` JSON captures, auto-discover local tools (`tshark`, `nmap`, `curl`, `python`), and generate ready-to-use Burp Jython and TShark live-pipe connectors.
- **AI Explainer**: Generate grounded, 7-point practitioner explanations with MITRE ATT&CK technique mapping and anti-AI-slop verification.
- **Markdown Writeup Editor**: Split-screen live preview editor with custom templates (HackTheBox, PicoCTF, standard research formats), synchronized scrolling, and autosave.
- **Compliance & Rule Checker**: Verify writeups against competition rules, detect accidental flag disclosures, ensure required sections, and meet contest guidelines.
- **One-Click Export & Sigma Rules**: Export writeups into Markdown (`.md`), PDF, HTML, Word (`.docx`), **Sigma Detection Rules (`.yml`)** with MITRE ATT&CK tags, or bundled ZIP packages containing all referenced evidence.

## Quick Start

### Backend
```bash
cd backend
pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### Frontend
```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` in your browser.
