# CTF Writeup Studio — Version 2

Local-first workspace for CTF competitions, TryHackMe/HackTheBox labs, and security research. Record terminal sessions, capture Burp Suite HTTP pairs and Wireshark packet captures with SHA-256 verification, map findings to MITRE ATT&CK, and export writeups or Sigma detection rules.

## Versions

| Version | Branch | Focus | Visit |
| :--- | :--- | :--- | :--- |
| **Version 1** | `version-1` (`main`) | Core writeup studio, session recorder, evidence vault, AI explainer, compliance checker, and document exports | [Browse Version 1](https://github.com/ComradeCosmos/ctf-writeup-studio/tree/version-1) |
| **Version 2** *(Current)* | `version-2` | Adds Burp Suite XML/HTTP pair import, Burp Jython extension, Wireshark/PCAP/TShark dissector, host tool runner, and Sigma YAML export | [Browse Version 2](https://github.com/ComradeCosmos/ctf-writeup-studio/tree/version-2) |

## What's Included in Version 2

### Tool Integrations & Traffic Capture
- **Burp Suite**: Import *Save items* XML exports, paste raw HTTP request/response pairs, or load the generated Jython extension (`burp_ctf_studio_connector.py`) to send traffic directly from Burp Proxy/Repeater.
- **Wireshark / TShark**: Dissect `.pcap`, `.pcapng`, `tshark` JSON, and `.pdml` files (protocols, IPs, DNS queries, HTTP highlights) or use the generated `tshark` capture pipe script.
- **Host Tooling Discovery**: Auto-detect local `wireshark`, `tshark`, `nmap`, `sqlmap`, `curl`, and `python` binaries and run checks directly into the Evidence Vault.

### Core Workspace
- **Live Session Recorder**: Execute and log commands from PowerShell, CMD, Bash, or WSL with exit codes, durations, secret redaction, and screen recording proof.
- **Evidence Vault**: Store screenshots, HTTP pairs, PCAPs, and command logs with automatic SHA-256 integrity hashes.
- **AI Explainer**: 7-point technical breakdown anchored to recorded commands and MITRE ATT&CK references.
- **Markdown Writeup Editor**: Split-pane live preview with templates, synchronized scrolling, and `localStorage` autosave.
- **Compliance Checker**: Validates writeups against competition rules and redacts sensitive tokens.

### Export Center
- **Writeups & Bundles**: Export to Markdown (`.md`), PDF, HTML, Word (`.docx`), or a `.zip` package containing the writeup, Sigma rule, manifest, and evidence.
- **Sigma Detection Rules (`.yml`)**: Automatically generate Sigma rules from writeup content, Burp HTTP paths/payloads, PCAP IPs, and MITRE ATT&CK tags.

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

Open `http://127.0.0.1:5173` in your browser. See [HELP_AND_DOCUMENTATION.md](HELP_AND_DOCUMENTATION.md) for API routes and operational details.

## License

[MIT](LICENSE)
