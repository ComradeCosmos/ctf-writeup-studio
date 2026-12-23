import base64
import datetime
import json
import os
import re
import shutil
import struct
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional


def detect_installed_tools() -> List[Dict[str, Any]]:
    """Detects common security and network analysis tools available on the local machine."""
    tool_specs = [
        {
            "id": "burpsuite",
            "name": "Burp Suite",
            "category": "Web Proxy & HTTP Interception",
            "bins": ["burpsuite", "BurpSuite", "BurpSuiteCommunity", "BurpSuitePro"],
            "win_paths": [
                os.path.expandvars(r"%LOCALAPPDATA%\Programs\BurpSuite\BurpSuite.exe"),
                r"C:\Program Files\BurpSuite\BurpSuite.exe",
                r"C:\Program Files\BurpSuiteCommunity\BurpSuiteCommunity.exe",
                r"C:\Program Files\BurpSuitePro\BurpSuitePro.exe",
                os.path.expandvars(r"%LOCALAPPDATA%\Programs\BurpSuiteCommunity\BurpSuiteCommunity.exe"),
                os.path.expandvars(r"%LOCALAPPDATA%\Programs\BurpSuitePro\BurpSuitePro.exe"),
            ],
            "integration_mode": "XML Export / Raw HTTP Pair / Webhook",
        },
        {
            "id": "wireshark",
            "name": "Wireshark",
            "category": "Packet Capture & Protocol Analysis",
            "bins": ["wireshark"],
            "win_paths": [
                r"C:\Program Files\Wireshark\Wireshark.exe",
                r"C:\Program Files (x86)\Wireshark\Wireshark.exe",
            ],
            "integration_mode": "PCAP / PCAPNG / PDML / JSON Import",
        },
        {
            "id": "tshark",
            "name": "TShark (Wireshark CLI)",
            "category": "CLI Packet Dissection",
            "bins": ["tshark"],
            "win_paths": [
                r"C:\Program Files\Wireshark\tshark.exe",
                r"C:\Program Files (x86)\Wireshark\tshark.exe",
            ],
            "integration_mode": "JSON / PCAP Dissection",
        },
        {
            "id": "nmap",
            "name": "Nmap",
            "category": "Network Discovery & Port Scanning",
            "bins": ["nmap"],
            "win_paths": [
                r"C:\Program Files (x86)\Nmap\nmap.exe",
                r"C:\Program Files\Nmap\nmap.exe",
            ],
            "integration_mode": "Terminal Runner & XML Output",
        },
        {
            "id": "sqlmap",
            "name": "SQLMap",
            "category": "SQL Injection Automation",
            "bins": ["sqlmap"],
            "win_paths": [],
            "integration_mode": "Terminal Runner & Log Capture",
        },
        {
            "id": "curl",
            "name": "cURL",
            "category": "HTTP Client",
            "bins": ["curl"],
            "win_paths": [r"C:\Windows\System32\curl.exe"],
            "integration_mode": "Terminal Runner & HTTP Evidence",
        },
        {
            "id": "python",
            "name": "Python",
            "category": "Exploit Scripting",
            "bins": ["python", "python3", "py"],
            "win_paths": [],
            "integration_mode": "Terminal Runner",
        },
    ]

    results: List[Dict[str, Any]] = []
    for spec in tool_specs:
        found_path: Optional[str] = None
        for b in spec["bins"]:
            p = shutil.which(b)
            if p:
                found_path = p
                break
        if not found_path:
            for wp in spec["win_paths"]:
                if wp and os.path.exists(wp):
                    found_path = wp
                    break

        results.append({
            "id": spec["id"],
            "name": spec["name"],
            "category": spec["category"],
            "installed": found_path is not None,
            "path": found_path,
            "integration_mode": spec["integration_mode"],
        })
    return results


def _decode_burp_blob(elem: Optional[ET.Element]) -> str:
    if elem is None or not elem.text:
        return ""
    raw = elem.text.strip()
    is_b64 = (elem.attrib.get("base64", "false").lower() == "true")
    if is_b64:
        try:
            decoded = base64.b64decode(raw)
            return decoded.decode("utf-8", errors="replace")
        except Exception:
            return raw
    return raw


