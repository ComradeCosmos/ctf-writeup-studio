import json
import subprocess
import re
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.access import require_token
from app.core.config import settings
from app.core.database import get_db
from app.models.challenge import Challenge
from app.models.competition import Competition
from app.services.evidence_vault import EvidenceVaultService
from app.services.tool_policy import ToolArgsError, check_args
from app.services.tool_parsers import (
    detect_installed_tools,
    format_burp_pair_markdown,
    parse_burp_xml,
    parse_wireshark_capture,
)

router = APIRouter(prefix="/integrations", tags=["Tool Integrations (Burp, Wireshark & Webhooks)"])


def _resolve_comp_and_chal(db: Session, competition_id: Optional[str], challenge_id: Optional[str]):
    chal = None
    if challenge_id:
        chal = db.query(Challenge).filter(Challenge.id == challenge_id).first()
    if not chal:
        chal = db.query(Challenge).first()

    comp_id = competition_id or (chal.competition_id if chal else None)
    if not comp_id:
        comp = db.query(Competition).first()
        comp_id = comp.id if comp else "COMP-DEFAULT"
    chal_id = chal.id if chal else (challenge_id or "CHAL-DEFAULT")
    return comp_id, chal_id


@router.get("/tools")
def list_installed_tools():
    """Detects local security tools (Burp Suite, Wireshark, TShark, Nmap, SQLMap, etc.)."""
    return {"tools": detect_installed_tools()}


