"""Build a single-project, content-addressed OCI archive from local inputs."""
import io
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory

from batch import offline_image as base
from .bases import cached_base, database_base
from .catalog import ARCH, BASE, DATABASE, PYTHON, code_files, encode, identity, recipe, require, sha
from .layers import artifacts, file_hash, layer, unpacked_hash, verified


def descriptor(blobs, data, media):
    if isinstance(data, Path):
        digest, size = file_hash(data), data.stat().st_size
    else:
        digest, size = sha(data), len(data)
    blobs["blobs/sha256/" + digest] = data
    return dict(mediaType=media, digest="sha256:" + digest, size=size)


def write_layout(layout, output):
    with output.open("xb") as stream:
        with tarfile.open(fileobj=stream, mode="w|", format=tarfile.USTAR_FORMAT) as archive:
            for name, value in sorted(layout.items()):
                item = tarfile.TarInfo(name)
                item.mode = 0o444
                item.size = value.stat().st_size if isinstance(value, Path) else len(value)
                with value.open("rb") if isinstance(value, Path) else io.BytesIO(value) as src:
                    archive.addfile(item, src)


def config(project, database=False):
    env = ["PATH=/usr/local/bin:/usr/bin:/bin", "LANG=C.UTF-8", "TZ=UTC", "HOME=/tmp",
           "OPENBLAS_NUM_THREADS=1", "MKL_NUM_THREADS=1", "OMP_NUM_THREADS=1",
           "NUMBA_NUM_THREADS=1", "NUMBA_CACHE_DIR=/tmp/numba", "XDG_CACHE_HOME=/tmp/cache",
           "MPLCONFIGDIR=/tmp/mpl", "PYTHONNOUSERSITE=1"]
    if database:
        env[0] = "PATH=/usr/lib/postgresql/17/bin:/usr/local/bin:/usr/bin:/bin:/sbin:/usr/sbin"
        env.append("LD_LIBRARY_PATH=/usr/local/lib")
    script = "depot" if project == "data-services" else "worker"
    return dict(User="65532:65532", Env=env, WorkingDir="/opt/mog",
                Entrypoint=["/usr/local/bin/python3", "-I", "-B", "-S", f"/opt/mog/lfe/{script}.py"],
                Cmd=["check", project])


def assemble(project, platform, layers, ids, output, runtime, source=BASE):
    layout = {"oci-layout": encode({"imageLayoutVersion": "1.0.0"})}
    entries = [descriptor(layout, b, base.LAYER) for b in layers]
    cfg = dict(**platform, config=runtime, rootfs=dict(type="layers", diff_ids=ids))
    conf = descriptor(layout, encode(cfg), base.CONFIG)
    doc = dict(schemaVersion=2, mediaType=base.MANIFEST, config=conf, layers=entries,
               annotations={"org.opencontainers.image.base.digest": source})
    child = descriptor(layout, encode(doc), base.MANIFEST)
    child["platform"] = platform
    index = descriptor(layout, encode(dict(schemaVersion=2, mediaType=base.INDEX,
                                           manifests=[child])), base.INDEX)
    tag = "localhost/mog-lfe-" + project + ":lab-" + index["digest"][7:23]
    index["annotations"] = {key: tag for key in base.LABELS}
    layout["index.json"] = encode(dict(schemaVersion=2, mediaType=base.INDEX, manifests=[index]))
    write_layout(layout, output)
    return dict(tag=tag, platform=platform, index=index["digest"], manifest=child["digest"],
                config=conf["digest"], layers=[r["digest"] for r in entries],
                tar="sha256:" + file_hash(output), bytes=output.stat().st_size)


def build(project, base_path, cache, output, *, arch=ARCH):
    _, lock = recipe(project, arch)
    platform, layers, ids = (base.read_base(base_path, PYTHON[arch]) if base_path is not None
                             else cached_base(cache, "python", arch))
    source = lock.get("database", PYTHON[arch])
    require(source in {DATABASE[arch], PYTHON[arch]}, "unsupported-base")
    require(platform["architecture"] == arch, "unsupported-platform")
    component = identity(project, arch)
    with TemporaryDirectory(prefix="mog-build-", dir=output.parent) as tmp:
        if source == DATABASE[arch]:
            platform, layers, ids = database_base(cache, (platform, layers, ids),
                                                  Path(tmp) / "python.tar.gz")
        inputs = Path(tmp) / "upstream.tar.gz"
        with layer(inputs, arch) as staged:
            for key, item in sorted(artifacts(lock, arch).items()):
                staged.artifact(verified(cache, item), key, item)
        app = Path(tmp) / "application.tar.gz"
        with layer(app, arch) as code:
            for path, data in code_files(project, lock):
                code.put("opt/mog/" + path, data)
            code.put("opt/mog/component.json", encode(component))
        layers.extend([inputs, app])
        ids.extend([unpacked_hash(inputs), unpacked_hash(app)])
        image = assemble(project, platform, layers, ids, output, config(project, source == DATABASE[arch]), source)
    return dict(image, **component)
