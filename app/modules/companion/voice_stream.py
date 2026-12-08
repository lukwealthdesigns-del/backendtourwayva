"""
Voice-to-voice: the user's speech goes in, the Companion's spoken reply comes back as it is being written.

  audio -> speech-to-text (language detected) -> normal Companion turn (streaming text)
        -> each finished SENTENCE is sent to text-to-speech at once, in parallel -> audio chunks emitted in order.

So the first words are heard after about "transcription + first sentence + one short TTS call", not after the whole reply is written.
`SentenceChunker` is pure (stdlib only) and unit-tested; `stream_voice_turn` wires it to the providers and the Companion.
"""
from __future__ import annotations

import asyncio
import base64
import re
from typing import Any, AsyncIterator, Awaitable, Callable, Optional

_TERMINATORS = ".!?…\n"
_CJK_TERMINATORS = "。！？"
_SOFT = ",;:，；、 "


class SentenceChunker:
    """Turns streamed text into speakable chunks: whole sentences (never splitting "3.5" or "e.g. "), merged until they are long enough to
    be worth a synthesis call, and cut at a comma or space if a sentence runs very long."""

    def __init__(self, min_chars: int = 28, max_chars: int = 230) -> None:
        self.min_chars, self.max_chars = min_chars, max_chars
        self.buf = ""

    def reset(self) -> None:
        self.buf = ""

    def _cut_points(self) -> list[int]:
        pts = []
        b = self.buf
        for i, ch in enumerate(b):
            if ch in _CJK_TERMINATORS:
                pts.append(i + 1)
            elif ch in _TERMINATORS and i + 1 < len(b) and (b[i + 1].isspace() or ch == "\n"):
                if ch == "." and re.search(r"(?:\b[A-Za-z]|\be\.g|\bi\.e|\betc|\bMr|\bMrs|\bDr|\bSt|\bvs)$", b[:i + 0]):
                    continue                        # abbreviations are not sentence ends
                pts.append(i + 1)
        return pts

    def feed(self, text: str) -> list[str]:
        self.buf += text
        out: list[str] = []
        while True:
            pts = [p for p in self._cut_points() if p >= self.min_chars]
            if pts:
                cut = pts[0]
            elif len(self.buf) > self.max_chars:
                soft = max((self.buf.rfind(c, 0, self.max_chars) for c in _SOFT), default=-1)
                cut = soft + 1 if soft > self.min_chars else self.max_chars
            else:
                break
            piece, self.buf = self.buf[:cut].strip(), self.buf[cut:].lstrip()
            if piece:
                out.append(piece)
        return out

    def flush(self) -> list[str]:
        rest, self.buf = self.buf.strip(), ""
        return [rest] if rest else []


async def stream_voice_turn(
    *, transcribe: Callable[[], Awaitable[tuple[str, str]]], run_turn: Callable[[str, Optional[str], Callable[[dict], Awaitable[None]]], Awaitable[Any]],
    synthesize: Callable[[str], Awaitable[bytes]], to_speech_text: Callable[[str], str], content_type: str = "audio/mpeg",
    max_sentences: int = 14, keepalive_s: float = 15.0,
) -> AsyncIterator[dict]:
    """Yields event dicts: transcript, status, delta, reset, audio {index,mime,b64,text}, audio_error {index}, done, error.
    `run_turn(text, language, emit)` performs the Companion turn and returns the saved reply message (or anything with `.content`)."""
    queue: asyncio.Queue = asyncio.Queue()
    tasks: asyncio.Queue = asyncio.Queue()
    state = {"index": 0, "generation": 0}
    live: dict[asyncio.Task, int] = {}
    chunker = SentenceChunker()

    async def emit(event: dict) -> None:
        await queue.put(event)

    def schedule(sentence: str) -> None:
        if state["index"] >= max_sentences:
            return
        spoken = to_speech_text(sentence)
        if not spoken:
            return
        i, gen = state["index"], state["generation"]
        state["index"] += 1

        async def one() -> tuple[int, str, bytes]:
            return i, sentence, await synthesize(spoken)

        t = asyncio.create_task(one())
        live[t] = gen
        tasks.put_nowait((t, gen))

    async def forward(event: dict) -> None:
        kind = event.get("type")
        if kind == "delta":
            await emit(event)
            for s in chunker.feed(event.get("text", "")):
                schedule(s)
        elif kind == "reset":                                   # the text so far was only a preamble to a tool call: drop it AND its audio
            chunker.reset()
            state["generation"] += 1
            for t, gen in list(live.items()):
                if gen < state["generation"]:
                    t.cancel()
            await emit(event)
        else:
            await emit(event)

    async def pump() -> None:                                   # emits audio strictly in order, skipping cancelled or failed chunks
        while True:
            item = await tasks.get()
            if item is None:
                return
            t, gen = item
            try:
                i, sentence, audio = await t
                if gen == state["generation"]:
                    await emit({"type": "audio", "index": i, "mime": content_type, "b64": base64.b64encode(audio).decode(), "text": sentence})
            except asyncio.CancelledError:
                continue
            except Exception:  # noqa: BLE001 - one failed chunk must not end the turn; the client shows the text and may speak it locally
                await emit({"type": "audio_error", "index": -1})
            finally:
                live.pop(t, None)

    async def work() -> None:
        pump_task = None
        try:
            text, language = await transcribe()
            await emit({"type": "transcript", "text": text, "language": language})
            pump_task = asyncio.create_task(pump())
            reply = await run_turn(text, language, forward)
            for s in chunker.flush():
                schedule(s)
            tasks.put_nowait(None)
            await pump_task
            await emit({"type": "done", "message": reply})
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            await emit({"type": "error", "exc": exc})
        finally:
            for t in list(live):
                t.cancel()
            if pump_task and not pump_task.done():
                pump_task.cancel()
            await queue.put(None)

    runner = asyncio.create_task(work())
    try:
        while True:
            try:
                item = await asyncio.wait_for(queue.get(), timeout=keepalive_s)
            except asyncio.TimeoutError:
                yield {"type": "keepalive"}
                continue
            if item is None:
                break
            yield item
    finally:
        if not runner.done():
            runner.cancel()
