# CTF Writeup Studio

Local-first documentation workspace for Capture The Flag (CTF) competitions and security research. Record terminal sessions, store SHA-256 verified evidence, draft structured technical writeups, validate competition rules, and export submission-ready packages.

## Branches

- **`version-1`** (`main`): Core CTF Writeup Studio.
- **`version-2`** (`feat/burp-wireshark-sigma-integration`): Extended release with Burp Suite XML/HTTP pair import, Burp Jython extension generator, Wireshark/PCAP/TShark dissection, host tool discovery, and Sigma YAML detection rule export.

## Features

- **Live Session Recorder**: Execute and log commands from PowerShell, CMD, Bash, or WSL with exit codes, durations, secret redaction, and screen recording proof.
- **Evidence Vault**: Store screenshots, network captures, exploit outputs, and logs with automatic SHA-256 integrity hashes.
- **AI Explainer**: 7-point technical breakdown anchored to recorded commands and MITRE ATT&CK references.
- **Markdown Writeup Editor**: Split-pane live preview with templates, synchronized scrolling, and `localStorage` autosave.
- **Compliance Checker**: Validates writeups against competition rules, checks required sections, and redacts sensitive tokens.
- **Export Center**: Export to Markdown (`.md`), PDF, HTML, Word (`.docx`), or a bundled `.zip` containing the writeup, manifest, and evidence.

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

Open `http://127.0.0.1:5173` in your browser. See [HELP_AND_DOCUMENTATION.md](HELP_AND_DOCUMENTATION.md) for API and operational details.

## License

[MIT](LICENSE)
