# VTuber Medical Assistant

This project now has a root Docker Compose demo for an interactive VTuber clinic assistant.

## Components

- `apps/web`: React UI. It renders the chat panel, VTuber avatar panel, current text answer, audio playback, emergency banner, and clinic information panel.
- `services/api`: FastAPI. It owns the medical safety layer, chatbot orchestration, TTS orchestration, and avatar timeline generation.
- `services/tts`: OmniVoice Vietnamese TTS. It returns WAV audio from clinic answers.
- `docker-compose.yml`: root runnable stack with `clinic-*` containers.
- `infra/compose.yaml`: older full infrastructure remains available for GraphRAG-heavy workflows.

The default Live2D avatar is Tuzi Mian. Root Docker Compose mounts `LIVE2D_MODEL_HOST_PATH` from `/home/llm/AnhNT/tuzi_mian_extracted` into the web container at `/live2d/tuzi_mian`.

## Main Endpoint

`POST /vtuber/medical-assistant`

Request:

```json
{
  "question": "Tôi bị sốt nhẹ và đau họng, nên chuẩn bị gì trước khi đi khám?",
  "session_id": "session-123",
  "language": "vi",
  "tts_enabled": true,
  "tts_voice_instruct": "female, young adult, moderate pitch"
}
```

Response includes:

- `answer`: safe clinic answer with disclaimer.
- `safety`: red-flag and handoff metadata.
- `tts.audio_base64`: WAV audio when TTS succeeds.
- `avatar_timeline`: mouth-open frames generated from WAV RMS amplitude.
- `emergency_notice`: urgent-care text when red flags are detected.
- `clinic_info`: appointment and safety scope metadata for the UI.

## Safety Rules

The assistant must stay inside clinic support boundaries:

- It must not provide a definitive diagnosis.
- It must not prescribe medicine or give dosage instructions.
- It must recommend professional care for serious, worsening, unclear, or high-risk symptoms.
- It must advise urgent medical help immediately for emergency symptoms.
- Medical answers include a clear informational-use disclaimer.

The safety gate runs before retrieval or LLM calls, so emergency and high-risk requests do not depend on model behavior.

## Run

```bash
cd /home/llm/AnhNT/AnhNT/clinic-chatbot
cp .env.example .env
bash scripts/clinic-up.sh
```

Open `http://localhost:4173`.

Useful commands:

```bash
bash scripts/clinic-logs.sh api
bash scripts/clinic-logs.sh tts
bash scripts/clinic-down.sh
```

To include optional graph services:

```bash
USE_GRAPHRAG_PROXY=true bash scripts/clinic-up.sh graph
```

## Audio And Lip Sync

The frontend does not play a long lecture-style audio file. Each user question creates one response, one WAV file, and one `avatar_timeline`. During playback, the current audio time selects the nearest timeline frame and updates the avatar mouth opening. If the browser blocks autoplay, pressing play starts both speech and lip sync.
