"""Immutable research storage. Fixtures contain no learning data."""

import json

import pytest

import research_store as rs
from privacyguard.storage import CloudStorage, StorageError, sha256_file


def test_registered_release_pins():
    assert rs.catalog()


@pytest.fixture
def release(tmp_path, monkeypatch):
    source = tmp_path / "model"
    source.mkdir()
    weight = source / "model.onnx"
    weight.write_bytes(b"fixture")
    digest = rs.pins({weight.name: sha256_file(weight)})
    (source / "provenance.json").write_text(json.dumps({
        "schema": rs.provenance.SCHEMA, "artifact": {"sha256": digest}
    }))
    monkeypatch.setattr(rs.provenance, "assess", lambda _: {"deployable": True})
    store = CloudStorage(tmp_path / "drive")
    store.initialize()
    return store, digest, rs.inspect_model(source), source


def test_idempotent_resume_and_recovery(release, tmp_path):
    store, digest, files, source = release
    rs.stage(*release)
    directory = store.root / rs.CATEGORY
    marker = directory / "releases" / f"{digest}.json"
    marker.unlink()
    destination = tmp_path / "recovered"
    with pytest.raises(OSError):
        rs.recover(store, digest, files, destination)
    rs.stage(*release)
    rs.stage(*release)
    assert len(list((directory / "objects").iterdir())) == len(files)
    rs.recover(store, digest, files, destination)
    assert rs.inspect_model(destination) == files == rs.inspect_model(source)
    with pytest.raises(StorageError):
        rs.recover(store, digest, files, destination)


@pytest.mark.parametrize("fault", ["extra", "provenance", "rights", "digest"])
def test_preflight_precedes_transfer(release, fault, monkeypatch):
    store, digest, files, source = release
    if fault == "extra":
        (source / "secret.key").touch()
    if fault == "provenance":
        with (source / "provenance.json").open("a") as handle:
            handle.write(" ")
    if fault == "rights":
        monkeypatch.setattr(rs.provenance, "assess", lambda _: {"deployable": False})
    if fault == "digest":
        digest = "0" * 64
    with pytest.raises(StorageError):
        rs.stage(store, digest, files, source)
    assert not list((store.root / rs.CATEGORY).iterdir())


@pytest.mark.parametrize("marker", [False, True])
def test_damage_never_overwrites_or_publishes(release, marker, tmp_path):
    store, digest, files, source = release
    rs.stage(*release)
    directory = store.root / rs.CATEGORY
    target = directory / ("releases/" + digest + ".json" if marker else "objects/" + files["model.onnx"])
    target.write_bytes(b"damaged")
    destination = tmp_path / "failed"
    with pytest.raises(StorageError):
        rs.recover(store, digest, files, destination)
    with pytest.raises(StorageError):
        rs.stage(*release)
    assert not destination.exists() and target.read_bytes() == b"damaged"
    assert rs.inspect_model(source) == files


def test_colab_resume_binds_first_attempt(tmp_path):
    import colab_run
    source = {"commit": "a"}
    command = ["python", "test.py"]
    assert colab_run.check_resume(tmp_path, source, command) is None
    (tmp_path / "partial").touch()
    assert colab_run.check_resume(tmp_path, source, command) is None
    for other, cmd in [({"commit": "b"}, command), (source, ["other"])]:
        with pytest.raises(SystemExit, match="new job"):
            colab_run.check_resume(tmp_path, other, cmd)
    (tmp_path / "plan.json").unlink()
    with pytest.raises(SystemExit, match="unbound"):
        colab_run.check_resume(tmp_path, source, command)


def test_kaggle_rejects_dirty_input_before_upload(tmp_path, monkeypatch):
    import kaggle_run
    monkeypatch.setattr(kaggle_run, "_user", lambda: "example")
    monkeypatch.setattr(kaggle_run, "_exists", lambda _: False)
    monkeypatch.setattr(kaggle_run, "build_archive", lambda **_: (b"", {"src_modified": True}))
    with pytest.raises(SystemExit, match="clean checkout"):
        kaggle_run.run("job", ["python"], gpu=False, sources=[], timeout=None, fetch="",
                       work_root=tmp_path, extra_pip=[])
