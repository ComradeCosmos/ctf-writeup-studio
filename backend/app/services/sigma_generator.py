import datetime
import re
import uuid
from typing import Any, Dict, List, Optional

from app.models.challenge import Challenge
from app.models.evidence import Evidence
from app.models.session import TerminalCommand
from app.models.writeup import WriteupDocument


MITRE_KEYWORD_MAP = [
    (r"\b(sqli|sql injection|union select|sqlmap)\b", "attack.initial_access", "attack.t1190", "SQL Injection / Exploit Public-Facing Application"),
    (r"\b(ssrf|server-side request forgery|169\.254\.169\.254)\b", "attack.initial_access", "attack.t1190", "SSRF / Exploit Public-Facing Application"),
    (r"\b(jwt|json web token|key confusion|hs256|rs256|credential|password|token|secret)\b", "attack.credential_access", "attack.t1552", "Unsecured Credentials / Token Forgery"),
    (r"\b(sudo|suid|privesc|privilege escalation|gtfobins|kernel)\b", "attack.privilege_escalation", "attack.t1548.003", "Privilege Escalation / Sudo Abuse"),
    (r"\b(xss|cross-site scripting|script|onerror=|alert\()\b", "attack.execution", "attack.t1059.007", "JavaScript / Client-Side Execution"),
    (r"\b(bash|powershell|cmd\.exe|reverse shell|/bin/sh|python3 -c)\b", "attack.execution", "attack.t1059", "Command and Scripting Interpreter"),
    (r"\b(nmap|ffuf|gobuster|dirb|feroxbuster|nikto|scan)\b", "attack.discovery", "attack.t1046", "Network Service Discovery"),
    (r"\b(curl|wget|http|burp|wireshark|pcap)\b", "attack.command_and_control", "attack.t1071.001", "Application Layer Protocol: Web Protocols"),
]


def _yaml_quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ").strip()
    return f'"{escaped}"'


