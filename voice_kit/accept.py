import json
import sys
from pathlib import Path

from explainer.checks import accept


def main(pending_path, staged_dir, voice_dir, failed):
    accept(json.loads(Path(pending_path).read_text()), staged_dir, voice_dir, set(json.loads(failed)))


if __name__ == "__main__":
    main(*sys.argv[1:5])
