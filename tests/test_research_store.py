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


@pytest.mark.parametrize("fault", ["stale", "command", "partial", "quota", "success"])
def test_collection_requires_fresh_matching_attempt(tmp_path, monkeypatch, fault):
    import kaggle_run as kr

    work = tmp_path / "job"
    old = work / "output"
    old.mkdir(parents=True)
    plan = {"job": "job", "kernel": "privacyguard-job", "version": 1, "started": 0,
            "source_archive_sha256": "a" * 64, "command": ["python", "probe.py"]}
    (work / "pushed.json").write_text(json.dumps(plan))
    runtime = {"source_sha256": "a" * 64, "command": plan["command"], "exit_code": 0}
    stale = old / "environment.json"
    original = json.dumps(runtime)
    stale.write_text(original)

    def provider(*args, **kwargs):
        if args[1] == "status":
            return 'user/privacyguard-job/1 has status "KernelWorkerStatus.COMPLETE"'
        if args[1] == "output":
            if fault == "quota":
                raise SystemExit("quota")
            if fault == "command":
                runtime["command"] = ["other"]
            if fault != "stale":
                target = kr.Path(args[args.index("-p") + 1])
                (target / "environment.json").write_text("{" if fault == "partial" else json.dumps(runtime))
        return ""

    monkeypatch.setattr(kr, "_user", lambda: "user")
    monkeypatch.setattr(kr, "_kaggle", provider)
    if fault == "success":
        output = kr.collect("job", ".*", tmp_path)
        assert output != old and (output / "kaggle-receipt.json").is_file()
    else:
        with pytest.raises(SystemExit):
            kr.collect("job", ".*", tmp_path)
        assert not list(work.rglob("kaggle-receipt.json"))
    assert stale.read_text() == original


def test_terminal_status_requires_an_exact_provider_state():
    import kaggle_run as kr
    assert not kr.finished("incomplete")
    assert not kr.finished("job has status incomplete")
    assert kr.finished('job has status "kernelworkerstatus.cancelled"')


def test_colab_rejects_null_plan(tmp_path):
    import colab_run
    (tmp_path / "plan.json").write_text("null")
    with pytest.raises(SystemExit):
        colab_run.check_resume(tmp_path, {"commit": "a"}, ["python"])


def test_probe_rejects_local_computation(monkeypatch, tmp_path):
    import cloud_probe
    monkeypatch.delenv("COLAB_RELEASE_TAG", raising=False)
    monkeypatch.setattr(cloud_probe.sys, "argv", ["probe", str(tmp_path), "cpu"])
    with pytest.raises(SystemExit, match="integrity"):
        cloud_probe.main()
    assert not list(tmp_path.iterdir())


def test_probe_recovery_checks_partition_device_and_every_file(tmp_path):
    from cloud_probe import digest, verify, write
    item = {"sha256": "1" * 64, "parsed_samples": 10}
    source = {"commit": "a"}
    marker = tmp_path / "checkpoint.json"
    write(marker, {"source": source, "device": "cpu", "input": item["sha256"], "offset": 5, "subtotal": 20})
    write(tmp_path / "probe.json", {"checkpoint_sha256": digest(marker), "characters": 40,
                                    "samples": 10, "hardware": "cpu", "backend_version": "1"})
    write(tmp_path / "outputs.json", {f.name: digest(f) for f in tmp_path.iterdir()})
    assert verify(tmp_path, source, "cpu", item)["characters"] == 40
    for other, device, row in [({}, "cpu", item), (source, "gpu", item),
                               (source, "cpu", {**item, "sha256": "2" * 64})]:
        with pytest.raises(SystemExit):
            verify(tmp_path, other, device, row)
    marker.write_bytes(b"damaged")
    with pytest.raises(SystemExit):
        verify(tmp_path, source, "cpu", item)
