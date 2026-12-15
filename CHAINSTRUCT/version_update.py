import io
import json
import logging
import re
import shutil
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path


VERSION_PATTERN = re.compile(r"\d+\.\d+\.\d+")
MAX_DOWNLOAD_BYTES = 100 * 1024 * 1024
MAX_EXTRACTED_BYTES = 500 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 10000
REQUEST_TIMEOUT_SECONDS = 15


class VersionUpdateError(Exception):
    pass


def parse_version_metadata(source):
    metadata = {}
    for line in source.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        metadata[key.strip()] = value.strip()

    version = metadata.get("VER")
    if not version or not VERSION_PATTERN.fullmatch(version):
        raise VersionUpdateError("VERSION must contain a numeric VER in X.Y.Z format.")
    link = metadata.get("GIT_LINK")
    if not link:
        raise VersionUpdateError("VERSION is missing GIT_LINK.")
    outdated_value = metadata.get("VERSION_OUTDATED", "").lower()
    if outdated_value not in ("true", "false"):
        raise VersionUpdateError("VERSION_OUTDATED must be true or false.")
    metadata["VERSION_OUTDATED"] = outdated_value
    return metadata


def _read_url(url, accept="application/vnd.github+json", allow_not_found=False):
    request = urllib.request.Request(
        url,
        headers={
            "Accept": accept,
            "User-Agent": "CHAINSTRUCT-Version-Checker",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            payload = response.read(MAX_DOWNLOAD_BYTES + 1)
    except urllib.error.HTTPError as error:
        if allow_not_found and error.code == 404:
            return None
        raise VersionUpdateError("Could not fetch " + url + ": " + str(error)) from error
    except (urllib.error.URLError, OSError) as error:
        raise VersionUpdateError("Could not fetch " + url + ": " + str(error)) from error
    if len(payload) > MAX_DOWNLOAD_BYTES:
        raise VersionUpdateError("Download exceeded the 100 MiB safety limit.")
    return payload


def _github_repository(link):
    parsed = urllib.parse.urlparse(link)
    if parsed.scheme != "https" or parsed.netloc.lower() != "github.com":
        raise VersionUpdateError("GIT_LINK must be an HTTPS GitHub repository URL.")
    parts = [part for part in parsed.path.strip("/").split("/") if part]
    if len(parts) != 2:
        raise VersionUpdateError("GIT_LINK must point directly to a GitHub repository.")
    repository = parts[1][:-4] if parts[1].endswith(".git") else parts[1]
    return parts[0], repository


def _version_tuple(version):
    return tuple(int(part) for part in version.split("."))


def _stage_repository(archive_bytes, expected_version, destination):
    staging = destination / "download"
    staging.mkdir()
    try:
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_ARCHIVE_ENTRIES:
                raise VersionUpdateError("Update archive contains too many files.")
            if sum(entry.file_size for entry in entries) > MAX_EXTRACTED_BYTES:
                raise VersionUpdateError("Update archive expands beyond the 500 MiB safety limit.")
            for entry in entries:
                target = (staging / entry.filename).resolve()
                if target != staging and staging not in target.parents:
                    raise VersionUpdateError("Repository archive contains an unsafe path.")
                if entry.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as source, target.open("wb") as output:
                    shutil.copyfileobj(source, output)
    except zipfile.BadZipFile as error:
        raise VersionUpdateError("GitHub returned an invalid update archive.") from error

    roots = list(staging.iterdir())
    if len(roots) != 1 or not roots[0].is_dir():
        raise VersionUpdateError("Repository archive has an unexpected layout.")
    repository_root = roots[0]
    remote_version_file = repository_root / "VERSION"
    if not remote_version_file.is_file():
        raise VersionUpdateError("Repository archive does not contain VERSION.")
    try:
        remote_metadata = parse_version_metadata(
            remote_version_file.read_text(encoding="utf-8")
        )
    except UnicodeDecodeError as error:
        raise VersionUpdateError("Repository VERSION is not valid UTF-8.") from error
    if remote_metadata["VER"] != expected_version:
        raise VersionUpdateError("Repository VERSION changed during the update.")
    return repository_root


def _overlay_repository(source, destination):
    for item in source.iterdir():
        target = destination / item.name
        if item.is_dir():
            shutil.copytree(item, target, dirs_exist_ok=True)
        else:
            shutil.copy2(item, target)


def check_and_update(project_root, logger=None, confirm=None):
    project_root = Path(project_root).resolve()
    local_version_file = project_root / "VERSION"
    try:
        local_metadata = parse_version_metadata(
            local_version_file.read_text(encoding="utf-8")
        )
    except (OSError, UnicodeDecodeError) as error:
        raise VersionUpdateError("Could not read local VERSION: " + str(error)) from error

    owner, repository = _github_repository(local_metadata["GIT_LINK"])
    api_base = "https://api.github.com/repos/{}/{}".format(
        urllib.parse.quote(owner, safe=""),
        urllib.parse.quote(repository, safe=""),
    )
    try:
        release_payload = _read_url(
            api_base + "/releases/latest",
            allow_not_found=True,
        )
        if release_payload is None:
            if local_metadata["VERSION_OUTDATED"] == "true":
                print("ERROR, OUTDATED.", flush=True)
                raise VersionUpdateError(
                    "VERSION_OUTDATED is true, but GitHub has no published release to install."
                )
            if logger:
                logger.info("No published GitHub release is available.")
            return False
        release = json.loads(release_payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise VersionUpdateError("GitHub returned invalid release metadata.") from error

    tag = release.get("tag_name")
    if not isinstance(tag, str) or not tag:
        raise VersionUpdateError("GitHub's latest release has no tag name.")
    remote_version = tag[1:] if tag.lower().startswith("v") else tag
    if not VERSION_PATTERN.fullmatch(remote_version):
        raise VersionUpdateError("Latest release tag must use X.Y.Z or vX.Y.Z format.")
    outdated = (
        local_metadata["VERSION_OUTDATED"] == "true"
        or _version_tuple(remote_version) > _version_tuple(local_metadata["VER"])
    )
    if not outdated:
        if logger:
            logger.info("Version %s is up to date.", local_metadata["VER"])
        return False

    if confirm is not None and not confirm(
        "Install CHAINSTRUCT update " + remote_version + "?"
    ):
        if logger:
            logger.info("Update to %s was declined.", remote_version)
        return False

    print("ERROR, OUTDATED.", flush=True)
    print("UPDATING TO LATEST VERSION: " + remote_version, flush=True)
    if logger:
        logger.warning("Updating CHAINSTRUCT from %s to %s.", local_metadata["VER"], remote_version)

    archive_url = "{}/zipball/{}".format(
        api_base,
        urllib.parse.quote(tag, safe=""),
    )
    archive_bytes = _read_url(archive_url, "application/vnd.github+json")
    with tempfile.TemporaryDirectory(prefix="chainstruct-update-") as temporary:
        repository_root = _stage_repository(
            archive_bytes,
            remote_version,
            Path(temporary),
        )
        _overlay_repository(repository_root, project_root)

    if logger:
        logger.info("Updated CHAINSTRUCT to version %s.", remote_version)
    return True
