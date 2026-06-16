# Clinic Chatbot

Clinic Chatbot là hệ thống trợ lý phòng khám gồm frontend AStarCare, GraphRAG API, Neo4j, UMLS, vLLM và tùy chọn ASR/TTS. 

## Interactive VTuber Medical Assistant

Repo root hiện có stack demo mới để chạy lại các container `clinic-*` và biến chatbot thành trợ lý y tế VTuber:

- `clinic-web`: React/Vite UI mới với khung chat, avatar VTuber, audio playback, cảnh báo cấp cứu và thông tin đặt lịch.
- `clinic-api`: FastAPI backend xử lý chat, policy an toàn, TTS orchestration và endpoint `/vtuber/medical-assistant`.
- `clinic-tts`: OmniVoice Vietnamese TTS, mặc định dùng checkpoint HuggingFace `splendor1811/omnivoice-vietnamese`.
- `clinic-vllm-dpo`: OpenAI-compatible local vLLM cho phản hồi chatbot và chuẩn hóa TTS.
- `clinic-postgres`, `clinic-redis`, `clinic-adminer`: database/cache/admin tooling.
- `clinic-neo4j`, `clinic-graphrag-api`: optional GraphRAG profile nếu muốn bật lại graph pipeline.

Avatar mặc định là Tuzi Mian, được mount từ `LIVE2D_MODEL_HOST_PATH` mặc định `/home/llm/AnhNT/tuzi_mian_extracted` vào web container tại `/live2d/tuzi_mian`.

Tính năng hiện tại:

- Chat y tế an toàn với cảnh báo cấp cứu, không chẩn đoán và không kê đơn.
- VTuber Live2D Tuzi Mian với khung hình cố định, zoom tập trung mặt/thân trên và lip sync theo audio.
- TTS tiếng Việt qua OmniVoice, có chuẩn hóa câu trả lời để đọc mượt hơn các triệu chứng, viết tắt và số.
- Chế độ test Text-to-Speech riêng: nhập câu bất kỳ, chọn speaker preset, dùng seed cố định để giọng không đổi giữa các lần sinh.
- Mic/ASR trong UI để gửi câu hỏi bằng giọng nói khi service ASR được bật.
- Giao diện responsive, chat có scrollbar riêng và tự cuộn tới tin nhắn mới nhất.

Chạy demo VTuber từ root repo:

```bash
cd clinic-chatbot
cp .env.example .env
# chỉnh model/GPU/port trong .env nếu cần; không commit file .env thật
bash scripts/clinic-up.sh
```

Mở `http://localhost:4173`. API chạy ở `http://localhost:8080`, Adminer ở `http://localhost:8081`.

Nếu muốn bật Neo4j/GraphRAG:

```bash
USE_GRAPHRAG_PROXY=true bash scripts/clinic-up.sh graph
```

File nặng và bí mật phải để local: `.env`, token GitHub/API key, `data/`, `kg.csv`, `outputs/`, checkpoint/model weights và thư mục Live2D gốc. Repo chỉ lưu code, Docker setup, template `.env.example`, runtime Live2D core nhỏ cần cho browser và tài liệu setup.

Pipeline mới:

1. Web gửi câu hỏi tới `POST /api/vtuber/medical-assistant`.
2. Backend chạy red-flag/high-risk policy trước khi gọi retrieval hoặc LLM.
3. Câu trả lời luôn được thêm disclaimer: trợ lý chỉ hỗ trợ thông tin, không thay thế bác sĩ, không chẩn đoán, không kê đơn.
4. Nếu TTS bật, API tổng hợp WAV bằng OmniVoice và sinh `avatar_timeline` từ biên độ audio.
5. Frontend phát đúng audio của câu trả lời hiện tại và dùng timeline đó để điều khiển miệng avatar.

Với triệu chứng cấp cứu, trợ lý yêu cầu người dùng gọi cấp cứu hoặc đến cơ sở y tế gần nhất ngay lập tức. Đây là hệ thống hỗ trợ phòng khám, không phải bác sĩ.

## Yêu Cầu

- Docker + Docker Compose.
- NVIDIA driver và NVIDIA Container Toolkit nếu chạy vLLM/TTS bằng GPU.
- Model local ở `/home/llm/models`, tối thiểu có `Qwen3.5-9B-AWQ`.
- Nếu sync graph y sinh: cần `kg.csv` ở root repo và UMLS đã giải nén trong `data/umls/`.

## Chuẩn Bị Env

Repo dùng file thật trong `infra/env/*.env` và template trong `infra/env/*.env.example`. Nếu cần tạo lại env từ template:

```bash
cp infra/env/db.env.example infra/env/db.env
cp infra/env/app.env.example infra/env/app.env
cp infra/env/graphrag.env.example infra/env/graphrag.env
cp infra/env/llm.env.example infra/env/llm.env
cp infra/env/tts.env.example infra/env/tts.env
cp infra/env/asr.env.example infra/env/asr.env
cp infra/env/umls.env.example infra/env/umls.env
```

Tạo `.env` root nếu chưa có:

```bash
cat > .env <<'EOF'
VLLM_MAX_MODEL_LEN=16384
VLLM_GPU_MEMORY_UTILIZATION=0.60
VLLM_MAX_NUM_SEQS=4
TTS_DEVICE_ID=0
RAGANYTHING_DEVICE_ID=0
EOF
```

Điền `GEMINI_API_KEY` trong `infra/env/app.env` nếu cần ingest hoặc distill bằng Gemini.

## Chạy Docker Compose

```bash
cd clinic-chatbot
docker compose -f infra/compose.yaml -f infra/compose.dev.yaml up -d --build
docker compose -f infra/compose.yaml ps
curl http://localhost:8090/health
```

Frontend chạy ở `http://localhost:4173`, GraphRAG API ở `http://localhost:8090`, vLLM ở `http://localhost:8000`.

Nếu cần TTS:

```bash
docker compose -f infra/compose.yaml -f infra/compose.dev.yaml --profile tts up -d --build
```

## Sync Graph

```bash
docker compose --profile jobs -f infra/compose.yaml run --rm -e GRAPHRAG_SYNC_WIPE=true graphrag-sync
docker compose --profile jobs -f infra/compose.yaml run --rm graphrag-umls-sync
```

## Ingest KB

Đưa tài liệu đã duyệt vào `data/kb/clean/`, kèm metadata hợp lệ nếu cần.

```bash
docker compose --profile jobs -f infra/compose.yaml run --rm ingest
bash scripts/review_queue.sh
```

## RAG-Anything

```bash
docker compose --profile jobs -f infra/compose.yaml -f infra/compose.dev.yaml build raganything-parser
bash scripts/run_raganything_parse.sh
```

Kết quả parse nằm trong `data/reports/raganything` và không nên push lên GitHub.

## Đánh Giá

```bash
python3 tests/evals/run_retrieval_eval.py
python3 tests/evals/run_chat_eval.py
python3 tests/evals/run_graph_eval.py
```

Policy red flag cho phản hồi cấp cứu nằm ở `docs/red-flag-policy.md`.

Kiểm tra release nhanh:

```bash
bash scripts/release_check.sh
```

## K3s Tùy Chọn

```bash
bash infra/k8s/scripts/preflight.sh
bash infra/k8s/scripts/build-import-images.sh
bash infra/k8s/scripts/create-secrets.sh
kubectl apply -k infra/k8s/base
```

Nếu dùng GPU dedicated:

```bash
bash infra/k8s/scripts/install-nvidia-device-plugin.sh
kubectl apply -k infra/k8s/overlays/gpu-accelerated
```