def parse_burp_xml(xml_bytes: bytes) -> Dict[str, Any]:
    """
    Parses Burp Suite 'Save items' XML export (<items><item>...</item></items>).
    Extracts full HTTP request/response pairs, endpoints, status codes, and MIME types.
    """
    text = xml_bytes.decode("utf-8", errors="replace")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError(f"Invalid Burp Suite XML file: {exc}")

    items_out: List[Dict[str, Any]] = []
    hosts = set()
    methods = set()
    paths = set()

    for idx, item in enumerate(root.findall(".//item"), start=1):
        url = (item.findtext("url") or "").strip()
        host_elem = item.find("host")
        host = (host_elem.text or "").strip() if host_elem is not None else ""
        host_ip = host_elem.attrib.get("ip", "") if host_elem is not None else ""
        port = (item.findtext("port") or "").strip()
        protocol = (item.findtext("protocol") or "http").strip()
        method = (item.findtext("method") or "GET").strip()
        path = (item.findtext("path") or "/").strip()
        status = (item.findtext("status") or "").strip()
        mimetype = (item.findtext("mimetype") or "").strip()
        time_str = (item.findtext("time") or "").strip()
        comment = (item.findtext("comment") or "").strip()

        req_text = _decode_burp_blob(item.find("request"))
        resp_text = _decode_burp_blob(item.find("response"))

        if host:
            hosts.add(host)
        if method:
            methods.add(method)
        if path:
            paths.add(path.split("?")[0])

        items_out.append({
            "index": idx,
            "time": time_str,
            "protocol": protocol,
            "host": host,
            "host_ip": host_ip,
            "port": port,
            "method": method,
            "path": path,
            "url": url or f"{protocol}://{host}:{port}{path}",
            "status": int(status) if status.isdigit() else status,
            "mimetype": mimetype,
            "comment": comment,
            "request": req_text,
            "response": resp_text,
        })

    if not items_out:
        raise ValueError("No <item> entries found in Burp Suite XML export.")

    return {
        "source": "burp_xml",
        "item_count": len(items_out),
        "hosts": sorted(hosts),
        "methods": sorted(methods),
        "paths": sorted(paths)[:50],
        "items": items_out,
    }


def format_burp_pair_markdown(item: Dict[str, Any]) -> str:
    """Formats a single HTTP request/response pair into clean Markdown for writeups & Evidence Vault."""
    host_ip = item.get("host_ip")
    lines = [
        f"### HTTP Pair: {item.get('method', 'GET')} {item.get('url', '')}",
        f"- **Host**: `{item.get('host', '')}`" + (f" ({host_ip})" if host_ip and host_ip != "N/A" else ""),
        f"- **Status**: `{item.get('status', 'N/A')}` | **MIME**: `{item.get('mimetype', 'unknown')}`",
    ]
    if item.get("comment"):
        lines.append(f"- **Analyst Note**: {item['comment']}")
    lines.extend([
        "",
        "#### Request",
        "```http",
        (item.get("request") or "").strip(),
        "```",
        "",
        "#### Response",
        "```http",
        (item.get("response") or "")[:8000].strip(),
        "```",
    ])
    return "\n".join(lines)