@router.post("/burp/import")
async def import_burp_xml(
    file: UploadFile = File(...),
    competition_id: Optional[str] = Form(None),
    challenge_id: Optional[str] = Form(None),
    solution_step: str = Form("Exploitation"),
    save_individual: bool = Form(True),
    db: Session = Depends(get_db),
):
    """
    Parses a Burp Suite 'Save items' XML export, extracts HTTP request/response pairs,
    and stores them in the Evidence Vault with SHA-256 integrity hashes.
    """
    raw_bytes = await file.read()
    try:
        parsed = parse_burp_xml(raw_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    comp_id, chal_id = _resolve_comp_and_chal(db, competition_id, challenge_id)
    stored_evidence: List[Dict[str, Any]] = []

    if save_individual:
        for item in parsed["items"][:25]:
            md_pair = format_burp_pair_markdown(item)
            safe_path_slug = item["path"].strip("/").replace("/", "_")[:32] or "root"
            fname = f"burp_{item['method']}_{safe_path_slug}_{item['index']}.http"
            ev, _ = EvidenceVaultService.store_evidence_file(
                db=db,
                competition_id=comp_id,
                challenge_id=chal_id,
                original_filename=fname,
                file_bytes=md_pair.encode("utf-8"),
                category="burp_export",
                file_type="text/markdown",
                source="burp",
                solution_step=solution_step,
                user_description=f"Burp Suite {item['method']} {item['url']} (HTTP {item['status']})",
                raw_content=md_pair,
            )
            stored_evidence.append({
                "id": ev.id,
                "filename": ev.original_filename,
                "sha256_hash": ev.sha256_hash,
                "method": item["method"],
                "url": item["url"],
                "status": item["status"],
            })
    else:
        combined_md = "\n\n---\n\n".join(format_burp_pair_markdown(item) for item in parsed["items"])
        ev, _ = EvidenceVaultService.store_evidence_file(
            db=db,
            competition_id=comp_id,
            challenge_id=chal_id,
            original_filename=file.filename or "burp_export.xml",
            file_bytes=raw_bytes,
            category="burp_export",
            file_type="application/xml",
            source="burp",
            solution_step=solution_step,
            user_description=f"Burp Suite XML bundle ({parsed['item_count']} HTTP pairs)",
            raw_content=combined_md[:24000],
        )
        stored_evidence.append({
            "id": ev.id,
            "filename": ev.original_filename,
            "sha256_hash": ev.sha256_hash,
        })

    return {
        "status": "imported",
        "source": "burp_xml",
        "item_count": parsed["item_count"],
        "hosts": parsed["hosts"],
        "methods": parsed["methods"],
        "items": parsed["items"][:25],
        "stored_evidence": stored_evidence,
    }


class BurpRawPairRequest(BaseModel):
    request: str
    response: str = ""
    url: str = "http://target.local/"
    method: str = "GET"
    status: Optional[int] = None
    comment: str = ""
    competition_id: Optional[str] = None
    challenge_id: Optional[str] = None
    solution_step: str = "Exploitation"


@router.post("/burp/raw-pair")
def import_burp_raw_pair(payload: BurpRawPairRequest, db: Session = Depends(get_db)):
    """Stores a raw HTTP request/response pair (copied from Burp Repeater/Proxy) into Evidence Vault."""
    if not payload.request.strip():
        raise HTTPException(status_code=400, detail="HTTP request content cannot be empty.")

    comp_id, chal_id = _resolve_comp_and_chal(db, payload.competition_id, payload.challenge_id)
    first_line = payload.request.strip().splitlines()[0]
    parts = first_line.split()
    method = parts[0] if len(parts) >= 1 else payload.method
    path = parts[1] if len(parts) >= 2 else "/"

    # Burp sends the raw response, so read the status and type from it.
    head = re.split(r"\r?\n\r?\n", payload.response.lstrip(), maxsplit=1)[0]
    status_line = re.match(r"HTTP/[\d.]+\s+(\d{3})\b", head)
    content_type = re.search(r"^content-type:\s*([^;\r\n]+)", head, re.IGNORECASE | re.MULTILINE)

    item = {
        "method": method,
        "url": payload.url if payload.url != "http://target.local/" else path,
        "host": payload.url,
        "host_ip": "N/A",
        "status": payload.status or (status_line.group(1) if status_line else "N/A"),
        "mimetype": content_type.group(1).strip() if content_type else "unknown",
        "comment": payload.comment,
        "request": payload.request,
        "response": payload.response,
    }
    md_pair = format_burp_pair_markdown(item)
    slug = path.strip("/").replace("/", "_")[:28] or "pair"
    fname = f"burp_pair_{method}_{slug}.http"

    ev, _ = EvidenceVaultService.store_evidence_file(
        db=db,
        competition_id=comp_id,
        challenge_id=chal_id,
        original_filename=fname,
        file_bytes=md_pair.encode("utf-8"),
        category="http_traffic",
        file_type="text/markdown",
        source="burp",
        solution_step=payload.solution_step,
        user_description=payload.comment or f"HTTP {method} {item['url']}",
        raw_content=md_pair,
    )

    return {
        "status": "stored",
        "evidence_id": ev.id,
        "filename": ev.original_filename,
        "sha256_hash": ev.sha256_hash,
        "markdown": md_pair,
    }


@router.post("/wireshark/import")
async def import_wireshark_capture(
    file: UploadFile = File(...),
    competition_id: Optional[str] = Form(None),
    challenge_id: Optional[str] = Form(None),
    solution_step: str = Form("Reconnaissance"),
    db: Session = Depends(get_db),
):
    """
    Parses Wireshark/tshark captures (.pcap, .pcapng, tshark .json, .pdml/.xml),
    extracts protocol summaries, unique IPs, DNS queries, and HTTP traffic,
    and seals the capture in the Evidence Vault.
    """
    raw_bytes = await file.read()
    filename = file.filename or "capture.pcap"
    try:
        parsed = parse_wireshark_capture(raw_bytes, filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    comp_id, chal_id = _resolve_comp_and_chal(db, competition_id, challenge_id)

    summary_lines = [
        f"### Wireshark Capture Summary: {filename}",
        f"- **Format**: `{parsed['source']}` | **Packets**: `{parsed['packet_count']}`",
        f"- **Protocols**: `{json.dumps(parsed['protocols'])}`",
    ]
    if parsed.get("unique_ips"):
        summary_lines.append(f"- **Observed IPs**: {', '.join(f'`{ip}`' for ip in parsed['unique_ips'][:20])}")
    if parsed.get("dns_queries"):
        summary_lines.append(f"- **DNS Queries**: {', '.join(f'`{q}`' for q in parsed['dns_queries'][:15])}")
    if parsed.get("http_summaries"):
        summary_lines.append("- **HTTP Highlights**:")
        for h in parsed["http_summaries"][:15]:
            summary_lines.append(f"  - `{h}`")
    if parsed.get("note"):
        summary_lines.append(f"- **Note**: {parsed['note']}")

    summary_md = "\n".join(summary_lines)
    ev, _ = EvidenceVaultService.store_evidence_file(
        db=db,
        competition_id=comp_id,
        challenge_id=chal_id,
        original_filename=filename,
        file_bytes=raw_bytes,
        category="pcap",
        file_type="application/vnd.tcpdump.pcap",
        source="wireshark",
        solution_step=solution_step,
        user_description=f"Wireshark {parsed['source']} ({parsed['packet_count']} packets)",
        raw_content=summary_md,
    )

    return {
        "status": "imported",
        "evidence_id": ev.id,
        "filename": ev.original_filename,
        "sha256_hash": ev.sha256_hash,
        "analysis": parsed,
        "markdown": summary_md,
    }


class WebhookIngestRequest(BaseModel):
    tool: str = "custom"
    category: str = "http_traffic"
    filename: str = "tool_ingest.txt"
    content: str
    description: str = ""
    competition_id: Optional[str] = None
    challenge_id: Optional[str] = None
    solution_step: str = "Exploitation"


@router.post("/ingest")
def webhook_ingest_artifact(payload: WebhookIngestRequest, db: Session = Depends(get_db)):
    """Generic webhook endpoint for Burp extensions, tshark pipes, or external scripts."""
    if not payload.content.strip():
        raise HTTPException(status_code=400, detail="Content cannot be empty.")
    comp_id, chal_id = _resolve_comp_and_chal(db, payload.competition_id, payload.challenge_id)
    ev, _ = EvidenceVaultService.store_evidence_file(
        db=db,
        competition_id=comp_id,
        challenge_id=chal_id,
        original_filename=payload.filename,
        file_bytes=payload.content.encode("utf-8"),
        category=payload.category,
        file_type="text/plain",
        source=payload.tool,
        solution_step=payload.solution_step,
        user_description=payload.description or f"Ingested from {payload.tool}",
        raw_content=payload.content[:24000],
    )
    return {
        "status": "ingested",
        "evidence_id": ev.id,
        "sha256_hash": ev.sha256_hash,
        "tool": payload.tool,
    }


# These values are written into scripts that people run, so quotes and line breaks must not get through.
ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}\z"
URL_PATTERN = r"^https?://[A-Za-z0-9.:\[\]-]+(/[A-Za-z0-9._~/-]*)?\z"


@router.get("/connectors/burp-extension")
def get_burp_extension_script(
    competition_id: Optional[str] = Query(None, pattern=ID_PATTERN),
    challenge_id: Optional[str] = Query(None, pattern=ID_PATTERN),
    api_url: str = Query("http://127.0.0.1:8000/api/v1/integrations/burp/raw-pair", pattern=URL_PATTERN),
):
    """Generates a ready-to-load Burp Suite Jython extension that sends HTTP pairs directly to CTF Writeup Studio."""
    comp_val = f'"{competition_id}"' if competition_id else "None"
    chal_val = f'"{challenge_id}"' if challenge_id else "None"
    script = f'''# -*- coding: utf-8 -*-
# CTF Writeup Studio - Burp Suite Connector Extension (Jython)
# Load via: Burp Suite -> Extensions -> Installed -> Add -> Extension Type: Python

from burp import IBurpExtender, IContextMenuFactory
from javax.swing import JMenuItem
import json
import urllib2

STUDIO_ENDPOINT = "{api_url}"
COMPETITION_ID = {comp_val}
CHALLENGE_ID = {chal_val}


class BurpExtender(IBurpExtender, IContextMenuFactory):
    def registerExtenderCallbacks(self, callbacks):
        self._callbacks = callbacks
        self._helpers = callbacks.getHelpers()
        callbacks.setExtensionName("CTF Writeup Studio Connector")
        callbacks.registerContextMenuFactory(self)
        print("[+] CTF Writeup Studio Connector loaded -> " + STUDIO_ENDPOINT)

    def createMenuItems(self, invocation):
        self._invocation = invocation
        menu = []
        item = JMenuItem("Send to CTF Writeup Studio", actionPerformed=self._send_to_studio)
        menu.append(item)
        return menu

    def _send_to_studio(self, event):
        messages = self._invocation.getSelectedMessages()
        if not messages:
            return
        for msg in messages:
            req_bytes = msg.getRequest()
            resp_bytes = msg.getResponse()
            req_str = self._helpers.bytesToString(req_bytes) if req_bytes else ""
            resp_str = self._helpers.bytesToString(resp_bytes) if resp_bytes else ""
            svc = msg.getHttpService()
            url = "%s://%s:%d" % (svc.getProtocol(), svc.getHost(), svc.getPort())
            payload = {{
                "request": req_str,
                "response": resp_str,
                "url": url,
                "competition_id": COMPETITION_ID,
                "challenge_id": CHALLENGE_ID,
                "comment": "Captured directly from Burp Suite",
            }}
            try:
                req = urllib2.Request(
                    STUDIO_ENDPOINT,
                    data=json.dumps(payload),
                    headers={{"Content-Type": "application/json"}},
                )
                resp = urllib2.urlopen(req, timeout=5)
                print("[+] Sent HTTP pair to CTF Writeup Studio: " + resp.read())
            except Exception as e:
                print("[-] Failed sending to CTF Writeup Studio: " + str(e))
'''
    return PlainTextResponse(content=script, media_type="text/x-python")


@router.get("/connectors/wireshark-pipe")
def get_wireshark_pipe_script(
    competition_id: Optional[str] = Query(None, pattern=ID_PATTERN),
    challenge_id: Optional[str] = Query(None, pattern=ID_PATTERN),
    shell: str = Query("powershell"),
):
    """Generates a live TShark capture & auto-upload script for PowerShell or Bash."""
    extra_form = ""
    if shell == "bash":
        if competition_id:
            extra_form += f' -F "competition_id={competition_id}"'
        if challenge_id:
            extra_form += f' -F "challenge_id={challenge_id}"'
        script = f"""#!/usr/bin/env bash
# Capture 50 packets with TShark and upload directly to CTF Writeup Studio
OUT_PCAP="capture_$(date +%Y%m%d_%H%M%S).pcap"
tshark -c 50 -w "$OUT_PCAP"
curl -s -X POST "http://127.0.0.1:8000/api/v1/integrations/wireshark/import" \\
  -F "file=@$OUT_PCAP"{extra_form}
"""
    else:
        ps_fields = ""
        if competition_id:
            ps_fields += f' -F "competition_id={competition_id}"'
        if challenge_id:
            ps_fields += f' -F "challenge_id={challenge_id}"'
        script = f"""# PowerShell: Capture 50 packets with TShark and upload directly to CTF Writeup Studio
$outPcap = "capture_$(Get-Date -Format 'yyyyMMdd_HHmmss').pcap"
tshark -c 50 -w $outPcap
curl.exe -s -X POST "http://127.0.0.1:8000/api/v1/integrations/wireshark/import" -F "file=@$outPcap"{ps_fields}
"""
    return PlainTextResponse(content=script, media_type="text/plain")


class QuickRunToolRequest(BaseModel):
    tool_id: str
    args: List[str] = []
    competition_id: Optional[str] = None
    challenge_id: Optional[str] = None
    save_to_vault: bool = True


@router.post("/run-tool", dependencies=[Depends(require_token)])
def run_integrated_tool(payload: QuickRunToolRequest, db: Session = Depends(get_db)):
    """Runs nmap, curl or tshark with a short list of safe options and seals output in Evidence Vault."""
    if not settings.ENABLE_TOOL_RUNNER:
        raise HTTPException(status_code=403, detail="The tool runner is off. Set ENABLE_TOOL_RUNNER=true to use it.")
    try:
        args = check_args(payload.tool_id, payload.args)
    except ToolArgsError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    tools = {t["id"]: t for t in detect_installed_tools()}
    spec = tools.get(payload.tool_id)
    if not spec or not spec.get("installed") or not spec.get("path"):
        raise HTTPException(status_code=404, detail=f"Tool '{payload.tool_id}' is not installed on this host.")

    cmd = [spec["path"]] + args
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        stdout = proc.stdout or ""
        stderr = proc.stderr or ""
        combined = f"$ {' '.join(cmd)}\n\n{stdout}" + (f"\n[stderr]\n{stderr}" if stderr else "")
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=408, detail=f"Tool '{payload.tool_id}' timed out after 20s.")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    evidence_id = None
    sha256_hash = None
    if payload.save_to_vault:
        comp_id, chal_id = _resolve_comp_and_chal(db, payload.competition_id, payload.challenge_id)
        ev, _ = EvidenceVaultService.store_evidence_file(
            db=db,
            competition_id=comp_id,
            challenge_id=chal_id,
            original_filename=f"{payload.tool_id}_output.txt",
            file_bytes=combined.encode("utf-8"),
            category="network_scan" if payload.tool_id in ("nmap", "tshark") else "terminal_log",
            file_type="text/plain",
            source=payload.tool_id,
            solution_step="Reconnaissance",
            user_description=f"{payload.tool_id} execution (exit {proc.returncode})",
            raw_content=combined[:24000],
        )
        evidence_id = ev.id
        sha256_hash = ev.sha256_hash

    return {
        "tool": payload.tool_id,
        "exit_code": proc.returncode,
        "stdout": stdout[:12000],
        "stderr": stderr[:4000],
        "evidence_id": evidence_id,
        "sha256_hash": sha256_hash,
    }
