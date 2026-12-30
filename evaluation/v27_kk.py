"""Post-development KK ablation on the same installed R2 files as Joint."""
import sys
from pathlib import Path
from unittest.mock import patch

import v27_eval as ev


def run(runtime, folder):
    from v25 import panel
    model = ev.load(folder, "ends")
    original = ev.v26_files.code

    def propose(lines, arm, unused):
        for text, _ in lines:
            yield ev.predict(model, text)

    def code(arm):
        return dict(original(arm), ablation=ev.sha(Path(__file__).read_bytes()),
                    weights=ev.sha((folder/"ends.crf").read_bytes()))

    def kk(limit):
        return (item for item in panel(limit) if item[0]["language"] == "kk")

    with patch.object(ev.v26_files, "panel", kk), patch.object(ev.v26_files, "code", code), \
            patch.object(ev.v26, "propose", propose):
        ev.v26_files.run(runtime, folder, ["ends"])


if __name__ == "__main__":
    from confirmation import install
    runtime = Path(sys.argv[1])
    install(runtime)
    run(runtime, Path(sys.argv[2]))
