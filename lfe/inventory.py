"""Offline CycloneDX 1.6 inventory of build inputs. Nested distributions remain opaque."""
from pathlib import PurePosixPath
from urllib.parse import quote, unquote, urlsplit

from .bases import definitions
from .catalog import ARCH, code_files, encode, recipe, select, sha
from .layers import artifacts
from .release import release
from .supply import base_keys, inputs


def properties(**values):
    return [{"name": "mog:" + k, "value": str(v)} for k, v in sorted(values.items())]


def component(kind, name, ref, digest, **fields):
    return {"type": kind, "name": name, "bom-ref": ref, **fields,
            "hashes": [{"alg": "SHA-256", "content": digest}]}


def artifact(item):
    loc = urlsplit(item["url"])
    name = unquote(PurePosixPath(loc.path).name)
    ref = "input:" + item["sha256"]
    fields = dict(externalReferences=[{"type": "distribution", "url": item["url"]}],
                  properties=properties(bytes=item["size"], format=item.get("format", "wheel")))
    if loc.hostname == "files.pythonhosted.org" and name.endswith(".whl"):
        package, version, *_ = name.split("-")
        package = package.replace("_", "-").lower()
        return component("library", package, ref, item["sha256"], version=version,
                         purl=f"pkg:pypi/{quote(package)}@{quote(version)}", **fields)
    if loc.hostname == "repo.maven.apache.org" and name.endswith(".jar"):
        *org, package, version, _ = loc.path.split("/")[2:]
        group = ".".join(org)
        return component("library", package, ref, item["sha256"], group=group, version=version,
                         purl=f"pkg:maven/{quote(group)}/{quote(package)}@{quote(version)}", **fields)
    return component("file", name, ref, item["sha256"], **fields)


def inventory(names, arch=ARCH):
    """Inventory for just the chosen components. Do not infer an upstream dependency graph."""
    names = select(names, labs=True)
    objects = {}
    graph = {}
    for key, item in inputs(names, arch).items():
        objects["input:" + key] = artifact(item)
    bases = definitions(arch)
    for key in base_keys(names):
        base = bases[key]
        digest = base["manifest"]
        ref = "base:" + digest
        url = f"https://registry-1.docker.io/v2/{base['repository']}/manifests/{digest}"
        objects[ref] = component("container", base["repository"], ref, digest[7:], version=base["name"],
                                 externalReferences=[{"type": "distribution", "url": url}],
                                 properties=properties(platform="linux/" + arch))
    root = "mog:selection"
    graph[root] = []
    for name in names:
        row, lock = recipe(name, arch)
        pin = release(name, arch)
        ref = "worker:" + name
        graph[root].append(ref)
        source = "https://github.com/{}/tree/{}".format(row["repository"], row["revision"])
        objects[ref] = component(
            "container", "mog-lfe-" + name, ref, pin["manifest"][7:],
            version=pin["recipe_sha256"], description=row["operation"],
            externalReferences=[{"type": "vcs", "url": source}, {"type": "website", "url": row["url"]}],
            properties=properties(platform="linux/" + arch, oci_index=pin["index"], archive=pin["tar"]))
        deps = {"input:" + v["sha256"] for v in artifacts(lock, arch).values()}
        deps.update("base:" + bases[k]["manifest"] for k in base_keys([name]))
        for path, raw in code_files(name, lock):
            file_ref = "mog:file:" + path
            objects[file_ref] = component("file", path, file_ref, sha(raw))
            deps.add(file_ref)
        graph[ref] = sorted(deps)
    assembly = {"type": "application", "name": "MOG synthetic study", "bom-ref": root,
                "version": sha(encode([objects[r] for r in graph[root]])),
                "description": "Pinned build inputs only. Base OS packages and nested dependencies are incomplete."}
    return {"$schema": "http://cyclonedx.org/schema/bom-1.6.schema.json",
            "bomFormat": "CycloneDX", "specVersion": "1.6", "version": 1,
            "metadata": {"component": assembly},
            "components": [objects[k] for k in sorted(objects)],
            "dependencies": [{"ref": ref, "dependsOn": graph[ref]} for ref in sorted(graph)],
            "compositions": [{"aggregate": "incomplete", "assemblies": [root]}]}
