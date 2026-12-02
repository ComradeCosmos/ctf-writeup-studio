from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse, HTMLResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.config import EXPORTS_DIR
from app.core.security import safe_path
from app.models.challenge import Challenge
from app.models.evidence import Evidence
from app.models.session import TerminalCommand
from app.models.writeup import WriteupDocument
from app.services.export_engine import ExportEngineService
from app.services.sigma_generator import generate_sigma_rule

router = APIRouter(prefix="/exports", tags=["Export Center"])

class ExportPackageRequest(BaseModel):
    challenge_id: str
    export_formats: Optional[List[str]] = ["md", "pdf", "docx", "html", "zip"]
    redact_flag: Optional[bool] = False

@router.post("/package")
def create_export_package(payload: ExportPackageRequest, db: Session = Depends(get_db)):
    """Generates complete multi-format documentation and forensics evidence ZIP bundle."""
    try:
        result = ExportEngineService.generate_full_export_package(
            db=db,
            challenge_id=payload.challenge_id,
            export_formats=payload.export_formats or ["md", "pdf", "docx", "html", "zip"],
            redact_flag=payload.redact_flag or False
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.get("/download/{filename}")
def download_export_file(filename: str):
    file_path = safe_path(EXPORTS_DIR, filename)
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Requested export file does not exist")
    return FileResponse(
        file_path,
        filename=filename,
        media_type="application/octet-stream"
    )

@router.get("/preview/html/{challenge_id}")
def preview_html_writeup(challenge_id: str, db: Session = Depends(get_db)):
    writeup = db.query(WriteupDocument).filter(WriteupDocument.challenge_id == challenge_id).first()
    challenge = db.query(Challenge).filter(Challenge.id == challenge_id).first()
    if not writeup or not challenge:
        raise HTTPException(status_code=404, detail="Writeup or challenge not found")
    html_content = ExportEngineService.export_html(writeup, challenge)
    return HTMLResponse(content=html_content)


@router.get("/sigma/{challenge_id}")
def export_sigma_for_challenge(challenge_id: str, db: Session = Depends(get_db)):
    """Generates and returns a Sigma YAML detection rule for a challenge."""
    challenge = db.query(Challenge).filter(Challenge.id == challenge_id).first()
    writeup = db.query(WriteupDocument).filter(WriteupDocument.challenge_id == challenge_id).first()
    if not challenge and not writeup:
        raise HTTPException(status_code=404, detail="Challenge or writeup not found")
    evidence_items = db.query(Evidence).filter(Evidence.challenge_id == challenge_id).all()
    commands = db.query(TerminalCommand).filter(TerminalCommand.challenge_id == challenge_id).all()
    result = generate_sigma_rule(
        challenge=challenge,
        writeup=writeup,
        evidence_items=evidence_items,
        commands=commands,
    )
    return PlainTextResponse(content=result["yaml"], media_type="text/yaml")


class SigmaGenerateRequest(BaseModel):
    title: str = "CTF Investigation"
    writeup_markdown: str = ""
    challenge_id: Optional[str] = None
    author: str = "CTF Writeup Studio"
    commands: Optional[List[str]] = None


@router.post("/sigma/generate")
def generate_sigma_from_payload(payload: SigmaGenerateRequest, db: Session = Depends(get_db)):
    """Generates a Sigma YAML detection rule directly from live writeup markdown and Evidence Vault."""
    challenge = db.query(Challenge).filter(Challenge.id == payload.challenge_id).first() if payload.challenge_id else None
    evidence_items = db.query(Evidence).filter(Evidence.challenge_id == payload.challenge_id).all() if payload.challenge_id else db.query(Evidence).all()
    db_commands = db.query(TerminalCommand).filter(TerminalCommand.challenge_id == payload.challenge_id).all() if payload.challenge_id else []

    class _CmdStub:
        def __init__(self, command: str):
            self.command = command

    combined_cmds = list(db_commands) + [_CmdStub(c) for c in (payload.commands or [])]
    return generate_sigma_rule(
        challenge=challenge,
        writeup_markdown=payload.writeup_markdown,
        evidence_items=evidence_items,
        commands=combined_cmds,
        title_override=payload.title,
        author_override=payload.author,
    )
