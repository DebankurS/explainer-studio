SHELL := /bin/bash
ifeq ($(shell command -v uv),)
$(error uv is required: https://docs.astral.sh/uv/getting-started/installation/)
endif
EXPLAINER := $(if $(shell command -v explainer),explainer,uv run explainer)
ifeq ($(where),local)
export EXPLAINER_REMOTE := no
EXPLAINER := EXPLAINER_REMOTE=no $(EXPLAINER)
endif
DEV = uv run python scripts/dev.py
NOTICE = @printf '%s\n' '$(subst ','\'',make $@ is going away. Use: $(USE))' >&2
NEED = @[ -n "$($(1))" ] || { echo "$(1)= is missing" >&2; exit 1; }
VIDEO = $(or $(video),<name>)
WORK = .work/$(video)
IS_REMOTION = $(wildcard $(WORK)/package.json)
IS_VOICEOVER = $(if $(IS_REMOTION),,$(wildcard $(WORK)/script.md))
FINISHING = $(if $(IS_VOICEOVER), --finishing)
PUBLISH = $(if $(publish), --publish)
FRESH = $(if $(fresh), --fresh)
KEEP = $(if $(keep), --keep)
LINES = $(from)$(if $(to),-$(to))
CHECK_FORMAT = $(if $(fps),$(error fps=$(fps): every video is 30 fps; the choices are format=landscape|vertical and quality=1080|4k))$(if $(filter-out landscape vertical,$(format)),$(error format=$(format): expected landscape or vertical))$(if $(filter-out 1080 4k,$(quality)),$(error quality=$(quality): expected 1080 or 4k))$(if $(filter-out local remote,$(where)),$(error where=$(where): expected local or remote))
SHAPE = $(if $(format), --$(format))
PICTURE_OPTIONS = $(CHECK_FORMAT)$(SHAPE)$(if $(filter 4k,$(quality)), --4k)
PLACE = $(if $(filter remote,$(where)), --remote)
RESULT_OPTIONS = $(PICTURE_OPTIONS)$(PLACE)$(KEEP)
EVALS = $(foreach option,model check effort set case runs grades,$(if $($(option)), --$(option) "$($(option))"))$(if $(filter command,$(origin confirm)),$(if $(filter 1,$(confirm)), --confirm))
export PYTHONDONTWRITEBYTECODE := 1

.PHONY: help setup models new draft narrate names render voiceover studio sheet redo finish migrate session record deploy-gpu voice-process train train-status train-eval lint format check review-evals

help: USE = $(EXPLAINER) --help
help:
	$(NOTICE)
	@uv run explainer --help

setup: USE = uv run explainer setup
setup:
	$(NOTICE)
	uv sync
	@[ -f config.env ] || { cp config.example.env config.env; echo "created config.env (starter voice: Kokoro, runs locally)"; }
	@echo "next: uv run explainer setup"

models: USE = uv run explainer setup
models:
	$(NOTICE)
	uv run explainer setup --models-only$(if $(training), --training)

deploy-gpu: USE = $(EXPLAINER) setup --gpu
deploy-gpu:
	$(NOTICE)
	uv run explainer setup --gpu

new: USE = $(EXPLAINER) new $(or $(name),<name>)$(if $(style), --style $(style))
new:
	$(NOTICE)
	$(call NEED,name)
	uv run explainer new "$(name)"$(if $(style), --style "$(style)")

draft: USE = $(EXPLAINER) draft $(VIDEO)$(if $(from), --lines $(LINES))$(SHAPE)
draft:
	$(NOTICE)
	$(call NEED,video)
	$(if $(to),$(if $(from),,$(error to= needs from=: from=<line> drafts one line, from=<line> to=<line> a range)))
	$(CHECK_FORMAT)$(if $(quality),@echo "note: quality=$(quality) only changes the final render; drafts are always small",)
	uv run explainer draft $(video) $(if $(from),--lines="$(LINES)",)$(SHAPE)

narrate: USE = $(EXPLAINER) narrate $(VIDEO)$(PUBLISH)$(FRESH)
narrate:
	$(NOTICE)
	$(call NEED,video)
	uv run explainer narrate $(video)$(PUBLISH)$(FRESH)

names: USE = $(EXPLAINER) narrate $(VIDEO) --names-only
names:
	$(NOTICE)
	$(call NEED,video)
	uv run explainer narrate $(video) --names-only

render: USE = $(EXPLAINER) render $(VIDEO)$(RESULT_OPTIONS)
render:
	$(NOTICE)
	$(call NEED,video)
	uv run explainer render $(video)$(RESULT_OPTIONS)

studio: USE = $(EXPLAINER) draft $(VIDEO) --live
studio:
	$(NOTICE)
	$(call NEED,video)
	uv run explainer draft $(video) --live

sheet: USE = $(EXPLAINER) sheet $(VIDEO)
sheet:
	$(NOTICE)
	$(call NEED,video)
	uv run explainer sheet $(video) --every $(or $(every),5)$(if $(file), --file "$(file)")