def _parse_ipv4_packet(pkt_data: bytes, link_type: int = 1) -> Optional[Dict[str, Any]]:
    """Minimal pure-Python Ethernet/IPv4/TCP/UDP/HTTP/DNS dissector for standard PCAP files."""
    offset = 0
    if link_type == 1:  # Ethernet
        if len(pkt_data) < 14:
            return None
        eth_type = struct.unpack("!H", pkt_data[12:14])[0]
        if eth_type == 0x8100 and len(pkt_data) >= 18:  # VLAN tag
            eth_type = struct.unpack("!H", pkt_data[16:18])[0]
            offset = 18
        elif eth_type == 0x0800:
            offset = 14
        else:
            return {"protocol": f"ETH(0x{eth_type:04x})", "length": len(pkt_data)}
    elif link_type == 101:  # Raw IP
        offset = 0
    elif link_type == 113:  # Linux cooked capture (SLL)
        if len(pkt_data) < 16:
            return None
        offset = 16
    else:
        return {"protocol": f"LINK({link_type})", "length": len(pkt_data)}

    if len(pkt_data) < offset + 20:
        return None

    ver_ihl = pkt_data[offset]
    version = ver_ihl >> 4
    if version != 4:
        return {"protocol": f"IPv{version}", "length": len(pkt_data)}

    ihl = (ver_ihl & 0x0F) * 4
    proto_num = pkt_data[offset + 9]
    src_ip = ".".join(str(b) for b in pkt_data[offset + 12:offset + 16])
    dst_ip = ".".join(str(b) for b in pkt_data[offset + 16:offset + 20])
    l4_offset = offset + ihl

    info: Dict[str, Any] = {
        "src_ip": src_ip,
        "dst_ip": dst_ip,
        "length": len(pkt_data),
        "protocol": "IPv4",
    }

    payload = b""
    if proto_num == 6 and len(pkt_data) >= l4_offset + 20:  # TCP
        src_port, dst_port = struct.unpack("!HH", pkt_data[l4_offset:l4_offset + 4])
        tcp_hdr_len = ((pkt_data[l4_offset + 12] >> 4) * 4)
        payload = pkt_data[l4_offset + tcp_hdr_len:]
        info["src_port"] = src_port
        info["dst_port"] = dst_port
        info["protocol"] = "TCP"
    elif proto_num == 17 and len(pkt_data) >= l4_offset + 8:  # UDP
        src_port, dst_port = struct.unpack("!HH", pkt_data[l4_offset:l4_offset + 4])
        payload = pkt_data[l4_offset + 8:]
        info["src_port"] = src_port
        info["dst_port"] = dst_port
        info["protocol"] = "UDP"
    elif proto_num == 1:
        info["protocol"] = "ICMP"

    if payload:
        text_preview = payload[:240].decode("utf-8", errors="ignore")
        if re.match(r"^(GET|POST|PUT|DELETE|HEAD|OPTIONS|PATCH|HTTP/1\.[01])\b", text_preview):
            info["protocol"] = "HTTP"
            first_line = text_preview.splitlines()[0] if text_preview.splitlines() else ""
            info["summary"] = first_line[:160]
            host_match = re.search(r"(?im)^Host:\s*([^\r\n]+)", text_preview)
            if host_match:
                info["http_host"] = host_match.group(1).strip()
        elif info.get("dst_port") == 53 or info.get("src_port") == 53:
            info["protocol"] = "DNS"
            # Extract printable labels from DNS question section
            labels = re.findall(r"[a-zA-Z0-9-]{2,63}(?:\.[a-zA-Z0-9-]{2,63})+", payload[12:].decode("latin-1", errors="ignore"))
            if labels:
                info["dns_query"] = labels[0]
                info["summary"] = f"DNS {labels[0]}"

    return info