def generate_sigma_rule(
    challenge: Optional[Challenge] = None,
    writeup: Optional[WriteupDocument] = None,
    writeup_markdown: Optional[str] = None,
    evidence_items: Optional[List[Evidence]] = None,
    commands: Optional[List[TerminalCommand]] = None,
    title_override: Optional[str] = None,
    author_override: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Synthesizes a valid Sigma Detection Rule (YAML) from a CTF writeup,
    recorded commands, and Evidence Vault artifacts (Burp HTTP pairs, PCAPs, terminal logs).
    """
    evidence_items = evidence_items or []
    commands = commands or []

    md_text = writeup_markdown or (writeup.content_markdown if writeup else "") or ""
    chal_name = title_override or (challenge.name if challenge else None) or (writeup.title if writeup else "CTF Investigation")
    author = author_override or (writeup.author if writeup else None) or "CTF Writeup Studio"
    category = (challenge.category if challenge else "Web").lower()

    combined_corpus = "\n".join([
        chal_name,
        md_text,
        "\n".join(c.command for c in commands if getattr(c, "command", None)),
        "\n".join((ev.raw_content or "") for ev in evidence_items if getattr(ev, "raw_content", None)),
    ])

    # Extract explicit T-codes (e.g. T1190, T1552.001) and keyword-mapped MITRE ATT&CK tags
    tags = set()
    explicit_ttps = re.findall(r"\b(T\d{4}(?:\.\d{3})?)\b", combined_corpus, re.IGNORECASE)
    for t in explicit_ttps:
        tags.add(f"attack.{t.lower()}")

    matched_descriptions = []
    for pattern, tactic, tech, desc in MITRE_KEYWORD_MAP:
        if re.search(pattern, combined_corpus, re.IGNORECASE):
            tags.add(tactic)
            tags.add(tech)
            matched_descriptions.append(desc)

    if not tags:
        tags.update(["attack.initial_access", "attack.t1190"])

    # Gather HTTP/Burp indicators vs CLI process indicators vs Network/PCAP indicators
    http_paths: List[str] = []
    http_methods: List[str] = []
    http_payloads: List[str] = []
    cli_commands: List[str] = []
    network_ips: List[str] = []

    for ev in evidence_items:
        raw = getattr(ev, "raw_content", None) or ""
        ev_cat = (getattr(ev, "category", "") or "").lower()
        if ev_cat in ("burp_export", "http_traffic") or "HTTP/" in raw:
            for m in re.finditer(r"^(GET|POST|PUT|DELETE|PATCH|OPTIONS)\s+([^\s\r\n]+)", raw, re.MULTILINE):
                http_methods.append(m.group(1))
                http_paths.append(m.group(2).split("?")[0])
            for pat in [r"union\s+select", r"169\.254\.169\.254", r"\.\./\.\./", r"<script", r"eyJ[A-Za-z0-9_-]{10,}"]:
                found = re.findall(pat, raw, re.IGNORECASE)
                http_payloads.extend(found[:3])
        if ev_cat in ("pcap", "network_scan"):
            ips = re.findall(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", raw)
            network_ips.extend([ip for ip in ips if not ip.startswith(("127.", "0."))][:5])

    for c in commands:
        cmd_str = getattr(c, "command", "") or ""
        if cmd_str.strip():
            cli_commands.append(cmd_str.strip())

    # Also extract code-block commands from markdown if no live DB commands
    if not cli_commands:
        for block in re.findall(r"```(?:bash|sh|powershell|http)?\n([\s\S]*?)```", md_text):
            for line in block.splitlines():
                line = line.strip()
                if line and not line.startswith("#") and len(line) < 180:
                    if re.match(r"^(GET|POST|PUT|DELETE)\s+/", line):
                        parts = line.split()
                        http_methods.append(parts[0])
                        http_paths.append(parts[1].split("?")[0])
                    else:
                        cli_commands.append(line)

    # Deduplicate cleanly
    http_paths = list(dict.fromkeys(p for p in http_paths if p and p != "/"))[:8]
    http_methods = list(dict.fromkeys(http_methods))[:5]
    http_payloads = list(dict.fromkeys(http_payloads))[:6]
    cli_commands = list(dict.fromkeys(cli_commands))[:8]
    network_ips = list(dict.fromkeys(network_ips))[:8]

    # Decide best Sigma logsource
    if http_paths or http_payloads or category == "web":
        logsource = {"category": "webserver"}
    elif network_ips and not cli_commands:
        logsource = {"category": "network_connection"}
    else:
        logsource = {"category": "process_creation", "product": "linux"}

    rule_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"ctf-writeup-studio:{chal_name}"))
    today = datetime.date.today().isoformat()
    desc_summary = f"Detects exploitation indicators documented in '{chal_name}'."
    if matched_descriptions:
        desc_summary += f" Mapped techniques: {', '.join(dict.fromkeys(matched_descriptions[:3]))}."

    lines = [
        f"title: {_yaml_quote(f'CTF Detection - {chal_name}')}",
        f"id: {rule_id}",
        "status: experimental",
        f"description: {_yaml_quote(desc_summary)}",
        "references:",
        "    - https://attack.mitre.org/",
        f"author: {_yaml_quote(author)}",
        f"date: {today}",
        "tags:",
    ]
    for t in sorted(tags):
        lines.append(f"    - {t}")

    lines.append("logsource:")
    for k, v in logsource.items():
        lines.append(f"    {k}: {v}")

    lines.append("detection:")
    selection_names = []

    if logsource["category"] == "webserver":
        if http_paths or http_methods:
            selection_names.append("selection_http")
            lines.append("    selection_http:")
            if http_methods:
                lines.append("        cs-method:")
                for m in http_methods:
                    lines.append(f"            - {_yaml_quote(m)}")
            if http_paths:
                lines.append("        cs-uri-stem|contains:")
                for p in http_paths:
                    lines.append(f"            - {_yaml_quote(p)}")
        if http_payloads:
            selection_names.append("selection_payload")
            lines.append("    selection_payload:")
            lines.append("        cs-uri-query|contains:")
            for pl in http_payloads:
                lines.append(f"            - {_yaml_quote(pl)}")
        if not selection_names:
            selection_names.append("selection_http")
            lines.extend([
                "    selection_http:",
                "        cs-uri-query|contains:",
                '            - "union select"',
                '            - "../"',
            ])
    elif logsource["category"] == "network_connection":
        selection_names.append("selection_net")
        lines.append("    selection_net:")
        lines.append("        DestinationIp:")
        for ip in network_ips:
            lines.append(f"            - {_yaml_quote(ip)}")
    else:
        selection_names.append("selection_cli")
        lines.append("    selection_cli:")
        lines.append("        CommandLine|contains:")
        if cli_commands:
            for c in cli_commands:
                lines.append(f"            - {_yaml_quote(c[:100])}")
        else:
            lines.append(f"            - {_yaml_quote(chal_name)}")

    condition = " or ".join(selection_names) if len(selection_names) > 1 else selection_names[0]
    lines.extend([
        f"    condition: {condition}",
        "falsepositives:",
        "    - Authorized security testing and CTF lab exercises",
        "level: high",
        "",
    ])

    yaml_text = "\n".join(lines)
    return {
        "rule_id": rule_id,
        "title": f"CTF Detection - {chal_name}",
        "logsource": logsource,
        "tags": sorted(tags),
        "yaml": yaml_text,
    }
