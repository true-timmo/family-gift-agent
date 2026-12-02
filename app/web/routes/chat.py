import json

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from ...container import Container
from ...domain.models import Actor
from ...agent.images import ChatImage, InvalidImage
from ...agent.speech import InvalidRecording, Recording, TranscriptionFailed
from ..dependencies import container, current_actor, require_json
from ..schemas import ChatIn, TranscribeIn

router = APIRouter(prefix="/api/chat")


@router.post("", dependencies=[Depends(require_json)])
async def chat(data: ChatIn, actor: Actor = Depends(current_actor), c: Container = Depends(container)):
    """Antwort als Server-Sent Events – Text erscheint schon, während das Modell noch schreibt."""
    try:
        image = ChatImage.from_data_url(data.image) if data.image else None
    except InvalidImage as e:
        raise HTTPException(400, str(e)) from None

    async def events():
        async for event in c.agent.reply(actor, data.message.strip(), image):
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/transcribe", dependencies=[Depends(require_json)])
async def transcribe(data: TranscribeIn, actor: Actor = Depends(current_actor), c: Container = Depends(container)):
    """Spracheingabe: Aufnahme → Text fürs Eingabefeld. Abgeschickt wird erst, wenn die Person es will."""
    try:
        text = await c.speech.transcribe(Recording.from_data_url(data.audio))
    except InvalidRecording as e:
        raise HTTPException(400, str(e)) from None
    except TranscriptionFailed as e:
        raise HTTPException(503, str(e)) from None
    if not text:
        raise HTTPException(422, "Ich habe leider nichts verstanden. Bitte nochmal etwas lauter sprechen.")
    return {"text": text}


@router.post("/clear")
async def clear(actor: Actor = Depends(current_actor), c: Container = Depends(container)):
    c.chat_history.clear(actor.id)
    return {"ok": True}
