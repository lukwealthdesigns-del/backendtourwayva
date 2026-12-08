# Companion: what it knows, and voice to voice (Phase 4)

## What the Companion knows about a person
Every turn that needs personalization gets a short block (`profile_digest.py`, at most 1,800 characters) built from the person's own activity:
past trips and how they usually travel (length, party size, budget, favourite and repeat destinations, usual months), what they engage with on Moments
(topics and destinations, time-decayed), how many travellers they follow, and what they have saved. Patterns are stated as patterns, only from completed
trips, and user-written text is cleaned before it goes into the prompt. It is added to the existing context (profile, upcoming trips, memories, trip being
discussed), and the Companion has tools for the rest (`get_trip_history`, `get_my_profile`, saved places, ...). New tool `find_traveler_moments`
returns real public, safe Moments about a place for the Companion to quote as other travellers' experiences.
No claim is made that it knows "everything": it knows what the account contains.

## Voice to voice
`POST /companion/conversations/{id}/voice/stream` (multipart audio, Server-Sent Events back):
1. speech to text (Whisper) with the spoken language detected;
2. a normal Companion turn, told the user is speaking: short spoken sentences, replying in the language they spoke;
3. each finished sentence is turned into speech immediately, in parallel, and sent in order as base64 MP3 (`audio` events), so the first words are heard after
   transcription + the first sentence + one short synthesis call, not after the whole reply.
Events: `transcript`, `status`, `delta`, `reset` (drop text and audio so far), `audio`, `audio_error`, `done`, `error`. Raw audio is never stored. Limits: 25 MB
audio, 10 voice turns a minute, at most 14 spoken sentences per reply, features `COMPANION` and `VOICE`.
Language coverage is Whisper's (about 100 languages; no Igbo) and the voices of the text-to-speech provider.

## Honest limits
Speed depends on the models and network; this removes avoidable waiting but cannot promise "as fast as ChatGPT". Nothing here has been run against the real
speech and language services from this environment.
