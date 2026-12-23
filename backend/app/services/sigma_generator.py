import datetime
import re
import uuid
from typing import Any, Dict, List, Optional
from urllib.parse import quote, unquote, unquote_plus

from app.models.challenge import Challenge
from app.models.evidence import Evidence
from app.models.session import TerminalCommand
from app.models.writeup import WriteupDocument


MITRE_KEYWORD_MAP = [
    (r"\b(sqli|sql injection|union select|sqlmap)\b", "attack.initial_access", "attack.t1190", "SQL Injection / Exploit Public-Facing Application"),
    (r"\b(ssrf|server-side request forgery|169\.254\.169\.254)\b", "attack.initial_access", "attack.t1190", "SSRF / Exploit Public-Facing Application"),
    (r"\b(jwt|json web token|key confusion|hs256|rs256|credential|password|token|secret)\b", "attack.credential_access", "attack.t1552", "Unsecured Credentials / Token Forgery"),
    (r"\b(sudo|suid|privesc|privilege escalation|gtfobins|kernel)\b", "attack.privilege_escalation", "attack.t1548.003", "Privilege Escalation / Sudo Abuse"),
    (r"(\bxss\b|cross-site scripting|<script|onerror=|\balert\()", "attack.execution", "attack.t1059.007", "JavaScript / Client-Side Execution"),
    (r"\b(bash|powershell|cmd\.exe|reverse shell|/bin/sh|python3 -c)\b", "attack.execution", "attack.t1059", "Command and Scripting Interpreter"),
    (r"\b(nmap|ffuf|gobuster|dirb|feroxbuster|nikto|scan)\b", "attack.discovery", "attack.t1046", "Network Service Discovery"),
]


# Attack strings that can show up in the address of a request.
PAYLOAD_PATTERNS = [
    r"""['"]?[ \t]*\b(?:or|and)\b[ \t]+['"]?(\w+)['"]?[ \t]*=[ \t]*['"]?\1\b""",
    r"\bunion[ \t]+(?:all[ \t]+)?select\b",
    r"169\.254\.169\.254",
    r"(?:\.\./){2,}(?:[\w.-]+/?)*",
    r"/etc/passwd\b",
    r"<script\b",
    r"\bonerror[ \t]*=",
]
SYSTEM_FOLDERS = ("/etc/", "/home/", "/usr/", "/tmp/", "/var/", "/bin/", "/sbin/", "/root/", "/proc/", "/opt/", "/dev/", "/lib/", "/mnt/")
PLACEHOLDER = "REPLACE_WITH_AN_INDICATOR"


def _find_payloads(text: str) -> List[str]:
    return [m.group(0).strip() for p in PAYLOAD_PATTERNS for m in re.finditer(p, text, re.IGNORECASE)]


def _log_forms(payload: str) -> List[str]:
    """The ways a payload can be written in a web server log: plain or URL-encoded."""
    partly = quote(payload, safe="=-/.:()*,")
    spaces_only = payload.replace(" ", "%20")
    forms = [payload, spaces_only, payload.replace(" ", "+"), partly, partly.replace("%20", "+"), quote(payload, safe="-.")]
    return list(dict.fromkeys(forms))


def _http_requests(raw: str) -> List[str]:
    """Only the requests. Normal responses can contain text that looks like an attack."""
    blocks = re.findall(r"#### Request\s*```http\r?\n(.*?)\n```", raw, re.DOTALL)
    return blocks or [re.split(r"^HTTP/\d", raw, maxsplit=1, flags=re.MULTILINE)[0]]


def _is_http(item: Evidence) -> bool:
    raw = getattr(item, "raw_content", None) or ""
    return (getattr(item, "category", "") or "").lower() in ("burp_export", "http_traffic") or "HTTP/" in raw


