import json
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.challenge import Challenge
from app.models.competition import Competition
from app.services.evidence_vault import EvidenceVaultService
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

    item = {
        "method": method,
        "url": payload.url if payload.url != "http://target.local/" else path,
        "host": payload.url,
        "host_ip": "N/A",
        "status": payload.status or "N/A",
        "mimetype": "http",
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
