dev-up:
		docker compose -f infra/compose.yaml -f infra/compose.dev.yaml up -d --build

prod-up:
		docker compose -f infra/compose.yaml -f infra/compose.prod.yaml up -d --build

prod-pull:
		docker compose --env-file .deploy.env -f infra/compose.yaml -f infra/compose.prod.yaml pull frontend graphrag-api asr tts

prod-up-ghcr:
		docker compose --env-file .deploy.env -f infra/compose.yaml -f infra/compose.prod.yaml up -d --no-build

validate-compose:
		bash scripts/prepare_compose_env.sh
		IMAGE_REGISTRY=ghcr.io IMAGE_NAMESPACE=example/clinic-chatbot IMAGE_TAG=smoke docker compose -f infra/compose.yaml -f infra/compose.dev.yaml config -q
		IMAGE_REGISTRY=ghcr.io IMAGE_NAMESPACE=example/clinic-chatbot IMAGE_TAG=smoke docker compose -f infra/compose.yaml -f infra/compose.prod.yaml config -q

release-check-ci:
		RELEASE_CHECK_MODE=ci bash scripts/release_check.sh

down:
		docker compose -f infra/compose.yaml down

ps:
		docker compose -f infra/compose.yaml ps

logs-api:
		docker compose -f infra/compose.yaml logs -f graphrag-api

logs-vllm:
	docker compose -f infra/compose.yaml logs -f vllm

logs-db:
	docker compose -f infra/compose.yaml logs -f postgres

smoke:
	bash tests/smoke/smoke_test.sh
