# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
import io
import runpy
import tarfile
from pathlib import Path

BUILD_SCRIPT = Path(__file__).resolve().parents[1] / "scripts/build_dist.py"


def test_distribution_reproducibility(tmp_path):
    normalize = runpy.run_path(str(BUILD_SCRIPT))["normalize_sdist"]
    files = {"sdk/client.py": b"client", "sdk/run.sh": b"script"}
    epoch = 1700000000
    outputs = []
    for index, names in enumerate((list(files), list(reversed(files)))):
        source = tmp_path / f"input-{index}.tar.gz"
        target = tmp_path / f"output-{index}.tar.gz"
        with tarfile.open(source, "w:gz") as archive:
            directory = tarfile.TarInfo("sdk")
            directory.type = tarfile.DIRTYPE
            archive.addfile(directory)
            for name in names:
                entry = tarfile.TarInfo(name)
                entry.mtime = epoch + index + 0.25
                entry.uid = entry.gid = 1000 + index
                entry.uname = entry.gname = f"builder-{index}"
                entry.mode = 0o755 if name.endswith(".sh") else 0o644
                entry.size = len(files[name])
                archive.addfile(entry, io.BytesIO(files[name]))
        normalize(source, target, epoch)
        outputs.append(target.read_bytes())
        with tarfile.open(target, "r:gz") as archive:
            assert archive.getnames() == ["sdk", *sorted(files)]
            assert archive.getmember("sdk/run.sh").mode == 0o755
            assert archive.getmember("sdk/client.py").mode == 0o644
            for name, expected in files.items():
                assert archive.getmember(name).mtime == epoch
                with archive.extractfile(name) as contents:
                    assert contents.read() == expected
    assert outputs[0] == outputs[1]
