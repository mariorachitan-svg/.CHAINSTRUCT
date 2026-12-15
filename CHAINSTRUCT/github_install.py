import io
import json
import shutil
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from chainstruct import ChainStructError


MAX_DOWNLOAD_BYTES = 100 * 1024 * 1024
MAX_EXTRACTED_BYTES = 500 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 10000
REQUEST_TIMEOUT_SECONDS = 15


class GitHubInstallError(ChainStructError):
    pass


def _repository_parts(link):
    parsed = urllib.parse.urlparse(str(link))
    if parsed.scheme != "https" or parsed.netloc.lower() != "github.com":
        raise GitHubInstallError("IFGIT needs an HTTPS link to github.com.")
    parts = [part for part in parsed.path.strip("/").split("/") if part]
    if len(parts) != 2:
        raise GitHubInstallError("IFGIT link must point directly to a GitHub repository.")
    repository = parts[1][:-4] if parts[1].endswith(".git") else parts[1]
    if repository in ("", ".", ".."):
        raise GitHubInstallError("Invalid GitHub repository name.")
    return parts[0], repository


def _download(url, accept):
    request = urllib.request.Request(
        url,
        headers={
            "Accept": accept,
            "User-Agent": "CHAINSTRUCT-GitHub-Installer",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            data = response.read(MAX_DOWNLOAD_BYTES + 1)
    except (urllib.error.URLError, OSError) as error:
        raise GitHubInstallError("Could not download " + url + ": " + str(error)) from error
    if len(data) > MAX_DOWNLOAD_BYTES:
        raise GitHubInstallError("GitHub download exceeds the 100 MiB limit.")
    return data


def _extract_repository(archive_data, staging):
    extracted = staging / "contents"
    extracted.mkdir()
    try:
        with zipfile.ZipFile(io.BytesIO(archive_data)) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_ARCHIVE_ENTRIES:
                raise GitHubInstallError("GitHub archive contains too many files.")
            expanded_size = sum(entry.file_size for entry in entries)
            if expanded_size > MAX_EXTRACTED_BYTES:
                raise GitHubInstallError("GitHub archive expands beyond the 500 MiB limit.")

            for entry in entries:
                target = (extracted / entry.filename).resolve()
                if target != extracted and extracted not in target.parents:
                    raise GitHubInstallError("GitHub archive contains an unsafe path.")
                if entry.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as source, target.open("wb") as output:
                    shutil.copyfileobj(source, output)
    except zipfile.BadZipFile as error:
        raise GitHubInstallError("GitHub returned an invalid repository archive.") from error
    except NotImplementedError as error:
        raise GitHubInstallError("GitHub archive uses unsupported compression.") from error

    roots = list(extracted.iterdir())
    if len(roots) != 1 or not roots[0].is_dir():
        raise GitHubInstallError("GitHub archive has an unexpected folder layout.")
    return roots[0]


def install_github_repository(link, parent):
    owner, repository = _repository_parts(link)
    parent_path = Path(parent).expanduser().resolve()
    parent_path.mkdir(parents=True, exist_ok=True)
    destination = (parent_path / repository).resolve()
    if destination.parent != parent_path:
        raise GitHubInstallError("Installation folder must stay inside the selected parent.")
    if destination.exists():
        raise GitHubInstallError("Installation folder already exists: " + str(destination))

    api_url = "https://api.github.com/repos/{}/{}".format(
        urllib.parse.quote(owner, safe=""),
        urllib.parse.quote(repository, safe=""),
    )
    try:
        repository_info = json.loads(
            _download(api_url, "application/vnd.github+json").decode("utf-8")
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise GitHubInstallError("GitHub returned invalid repository metadata.") from error

    branch = repository_info.get("default_branch")
    if not isinstance(branch, str) or not branch:
        raise GitHubInstallError("GitHub did not provide a default branch.")
    archive_url = "{}/zipball/{}".format(
        api_url,
        urllib.parse.quote(branch, safe=""),
    )
    archive_data = _download(archive_url, "application/vnd.github+json")

    with tempfile.TemporaryDirectory(
        prefix=".CHAINSTRUCT_IFGIT_",
        dir=str(parent_path),
    ) as temporary:
        repository_root = _extract_repository(archive_data, Path(temporary))
        repository_root.rename(destination)
    return destination