def parse_wireshark_capture(file_bytes: bytes, filename: str) -> Dict[str, Any]:
    """
    Parses Wireshark/tshark outputs:
    - .json (tshark -T json)
    - .pdml / .xml (Wireshark PDML export)
    - .pcap (libpcap binary capture)
    - .pcapng (basic summary + optional tshark dissection if available)
    """
    ext = Path(filename).suffix.lower()

    if ext == ".json":
        try:
            data = json.loads(file_bytes.decode("utf-8", errors="replace"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid tshark JSON file: {exc}")
        if not isinstance(data, list):
            raise ValueError("Expected JSON array from tshark -T json.")
        packets = []
        protocols = {}
        ips = set()
        dns_queries = set()
        http_summaries = []
        for idx, pkt in enumerate(data[:500], start=1):
            layers = pkt.get("_source", {}).get("layers", {})
            ip_layer = layers.get("ip", {})
            tcp_layer = layers.get("tcp", {})
            udp_layer = layers.get("udp", {})
            http_layer = layers.get("http", {})
            dns_layer = layers.get("dns", {})
            frame_layer = layers.get("frame", {})
            proto_str = frame_layer.get("frame.protocols", "unknown").split(":")[-1].upper()
            protocols[proto_str] = protocols.get(proto_str, 0) + 1
            src_ip = ip_layer.get("ip.src", "")
            dst_ip = ip_layer.get("ip.dst", "")
            if src_ip:
                ips.add(src_ip)
            if dst_ip:
                ips.add(dst_ip)
            summary = ""
            if http_layer:
                summary = next((k for k in http_layer.keys() if k.startswith(("GET ", "POST ", "PUT ", "HTTP/"))), "HTTP traffic")
                http_summaries.append(summary)
            elif dns_layer:
                q = str(dns_layer)
                m = re.search(r"'dns\.qry\.name':\s*'([^']+)'", q)
                if m:
                    dns_queries.add(m.group(1))
                    summary = f"DNS {m.group(1)}"
            packets.append({
                "index": idx,
                "protocol": proto_str,
                "src_ip": src_ip,
                "dst_ip": dst_ip,
                "src_port": tcp_layer.get("tcp.srcport") or udp_layer.get("udp.srcport"),
                "dst_port": tcp_layer.get("tcp.dstport") or udp_layer.get("udp.dstport"),
                "length": int(frame_layer.get("frame.len", 0) or 0),
                "summary": summary,
            })
        return {
            "source": "tshark_json",
            "packet_count": len(data),
            "protocols": protocols,
            "unique_ips": sorted(ips),
            "dns_queries": sorted(dns_queries),
            "http_summaries": http_summaries[:30],
            "packets": packets[:100],
        }

    if ext in (".pdml", ".xml"):
        try:
            root = ET.fromstring(file_bytes.decode("utf-8", errors="replace"))
        except ET.ParseError as exc:
            raise ValueError(f"Invalid PDML XML file: {exc}")
        packets = []
        protocols: Dict[str, int] = {}
        ips = set()
        for idx, pkt in enumerate(root.findall(".//packet")[:500], start=1):
            protos = [p.attrib.get("name", "").upper() for p in pkt.findall("proto") if p.attrib.get("name") not in ("geninfo", "frame")]
            top_proto = protos[-1] if protos else "UNKNOWN"
            protocols[top_proto] = protocols.get(top_proto, 0) + 1
            src_ip = ""
            dst_ip = ""
            for f in pkt.findall(".//field"):
                name = f.attrib.get("name", "")
                if name == "ip.src":
                    src_ip = f.attrib.get("show", "")
                elif name == "ip.dst":
                    dst_ip = f.attrib.get("show", "")
            if src_ip:
                ips.add(src_ip)
            if dst_ip:
                ips.add(dst_ip)
            packets.append({"index": idx, "protocol": top_proto, "src_ip": src_ip, "dst_ip": dst_ip})
        return {
            "source": "wireshark_pdml",
            "packet_count": len(packets),
            "protocols": protocols,
            "unique_ips": sorted(ips),
            "dns_queries": [],
            "http_summaries": [],
            "packets": packets[:100],
        }

    # Binary PCAP parsing
    if len(file_bytes) >= 24:
        magic = file_bytes[:4]
        endian = None
        if magic in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1"):
            endian = "<"
        elif magic in (b"\xa1\xb2\xc3\xd4", b"\xa1\xb2\x3c\x4d"):
            endian = ">"

        if endian:
            _, _, _, _, _, _, link_type = struct.unpack(f"{endian}IHHIIII", file_bytes[:24])
            pos = 24
            packets = []
            protocols: Dict[str, int] = {}
            ips = set()
            dns_queries = set()
            http_summaries = []
            idx = 0
            while pos + 16 <= len(file_bytes) and idx < 2000:
                ts_sec, ts_usec, incl_len, orig_len = struct.unpack(f"{endian}IIII", file_bytes[pos:pos + 16])
                pos += 16
                if pos + incl_len > len(file_bytes):
                    break
                pkt_bytes = file_bytes[pos:pos + incl_len]
                pos += incl_len
                idx += 1
                parsed = _parse_ipv4_packet(pkt_bytes, link_type)
                if parsed:
                    proto = parsed.get("protocol", "UNKNOWN")
                    protocols[proto] = protocols.get(proto, 0) + 1
                    if parsed.get("src_ip"):
                        ips.add(parsed["src_ip"])
                    if parsed.get("dst_ip"):
                        ips.add(parsed["dst_ip"])
                    if parsed.get("dns_query"):
                        dns_queries.add(parsed["dns_query"])
                    if proto == "HTTP" and parsed.get("summary"):
                        http_summaries.append(parsed["summary"])
                    if len(packets) < 100:
                        parsed["index"] = idx
                        parsed["timestamp"] = datetime.datetime.utcfromtimestamp(ts_sec).strftime("%H:%M:%S")
                        packets.append(parsed)
            return {
                "source": "pcap",
                "packet_count": idx,
                "protocols": protocols,
                "unique_ips": sorted(ips),
                "dns_queries": sorted(dns_queries),
                "http_summaries": http_summaries[:30],
                "packets": packets,
            }

        # PCAPNG magic: 0x0A0D0D0A
        if magic == b"\x0a\x0d\x0d\x0a":
            return {
                "source": "pcapng",
                "packet_count": 0,
                "protocols": {"PCAPNG": 1},
                "unique_ips": [],
                "dns_queries": [],
                "http_summaries": [],
                "packets": [],
                "note": "PCAPNG binary stored in Evidence Vault with SHA-256. Export as libpcap (.pcap) or tshark JSON for inline packet dissection.",
            }

    raise ValueError(f"Unsupported capture format for '{filename}'. Supported: .pcap, .pcapng, tshark .json, .pdml/.xml.")
