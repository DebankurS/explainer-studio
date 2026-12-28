SHELL := /bin/bash
ifeq ($(shell command -v uv),)
$(error uv is required: https://docs.astral.sh/uv/getting-started/installation/)
endif
TEX := PATH="/Library/TeX/texbin:$$PATH"
FINAL := EXPLAINER_FINAL_RENDER=1
WORK = .work/$(video)
SCENE_FILE = $(WORK)/$(video).py
SCENE_CLASS = $(shell sed -n 's/^class \([A-Za-z0-9_]*\)(NarratedScene).*/\1/p' $(SCENE_FILE) 2>/dev/null | head -1)
COMPUTE_SH = scripts/compute.sh
IS_REMOTION = $(wildcard $(WORK)/package.json)
MEDIA_DIR = --media_dir media
REMOTION_ENTRY = $(WORK)/src/index.ts
REMOTION_FLAGS = --config=$(WORK)/remotion.config.ts --public-dir=$(WORK)/public
NEED_WORK = @[ -d "$(WORK)" ] || { if [ -d videos/$(video) ]; then echo "videos/$(video) is in the old layout: run make migrate"; else echo "no such video: $(WORK)/ (a finished video keeps only its output; make it again, and render with keep=1 to keep the working files)"; fi; exit 1; }
CHECK_FORMAT = $(if $(fps),$(error fps=$(fps): every video is 30 fps; the choices are format=landscape|vertical and quality=1080|4k))
FORMAT_ARGS = $(CHECK_FORMAT)$(eval FORMAT_ARGS := $$(shell uv run explainer format-args "$(video)" --format "$(or $(format),landscape)" --quality "$(or $(quality),1080)"))$(or $(FORMAT_ARGS),$(error stopped before rendering))
format_arg = $(patsubst $(1)=%,%,$(filter $(1)=%,$(FORMAT_ARGS)))
RESULT = output/$(call format_arg,name).mp4
DRAFT_RANGE = $(eval DRAFT_RANGE := $$(shell uv run explainer draft-range $(video) --from "$(from)" --to "$(to)"))$(or $(DRAFT_RANGE),$(error stopped before drafting))
RANGED = $(strip $(from)$(to))
MANIM_SIZE = -r $(call format_arg,size) --frame_rate $(call format_arg,fps)
REMOTION_PROPS = --props='$(call format_arg,props)'
CLEANUP = $(if $(keep),@echo "kept $(WORK)/ (keep=1)",@scripts/cleanup.sh $(video) $(1))
export PYTHONDONTWRITEBYTECODE := 1
NEED_VERSION = @[ -n "$(version)" ] || { echo "usage: make $@ version=v2 ..."; exit 1; }

.PHONY: help setup models new draft narrate names render voiceover studio sheet redo finish migrate bump session record deploy-gpu voice-process train train-status train-eval lint format check review-evals

help:
	@echo "Setup"
	@echo "  make setup                         install dependencies, create config.env"
	@echo "  make models                        download Whisper + the Kokoro starter voice (add training=1 for voice-training tools)"
	@echo "  make deploy-gpu                    set up / update the compute backend (COMPUTE in config.env)"
	@echo "Videos (Manim style)"
	@echo "  make new name=<name> [style=manim]  scaffold .work/<name>/<name>.py (without style=, asks which style)"
	@echo "  make draft video=<name>            quick 480p preview (format=vertical: a vertical one)"
	@echo "  make draft video=<name> from=12 to=15   only those narration lines, counting from 1 (to= defaults to from=); works for both styles"
	@echo "  make narrate video=<name>          generate + verify narration with your configured voice"
	@echo "  make render video=<name> [format=vertical] [quality=4k] [where=remote] [keep=1]   final render to output/<name>.mp4, 1920x1080 at 30 fps,"
	@echo "                                     or to <name>.vertical.mp4, <name>.4k.mp4 or <name>.vertical.4k.mp4, here or on GPU_HOST (copied back),"
	@echo "                                     with its .chapters.txt, .transcript.txt and .srt next to it,"
	@echo "                                     then deletes the working files in .work/<name>/ (keep=1 keeps them)"
	@echo "  make narrate video=<name> fresh=1  regenerate every line"
	@echo "  make names video=<name>            list names with no pronunciation entry (any style; narrates nothing)"
	@echo "  make redo video=<name> match=\"<phrase>\"   new take of the lines containing <phrase> (works for both styles)"
	@echo "Videos (voice-over only, any visual style)"
	@echo "  make new name=<name> style=voiceover"
	@echo "  make voiceover video=<name> [keep=1]   output/<name>/: voiceover.wav + timeline.json (with word times) + subtitles.srt + captions.json"
	@echo "                                     + chapters.txt (from ## headings) + transcript.txt,"
	@echo "                                     then deletes the working files in .work/<name>/ (keep=1 keeps them)"
	@echo "Videos (Remotion style: React visuals timed to the voice-over)"
	@echo "  make new name=<name> style=remotion   Remotion project + script.md"
	@echo "  make voiceover video=<name>        narration and timeline, written to .work/<name>/public/"
	@echo "  make studio video=<name>           live preview (long-running)"
	@echo "  make draft video=<name> | make render video=<name>   with the same options as Manim"
	@echo "Batch"
	@echo "  make finish video=\"<name> <name>\" [format=vertical] [quality=4k] [where=remote] [fresh=1] [keep=1]   narrate, verify and render each, with progress and a log per video"
	@echo "Layout"
	@echo "  make migrate [video=<name>]        move videos from videos/ and build/ into .work/ and output/ (their narration is made again the next time you narrate)"
	@echo "Checking"
	@echo "  make sheet video=<name> [every=5] [file=<mp4>]   contact sheets of the newest render, plus duration and audio"
	@echo "Voice model (training runs on the compute backend)"
	@echo "  make session name=02_general [packs=\"core numbers\"] [talk=4]   new recording session (mostly free talk)"
	@echo "  make record session=02_general take=<id> [mic=change]   record one take with live meter + quality check (e.g. part1, freetalk_story)"
	@echo "  make record session=02_general take=<id> check=1        check an existing take (e.g. one recorded in another app)"
	@echo "  make voice-process [fresh=1]       recording sessions -> clips; unchanged sessions are skipped (fresh=1 rebuilds them all)"
	@echo "  make train version=v2 [epochs=300] sync clips + start fine-tuning in the background"
	@echo "  make train-status version=v2       GPU usage, latest update, saved checkpoints"
	@echo "  make train-eval version=v2 ckpts=\"1800 2400 3000\" [refs=02_s02+02_s05]   export + score; samples copied to voice_kit/generated/eval/"
	@echo "Code"
	@echo "  make lint | make format | make check"
	@echo "  make review-evals [set=\"tuning heldout security\"|all] [case=\"<id> <id>\"] [runs=1] [model=<id>] [check=<id>] [effort=<level>] [grades=<file>]"
	@echo "                                     test the pull request reviewer: prints an estimate, and calls Claude only with confirm=1"
	@echo "  make bump part=patch|minor|major   raise the plugin version everywhere and date the changelog (merging releases it)"

setup:
	uv sync
	@[ -f config.env ] || { cp config.example.env config.env; echo "created config.env (starter voice: Kokoro, runs locally)"; }
	@echo "next: make models"

models:
	scripts/get_models.sh $(if $(training),--voice-training,)

deploy-gpu:
	$(COMPUTE_SH) setup

new:
	@[ -n "$(name)" ] || { echo "usage: make new name=<name> [style=manim|remotion|voiceover]"; exit 1; }
	uv run explainer new "$(name)"$(if $(style), --style "$(style)")

draft:
	@[ -n "$(video)" ] || { echo "usage: make draft video=<name> [format=landscape|vertical] [from=<line>] [to=<line>]"; exit 1; }
	$(NEED_WORK)
	$(if $(RANGED),$(if $(DRAFT_RANGE),))
	$(if $(FORMAT_ARGS),$(if $(quality),@echo "note: quality=$(quality) only changes make render; drafts are always small",))
ifneq ($(IS_REMOTION),)
	npx remotion render $(REMOTION_ENTRY) Video $(WORK)/draft.mp4 $(REMOTION_FLAGS) $(REMOTION_PROPS) $(if $(RANGED),--frames=$(DRAFT_RANGE),) --scale=0.25 --jpeg-quality=60 --log=error
	@echo "draft: $(WORK)/draft.mp4"
else
	cd $(WORK) && $(if $(RANGED),EXPLAINER_DRAFT_LINES=$(DRAFT_RANGE),) $(TEX) uv run manim -ql $(if $(filter vertical,$(format)),-r $(call format_arg,draft_size),) --disable_caching $(MEDIA_DIR) $(video).py $(SCENE_CLASS)
	@echo "draft: $(WORK)/media/videos/$(video)/$(call format_arg,draft_media)/$(SCENE_CLASS).mp4"
endif

narrate:
	@[ -n "$(video)" ] || { echo "usage: make narrate video=<name>"; exit 1; }
	$(NEED_WORK)
	@[ -z "$(IS_REMOTION)$(wildcard $(WORK)/script.md)" ] || { echo "$(WORK) is narrated from script.md: use make voiceover video=$(video)"; exit 1; }
	$(if $(fresh),rm -f $(WORK)/voice/*.check.json $(WORK)/voice/*.wav,)
	scripts/narrate.sh $(SCENE_FILE) $(SCENE_CLASS)

names:
	@[ -n "$(video)" ] || { echo "usage: make names video=<name>"; exit 1; }
	$(NEED_WORK)
	NAMES_ONLY=1 scripts/narrate.sh $(if $(or $(IS_REMOTION),$(wildcard $(WORK)/script.md)),$(WORK)/script.md,$(SCENE_FILE) $(SCENE_CLASS))

render:
	@[ -n "$(video)" ] || { echo "usage: make render video=<name> [format=landscape|vertical] [quality=1080|4k] [where=local|remote] [keep=1]"; exit 1; }
	@case "$(or $(where),local)" in local|remote) ;; *) echo "where=$(where): expected local or remote"; exit 1;; esac
	$(NEED_WORK)
	@[ -n "$(IS_REMOTION)" ] || [ ! -f $(WORK)/script.md ] || { echo "$(WORK) is a voice-over: use make voiceover video=$(video)"; exit 1; }
	$(if $(FORMAT_ARGS),)
	$(if $(IS_REMOTION),@uv run python -m explainer.render_check $(WORK),)
ifeq ($(where),remote)
ifeq ($(IS_REMOTION),)
	cd $(WORK) && $(FINAL) $(TEX) uv run manim --dry_run --progress_bar none $(MANIM_SIZE) $(MEDIA_DIR) $(video).py $(SCENE_CLASS) > /dev/null
endif
	scripts/timed.sh $(video) render -- $(COMPUTE_SH) render $(video) "$(SCENE_CLASS)" $(or $(format),landscape) $(or $(quality),1080)
else ifneq ($(IS_REMOTION),)
	@mkdir -p output
	scripts/timed.sh $(video) render -- npx remotion render $(REMOTION_ENTRY) Video $(RESULT) $(REMOTION_FLAGS) $(REMOTION_PROPS) $(if $(filter-out 1,$(call format_arg,scale)),--scale=$(call format_arg,scale),) --log=error
	@echo "video: $(RESULT)"
else
	scripts/timed.sh $(video) render -- bash -c 'cd $(WORK) && $(FINAL) $(TEX) uv run manim $(MANIM_SIZE) $(MEDIA_DIR) $(video).py $(SCENE_CLASS)'
	@mkdir -p output && mv $(WORK)/media/videos/$(video)/$(call format_arg,media)/$(SCENE_CLASS).mp4 $(RESULT)
	@echo "video: $(RESULT)"
endif
	uv run explainer finalize $(video) $(RESULT) --format $(or $(format),landscape) --quality $(or $(quality),1080) $(if $(keep),--kept,)
	$(call CLEANUP,$(RESULT))

studio:
	@[ -n "$(video)" ] || { echo "usage: make studio video=<name>"; exit 1; }
	$(NEED_WORK)
	@[ -n "$(IS_REMOTION)" ] || { echo "usage: make studio video=<name> (Remotion-style videos only)"; exit 1; }
	npx remotion studio $(REMOTION_ENTRY) $(REMOTION_FLAGS)

sheet:
	@[ -n "$(video)" ] || { echo "usage: make sheet video=<name> [every=5] [file=<mp4>]"; exit 1; }
	uv run explainer sheet $(video) --every $(or $(every),5)$(if $(file), --file "$(file)")

voiceover:
	@[ -n "$(video)" ] || { echo "usage: make voiceover video=<name> [publish=1] [keep=1]"; exit 1; }
	$(NEED_WORK)
	$(if $(fresh),rm -f $(WORK)/voice/*.check.json $(WORK)/voice/*.wav,)
	scripts/narrate.sh $(WORK)/script.md $(if $(publish),--publish,)
ifeq ($(IS_REMOTION),)
	$(call CLEANUP)
endif

voice-process:
	uv run python voice_kit/process.py $(if $(fresh),--fresh,)

lint:
	uv run ruff check .

format:
	uv run ruff format .

check:
	uv run ruff check .
	uv run ruff format --check .
	uv run python -c "import explainer, explainer.app, explainer.cli, explainer.manim_style; print('imports ok')"
	bash -n scripts/*.sh voice_kit/*.sh
	uv run shellcheck -S warning scripts/*.sh voice_kit/*.sh
	uv run pytest -q tests
	uv run python scripts/check_manifests.py
	uv run python scripts/check_agent_docs.py
	@$(COMPUTE_SH) info
	@if grep -qi microsoft /proc/version 2>/dev/null; then \
		gpu=$$(PATH="$$PATH:/usr/lib/wsl/lib" nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader 2>/dev/null | head -1); \
		if [ -n "$$gpu" ]; then echo "wsl2: $$gpu"; else echo "wsl2: no GPU found via nvidia-smi (install the NVIDIA driver on Windows, not inside WSL)"; fi; \
		case "$(CURDIR)" in /mnt/*) echo "note: repo is under /mnt/; keep it in the WSL filesystem (~/...) for speed";; esac; \
	fi

review-evals:
	@uv run python scripts/review/evals/run.py $(foreach option,model check effort set case runs grades,$(if $($(option)),--$(option) "$($(option))",)) $(if $(filter command,$(origin confirm)),$(if $(filter 1,$(confirm)),--confirm,),)

train:
	$(NEED_VERSION)
	@[ ! -f voice_kit/clips/manifest.csv ] || uv run python voice_kit/take_check.py --check-manifest voice_kit/clips/manifest.csv
	$(COMPUTE_SH) setup
	$(COMPUTE_SH) train $(version) $(or $(epochs),300)

train-status:
	$(NEED_VERSION)
	@$(COMPUTE_SH) status $(version)

train-eval:
	$(NEED_VERSION)
	@[ -n "$(ckpts)" ] || { echo "usage: make train-eval version=$(version) ckpts=\"1800 2400 3000\""; exit 1; }
	$(if $(refs),VK_REFS=$(refs),) $(COMPUTE_SH) eval $(version) $(ckpts)
	$(COMPUTE_SH) fetch $(version)
	@echo "samples: voice_kit/generated/eval/mine_$(version)/ (listen, then set EXPLAINER_VOICE=mine:ft$(version)-<N>:$(or $(refs),s02+s05):tuned)"

finish:
	@[ -n "$(video)" ] || { echo "usage: make finish video=\"<name> <name> ...\" [format=landscape|vertical] [quality=1080|4k] [where=remote] [fresh=1] [keep=1]"; exit 1; }
	@$(CHECK_FORMAT)WHERE=$(where) FORMAT=$(format) QUALITY=$(quality) FRESH=$(fresh) KEEP=$(keep) scripts/finish.sh $(video)

migrate:
	scripts/migrate.sh $(video)

bump:
	@[ -n "$(part)$(version)" ] || { echo "usage: make bump part=patch|minor|major (or version=X.Y.Z)"; exit 1; }
	uv run python scripts/bump.py $(or $(version),$(part))

redo:
	@[ -n "$(video)" ] && [ -n "$(match)" ] || { echo "usage: make redo video=<name> match=\"<phrase>\" [publish=1]"; exit 1; }
	$(NEED_WORK)
	@if [ -f $(WORK)/script.md ]; then \
		uv run explainer redo $(WORK) "$(match)" $(if $(publish),--publish,) && \
		scripts/narrate.sh $(WORK)/script.md $(if $(publish),--publish,); \
	else \
		[ -f $(WORK)/voice/lines.json ] || (cd $(WORK) && $(TEX) uv run manim --dry_run --progress_bar none $(MEDIA_DIR) $(video).py $(SCENE_CLASS) > /dev/null); \
		uv run explainer redo $(WORK) "$(match)" && \
		scripts/narrate.sh $(SCENE_FILE) $(SCENE_CLASS) && \
		echo "re-render to hear it in the video: make render video=$(video)"; \
	fi

session:
	@[ -n "$(name)" ] || { echo "usage: make session name=02_general [packs=\"core conversational numbers\"] [talk=4] [prompts=\"story explain\"]"; exit 1; }
	uv run python voice_kit/new_session.py $(name) $(if $(packs),--packs "$(packs)",) $(if $(talk),--talk $(talk),) $(if $(prompts),--prompts "$(prompts)",)

record:
	@[ -n "$(session)" ] && [ -n "$(take)" ] || { echo "usage: make record session=<name> take=<id>   (ids are listed in the session's script.md)"; exit 1; }
	uv run python voice_kit/record.py $(session) $(take) $(if $(mic),--choose-mic,) $(if $(check),--check,)
