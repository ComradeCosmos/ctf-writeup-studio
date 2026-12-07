# CTF Writeup Studio (Version 2)

Local-first documentation workspace for CTF competitions, TryHackMe/HackTheBox labs, and security research. Captures terminal sessions, HTTP request/response pairs, and packet captures with SHA-256 verification, maps findings to MITRE ATT&CK, and exports writeups or Sigma detection rules.

## Branches

- **`version-1`** (`main`): Core CTF Writeup Studio (session recorder, evidence vault, AI explainer, writeup editor, compliance checker, and document exports).
- **`version-2`** (`feat/burp-wireshark-sigma-integration`): Adds Burp Suite XML/HTTP pair import, Burp Jython extension generator, Wireshark/PCAP/TShark dissection, host tool discovery, and Sigma YAML detection rule export.

## Features

- **Live Session Recorder**: Execute and log commands from PowerShell, CMD, Bash, or WSL with exit codes, durations, secret redaction, and screen recording proof.
- **Evidence Vault**: Store screenshots, Burp HTTP pairs, PCAP captures, and command logs with automatic SHA-256 integrity hashes.
- **Tool Integrations**:
  - **Burp Suite**: Import *Save items* XML exports, paste raw HTTP request/response pairs, or load the generated Jython extension (`burp_ctf_studio_connector.py`) to send traffic straight from Burp Proxy/Repeater.
  - **Wireshark / TShark**: Dissect `.pcap`, `.pcapng`, `tshark` JSON, and `.pdml` files (protocols, IPs, DNS queries, HTTP traffic) or use the generated `tshark` capture pipe script.
  - **Host Tooling**: Auto-detect local `wireshark`, `tshark`, `nmap`, `sqlmap`, `curl`, and `python` binaries with direct execution into the Evidence Vault.
- **AI Explainer**: 7-point technical breakdown anchored to recorded commands and MITRE ATT&CK references.
- **Markdown Writeup Editor**: Split-pane live preview with templates, synchronized scrolling, and `localStorage` autosave.
- **Compliance Checker**: Validates writeups against competition rules and redacts sensitive tokens.
- **Export Center**: Export to Markdown (`.md`), PDF, HTML, Word (`.docx`), **Sigma Rule (`.yml`)**, or a bundled `.zip` containing the writeup, Sigma rule, manifest, and evidence.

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
