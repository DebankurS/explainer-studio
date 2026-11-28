SHELL := /bin/bash
-include config.env
GPU_DIR ?= voice_kit
TEX := PATH="/Library/TeX/texbin:$$PATH"
SCENE_FILE = videos/$(video)/$(video).py
SCENE_CLASS = $(shell sed -n 's/^class \([A-Za-z0-9_]*\)(NarratedScene).*/\1/p' $(SCENE_FILE) 2>/dev/null | head -1)
REMOTE = ssh $(GPU_HOST) 'export PATH=$$HOME/.local/bin:$$PATH; cd $(GPU_DIR) &&
NEED_GPU = @[ -n "$(GPU_HOST)" ] || { echo "set GPU_HOST in config.env (any SSH-reachable Linux machine with an NVIDIA GPU)"; exit 1; }
NEED_VERSION = @[ -n "$(version)" ] || { echo "usage: make $@ version=v2 ..."; exit 1; }

.PHONY: help setup models new draft narrate render voiceover redo session record deploy-gpu voice-process train train-status train-eval lint format check

help:
	@echo "Setup"
	@echo "  make setup                         install dependencies, create config.env"
	@echo "  make models                        download Whisper + the Kokoro starter voice (add training=1 for voice-training tools)"
	@echo "  make deploy-gpu                    set up / update the GPU host"
	@echo "Videos (Manim style)"
	@echo "  make new name=<name>               scaffold videos/<name>/<name>.py"
	@echo "  make draft video=<name>            quick 480p preview"
	@echo "  make narrate video=<name>          generate + verify narration with your configured voice"
	@echo "  make render video=<name>           final 1080p render"
	@echo "  make narrate video=<name> fresh=1  regenerate every line"
	@echo "  make redo video=<name> match=\"<phrase>\"   new take of the lines containing <phrase> (works for both styles)"
	@echo "Videos (voice-over only, any visual style)"
	@echo "  make new name=<name> style=voiceover"
	@echo "  make voiceover video=<name>        voiceover.wav + timeline.json + subtitles.srt"
	@echo "Voice model (training runs on the GPU host over SSH)"
	@echo "  make session name=02_general [packs=\"core numbers\"] [talk=4]   new recording session (mostly free talk)"
	@echo "  make record session=02_general take=<id> [mic=change]   record one take with level check (e.g. part1, freetalk_story)"
	@echo "  make voice-process                 recording sessions -> clips"
	@echo "  make train version=v2 [epochs=300] sync clips + start fine-tuning in the background"
	@echo "  make train-status version=v2       GPU usage, latest update, saved checkpoints"
	@echo "  make train-eval version=v2 ckpts=\"1800 2400 3000\"   export + score; samples copied to voice_kit/generated/eval/"
	@echo "Code"
	@echo "  make lint | make format | make check"

setup:
	uv sync
	@[ -f config.env ] || { cp config.example.env config.env; echo "created config.env (starter voice: Kokoro, runs locally)"; }
	@echo "next: make models"

models:
	scripts/get_models.sh $(if $(training),--voice-training,)

deploy-gpu:
	scripts/deploy_gpu.sh

new:
	@[ -n "$(name)" ] || { echo "usage: make new name=<name> [style=manim|voiceover]"; exit 1; }
	scripts/new_video.sh $(name) $(or $(style),manim)

draft:
	@[ -n "$(video)" ] || { echo "usage: make draft video=<name>"; exit 1; }
	cd videos/$(video) && $(TEX) uv run manim -ql --disable_caching $(video).py $(SCENE_CLASS)

narrate:
	@[ -n "$(video)" ] || { echo "usage: make narrate video=<name>"; exit 1; }
	$(if $(fresh),rm -f videos/$(video)/voice/*.wav,)
	scripts/narrate.sh $(SCENE_FILE) $(SCENE_CLASS)

render:
	@[ -n "$(video)" ] || { echo "usage: make render video=<name>"; exit 1; }
	cd videos/$(video) && $(TEX) uv run manim -r 1920,1080 --frame_rate 30 $(video).py $(SCENE_CLASS)

voiceover:
	@[ -n "$(video)" ] || { echo "usage: make voiceover video=<name> [publish=1]"; exit 1; }
	$(if $(fresh),rm -f videos/$(video)/voice/*.wav,)
	scripts/narrate.sh videos/$(video)/script.md $(if $(publish),--publish,)

voice-process:
	uv run python voice_kit/process.py

lint:
	uv run ruff check .

format:
	uv run ruff format .

check:
	uv run ruff check .
	uv run ruff format --check .
	uv run python -c "import explainer, explainer.cli, explainer.manim_style; print('imports ok')"
	bash -n scripts/*.sh voice_kit/*.sh

train:
	$(NEED_GPU)
	$(NEED_VERSION)
	scripts/deploy_gpu.sh
	$(REMOTE) ./train.sh $(version) $(or $(epochs),300)'

train-status:
	$(NEED_GPU)
	$(NEED_VERSION)
	@$(REMOTE) nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total --format=csv,noheader; \
		tail -c 3000 train_mine_$(version).log 2>/dev/null | tr "\r" "\n" | grep -a "update=" | tail -1; \
		ls ckpts/mine_$(version) 2>/dev/null || echo "no checkpoints yet"'

train-eval:
	$(NEED_GPU)
	$(NEED_VERSION)
	@[ -n "$(ckpts)" ] || { echo "usage: make train-eval version=$(version) ckpts=\"1800 2400 3000\""; exit 1; }
	$(REMOTE) VK_DATASET=mine_$(version) uv run python export_trained.py $(ckpts) && VK_DATASET=mine_$(version) uv run python eval_ckpts.py $(addprefix trained_,$(ckpts))'
	mkdir -p voice_kit/generated/eval/mine_$(version)
	rsync -a $(GPU_HOST):$(GPU_DIR)/generated/eval/mine_$(version)/ voice_kit/generated/eval/mine_$(version)/
	@echo "samples: voice_kit/generated/eval/mine_$(version)/ (listen, then set EXPLAINER_VOICE=mine:ft$(version)-<N>:s02+s05:tuned)"

redo:
	@[ -n "$(video)" ] && [ -n "$(match)" ] || { echo "usage: make redo video=<name> match=\"<phrase>\" [publish=1]"; exit 1; }
	@if [ -f videos/$(video)/script.md ]; then \
		uv run explainer redo videos/$(video) "$(match)" $(if $(publish),--publish,) && \
		scripts/narrate.sh videos/$(video)/script.md $(if $(publish),--publish,); \
	else \
		[ -f videos/$(video)/voice/lines.json ] || (cd videos/$(video) && $(TEX) uv run manim --dry_run --progress_bar none $(video).py $(SCENE_CLASS) > /dev/null); \
		uv run explainer redo videos/$(video) "$(match)" && \
		scripts/narrate.sh $(SCENE_FILE) $(SCENE_CLASS) && \
		echo "re-render to hear it in the video: make render video=$(video)"; \
	fi

session:
	@[ -n "$(name)" ] || { echo "usage: make session name=02_general [packs=\"core conversational numbers\"] [talk=4] [prompts=\"story explain\"]"; exit 1; }
	uv run python voice_kit/new_session.py $(name) $(if $(packs),--packs "$(packs)",) $(if $(talk),--talk $(talk),) $(if $(prompts),--prompts "$(prompts)",)

record:
	@[ -n "$(session)" ] && [ -n "$(take)" ] || { echo "usage: make record session=<name> take=<id>   (ids are listed in the session's script.md)"; exit 1; }
	$(if $(mic),REC_CHOOSE=1,) scripts/record.sh $(session) $(take)
