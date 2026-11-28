SHELL := /bin/bash
TEX := PATH="/Library/TeX/texbin:$$PATH"
SCENE_FILE = videos/$(video)/$(video).py
SCENE_CLASS = $(shell sed -n 's/^class \([A-Za-z0-9_]*\)(NarratedScene).*/\1/p' $(SCENE_FILE) 2>/dev/null | head -1)

.PHONY: help setup new draft narrate render voiceover deploy-gpu voice-process lint format check

help:
	@echo "Setup"
	@echo "  make setup                         install dependencies, create config.env"
	@echo "  make deploy-gpu                    set up / update the GPU host"
	@echo "Videos (Manim style)"
	@echo "  make new name=<name>               scaffold videos/<name>/<name>.py"
	@echo "  make draft video=<name>            quick 480p preview"
	@echo "  make narrate video=<name>          generate + verify narration on the GPU host"
	@echo "  make render video=<name>           final 1080p render"
	@echo "Videos (voice-over only, any visual style)"
	@echo "  make new name=<name> style=voiceover"
	@echo "  make voiceover video=<name>        voiceover.wav + timeline.json + subtitles.srt"
	@echo "Voice model"
	@echo "  make voice-process                 recording sessions -> clips"
	@echo "Code"
	@echo "  make lint | make format | make check"

setup:
	uv sync
	@[ -f config.env ] || { cp config.example.env config.env; echo "created config.env: set GPU_HOST and GPU_DIR"; }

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
	scripts/narrate.sh $(SCENE_FILE) $(SCENE_CLASS)

render:
	@[ -n "$(video)" ] || { echo "usage: make render video=<name>"; exit 1; }
	cd videos/$(video) && $(TEX) uv run manim -r 1920,1080 --frame_rate 30 $(video).py $(SCENE_CLASS)

voiceover:
	@[ -n "$(video)" ] || { echo "usage: make voiceover video=<name> [publish=1]"; exit 1; }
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