NARRATE_AND_RENDER = $(EXPLAINER) narrate $(video)$(PUBLISH) --fresh, then $(EXPLAINER) render $(video)$(KEEP)
FINISH_VOICEOVER = $(if $(fresh),$(NARRATE_AND_RENDER),$(EXPLAINER) finish $(video)$(PUBLISH)$(KEEP))
voiceover: USE = $(if $(IS_VOICEOVER),$(FINISH_VOICEOVER),$(EXPLAINER) narrate $(VIDEO)$(PUBLISH)$(FRESH))
voiceover:
	$(NOTICE)
	$(call NEED,video)
	@[ ! -d "$(WORK)" ] || [ -f $(WORK)/script.md ] || { echo "$(WORK) has no script.md: use $(EXPLAINER) narrate $(video)" >&2; exit 1; }
	uv run explainer narrate $(video)$(PUBLISH)$(FRESH)$(FINISHING)
	$(if $(IS_VOICEOVER),$(if $(keep),uv run explainer render $(video) --keep,@if [ -f $(WORK)/voice/delivery.json ]; then uv run explainer render $(video) --keep && echo "kept $(WORK)/, because some lines may not sound right; when you are happy with them, run $(EXPLAINER) render $(video) to finish and delete it"; else uv run explainer render $(video); fi))

NARRATE_EACH = $(foreach one,$(video),$(EXPLAINER) narrate $(one)$(PUBLISH) --fresh$(PLACE),) then
THEN := , then
VOICEOVERS = $(strip $(foreach one,$(video),$(if $(wildcard .work/$(one)/package.json),,$(if $(wildcard .work/$(one)/script.md),$(one)))))
WITH_PICTURES = $(filter-out $(VOICEOVERS),$(video))
FINISH_PUBLISH = $(if $(fresh),,$(PUBLISH))
FINISH_ALL = $(EXPLAINER) finish $(VIDEO)$(FINISH_PUBLISH)$(RESULT_OPTIONS)
FINISH_PICTURES = $(if $(WITH_PICTURES),$(EXPLAINER) finish $(WITH_PICTURES)$(FINISH_PUBLISH)$(RESULT_OPTIONS)$(THEN) )
FINISH_APART = $(FINISH_PICTURES)$(EXPLAINER) finish $(VOICEOVERS)$(FINISH_PUBLISH)$(PLACE)$(KEEP)
finish: USE = $(if $(fresh),$(NARRATE_EACH) )$(if $(and $(strip $(PICTURE_OPTIONS)),$(VOICEOVERS)),$(FINISH_APART),$(FINISH_ALL))
finish:
	$(NOTICE)
	$(call NEED,video)
	uv run explainer finish $(video)$(RESULT_OPTIONS)$(PUBLISH)$(FRESH) --mixed

SAVE_VOICE = $(EXPLAINER) narrate $(VIDEO) --publish, then
redo: USE = $(if $(publish),$(SAVE_VOICE) )$(EXPLAINER) redo $(VIDEO) "$(or $(match),<phrase>)"$(if $(IS_VOICEOVER),$(THEN_RENDER))
redo: THEN_RENDER = , then $(EXPLAINER) render $(video) --keep
redo:
	$(NOTICE)
	$(call NEED,video)
	$(call NEED,match)
	uv run explainer redo $(video) "$(match)"$(PUBLISH)$(FINISHING)
	$(if $(IS_VOICEOVER),uv run explainer render $(video) --keep)

session: USE = $(EXPLAINER) voice new $(or $(name),<name>)$(if $(packs), --packs $(packs))$(if $(talk), --talk $(talk))$(if $(prompts), --prompts $(prompts))
session:
	$(NOTICE)
	$(call NEED,name)
	uv run explainer voice new "$(name)"$(if $(packs), --packs "$(packs)")$(if $(talk), --talk $(talk))$(if $(prompts), --prompts "$(prompts)")

record: USE = $(EXPLAINER) voice record $(or $(session),<session>) $(or $(take),<take>)$(if $(mic), --choose-mic)$(if $(check), --check)
record:
	$(NOTICE)
	$(call NEED,session)
	$(call NEED,take)
	uv run explainer voice record "$(session)" "$(take)"$(if $(mic), --choose-mic)$(if $(check), --check)

voice-process: USE = $(EXPLAINER) voice process$(FRESH)
voice-process:
	$(NOTICE)
	uv run explainer voice process$(FRESH)

train: USE = $(EXPLAINER) voice train $(or $(version),<version>)$(if $(epochs), --epochs $(epochs))
train:
	$(NOTICE)
	$(call NEED,version)
	uv run explainer voice train "$(version)"$(if $(epochs), --epochs "$(epochs)")

train-status: USE = $(EXPLAINER) voice status $(or $(version),<version>)
train-status:
	$(NOTICE)
	$(call NEED,version)
	@uv run explainer voice status "$(version)"

train-eval: USE = $(EXPLAINER) voice eval $(or $(version),<version>)$(if $(ckpts), --checkpoints $(ckpts))$(if $(refs), --refs $(refs))
train-eval:
	$(NOTICE)
	$(call NEED,version)
	$(call NEED,ckpts)
	uv run explainer voice eval "$(version)" --checkpoints $(ckpts)$(if $(refs), --refs "$(refs)")

migrate:
	@echo "make migrate is going away without a replacement. It is only for videos made with version 0.7 or older." >&2
	scripts/migrate.sh $(video)

lint: USE = $(DEV) check
lint:
	$(NOTICE)
	uv run ruff check .

format: USE = $(DEV) format
format:
	$(NOTICE)
	uv run python -S -P scripts/dev.py format

check: USE = $(DEV) check
check:
	$(NOTICE)
	uv run python -S -P scripts/dev.py check

review-evals: USE = $(strip $(DEV) review-evals$(EVALS))
review-evals:
	$(NOTICE)
	@uv run python -S -P scripts/dev.py review-evals$(EVALS)