def _sigma_value(value: str) -> str:
    """* and ? are wildcards in Sigma."""
    return _yaml_quote(value.replace("*", "\\*").replace("?", "\\?"))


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
        "\n".join(
            "\n".join(_http_requests(ev.raw_content)) if _is_http(ev) else ev.raw_content
            for ev in evidence_items if getattr(ev, "raw_content", None)
        ),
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
    body_payload = False

    def add_target(target: str) -> None:
        """Takes the path and any attack string from a requested address."""
        path, _, query = target.partition("?")
        http_paths.append(path)
        http_payloads.extend(_find_payloads(unquote(path)) + _find_payloads(unquote_plus(query)))

    for ev in evidence_items:
        raw = getattr(ev, "raw_content", None) or ""
        ev_cat = (getattr(ev, "category", "") or "").lower()
        if _is_http(ev):
            for request in _http_requests(raw):
                m = re.match(r"\s*(GET|POST|PUT|DELETE|PATCH|OPTIONS)\s+(\S+)", request)
                if not m:
                    continue
                http_methods.append(m.group(1))
                add_target(re.sub(r"^https?://[^/?]+", "", m.group(2)))
                body = re.split(r"\r?\n\r?\n", request, maxsplit=1)
                body_payload = body_payload or bool(len(body) > 1 and _find_payloads(unquote_plus(body[1])))
        if ev_cat in ("pcap", "network_scan"):
            ips = re.findall(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", raw)
            network_ips.extend([ip for ip in ips if not ip.startswith(("127.", "0."))][:5])

    for c in commands:
        cmd_str = getattr(c, "command", "") or ""
        if cmd_str.strip():
            cli_commands.append(cmd_str.strip())

    # Requests, commands and addresses written as code in the writeup
    blocks = re.findall(r"```\w*\r?\n([\s\S]*?)```", md_text)
    use_block_commands = not cli_commands
    for block in blocks:
        for line in block.splitlines():
            line = line.strip()
            m = re.match(r"^(GET|POST|PUT|DELETE|PATCH|OPTIONS)\s+(/.*?)(?:\s+HTTP/[\d.]+)?$", line)
            if m:
                http_methods.append(m.group(1))
                add_target(m.group(2))
            elif use_block_commands and line and not line.startswith("#") and len(line) < 180:
                cli_commands.append(line)

    inline_code = re.findall(r"`([^`\n]+)`", re.sub(r"```[\s\S]*?```", "", md_text))
    for code in inline_code:
        if re.match(r"^/[\w./-]+(\?.*)?$", code) and not f"{code}/".startswith(SYSTEM_FOLDERS):
            add_target(code)
    for text in cli_commands + blocks + inline_code:
        for target in re.findall(r"https?://[^/\s'\"`<>]+(/[^\s\"`<>]*)", text):
            add_target(target.rstrip("'"))
    http_payloads.extend(_find_payloads(unquote(md_text)))

    # Deduplicate cleanly
    http_paths = list(dict.fromkeys(p for p in http_paths if p and p != "/"))[:8]
    http_methods = list(dict.fromkeys(http_methods))[:5]
    http_payloads = list({p.lower(): p for p in reversed(http_payloads)}.values())[::-1][:6]
    cli_commands = list(dict.fromkeys(cli_commands))[:8]
    network_ips = list(dict.fromkeys(network_ips))[:8]

    # Decide best Sigma logsource
    if http_paths or http_payloads:
        logsource = {"category": "webserver"}
    elif network_ips and not cli_commands:
        logsource = {"category": "network_connection"}
    elif category == "web" and not cli_commands:
        logsource = {"category": "webserver"}
    else:
        logsource = {"category": "process_creation", "product": "linux"}

    rule_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"ctf-writeup-studio:{chal_name}"))
    today = datetime.date.today().isoformat()
    desc_summary = f"Detects exploitation indicators documented in '{chal_name}'."
    if matched_descriptions:
        desc_summary += f" Mapped techniques: {', '.join(dict.fromkeys(matched_descriptions[:3]))}."

    level = "high"
    falsepositives = ["Authorized security testing and CTF lab exercises"]
    if logsource["category"] == "webserver" and http_paths and not http_payloads:
        level = "low"
        falsepositives.append("Normal visits to the same page, because no attack string was found in the address")
        if body_payload:
            desc_summary += " The attack string was in the request body, which web server logs usually leave out."
    elif not (http_payloads or network_ips or cli_commands):
        level = "informational"
        desc_summary += f" No indicators were found, so replace {PLACEHOLDER} before using this rule."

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
        if http_paths:
            selection_names.append("selection_http")
            lines.append("    selection_http:")
            if http_methods:
                lines.append("        cs-method:")
                for m in http_methods:
                    lines.append(f"            - {_yaml_quote(m)}")
            lines.append("        cs-uri-stem|contains:")
            for p in http_paths:
                lines.append(f"            - {_sigma_value(p)}")
        if http_payloads:
            forms = list(dict.fromkeys(form for pl in http_payloads for form in _log_forms(pl)))
            selection_names.append("selection_payload")
            lines.append("    selection_payload:")
            for field in ("cs-uri-query", "cs-uri-stem"):
                lines.append(f"        - {field}|contains:")
                for form in forms:
                    lines.append(f"              - {_sigma_value(form)}")
        if not selection_names:
            selection_names.append("selection_http")
            lines.extend([
                "    selection_http:",
                f"        cs-uri-query|contains: {_yaml_quote(PLACEHOLDER)}",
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
                lines.append(f"            - {_sigma_value(c[:100])}")
        else:
            lines.append(f"            - {_yaml_quote(PLACEHOLDER)}")

    condition = " and ".join(selection_names)
    lines.extend([
        f"    condition: {condition}",
        "falsepositives:",
        *[f"    - {fp}" for fp in falsepositives],
        f"level: {level}",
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
