# CTF Writeup Studio — Version 1

Local-first workspace for Capture The Flag (CTF) competitions and security research. Record terminal sessions, store SHA-256 verified evidence, draft structured technical writeups, validate competition rules, and export submission-ready packages.

## Versions

| Version | Branch | Focus | Visit |
| :--- | :--- | :--- | :--- |
| **Version 1** *(Current)* | `version-1` (`main`) | Core writeup studio, session recorder, evidence vault, AI explainer, compliance checker, and document exports | [Browse Version 1](https://github.com/ComradeCosmos/ctf-writeup-studio/tree/version-1) |
| **Version 2** | `version-2` | Adds Burp Suite XML/HTTP pair import, Burp Jython extension, Wireshark/PCAP/TShark dissector, host tool runner, and Sigma YAML export | [Browse Version 2](https://github.com/ComradeCosmos/ctf-writeup-studio/tree/version-2) |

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

The backend prints a link ending in `#token=...`. Open it once on port 5173, for example `http://localhost:5173/#token=...`, so that this browser may run commands. See [HELP_AND_DOCUMENTATION.md](HELP_AND_DOCUMENTATION.md) for API routes and operational details.

## Security

This app runs terminal commands on your computer, so:

- **Update if you have an older copy.** Earlier versions let any website you visited, or anyone on your network, run commands while the app was running.
- **Access token**: running commands and reading shell history need the token in the link printed at startup. It is random, created on first run, and stored in `backend/data/access_token`. Delete that file and restart to replace it.
- **Local only**: the start scripts and Docker Compose listen on your own computer only. Requests from other websites and unknown host names are refused.

Other programs on your computer can still reach the endpoints that do not run commands, such as evidence import. Do not expose the app to a network.

## License

[MIT](LICENSE)
