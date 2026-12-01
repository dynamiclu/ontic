"""语音输入 API：上传音频 → STT 转写 → 文本（再走同一 Agent loop）。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, HTTPException, UploadFile

from ontic import rate_limit, stt
from ontic.api.deps import CurrentAccount, DbConn, TenantId

router = APIRouter(prefix="/stt", tags=["stt"])


@router.post("/transcribe")
async def transcribe(
    conn: DbConn, tenant_id: TenantId, account: CurrentAccount,
    file: Annotated[UploadFile, File()],
):
    rate_limit.enforce(f"stt:{account.id}", limit=30, window_seconds=60, scope="语音识别")
    audio = await file.read()
    if not audio:
        raise HTTPException(status_code=400, detail="空音频")
    try:
        text = await stt.transcribe(conn, audio, file.filename or "audio.wav")
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"text": text}
