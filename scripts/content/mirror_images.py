#!/usr/bin/env python3
"""Mirror content images to GitHub release assets and validate the references.

The public site does not keep content images in Git. Every image referenced by
``thumbnail:`` or by a page image tag is stored as an asset on one GitHub
release (tag ``images``) and the Markdown files point at the release download
URL. ``maintenance/image-assets.json`` keeps the original source URL, hash,
size and pages for each asset so the mirror stays auditable.

Examples::

    # Publish new external images, rewrite the three language trees and update
    # the manifest. Requires an authenticated `gh` CLI.
    uv run --locked --no-dev python scripts/content/mirror_images.py --publish

    # Offline check used before push and by CI.
    uv run --locked --no-dev python scripts/content/mirror_images.py --check

    # Also ask GitHub whether every manifest asset still exists (CI).
    uv run --locked --no-dev python scripts/content/mirror_images.py --check --verify
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import subprocess
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.checks.audit_images import image_references  # noqa: E402

LANGUAGES = ("zh", "ja", "en")
DEFAULT_TAG = "images"
DEFAULT_MANIFEST = ROOT / "maintenance" / "image-assets.json"
DEFAULT_RELEASE_TITLE = "Content images"
USER_AGENT = (
    "javwiki-image-mirror/1.0 "
    "(+https://github.com/javwiki/javwiki.github.io; image archival)"
)
DOWNLOAD_ATTEMPTS = 4
EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/svg+xml": ".svg",
    "image/avif": ".avif",
    "image/bmp": ".bmp",
}
RELEASE_URL_RE = re.compile(
    r"^https://github\.com/(?P<repo>[^/]+/[^/]+)/releases/download/"
    r"(?P<tag>[^/]+)/(?P<asset>[^/?#]+)$"
)


class MirrorError(RuntimeError):
    """A recoverable image mirroring or validation error."""


@dataclass(frozen=True)
class DownloadedImage:
    data: bytes
    content_type: str
    extension: str
    sha256: str
    asset: str


def repo_from_git(root: Path) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "remote", "get-url", "origin"],
            check=True,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    match = re.search(
        r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?$", result.stdout.strip()
    )
    return match[1] if match else None


def resolve_repo(
    root: Path, value: str | None, manifest_repo: str | None = None
) -> str:
    repo = (
        value
        or manifest_repo
        or os.environ.get("GITHUB_REPOSITORY")
        or repo_from_git(root)
    )
    if not repo or "/" not in repo:
        raise MirrorError(
            "Cannot determine the GitHub repository; pass --repo OWNER/REPO"
        )
    return repo


def release_base(repo: str, tag: str) -> str:
    return f"https://github.com/{repo}/releases/download/{tag}/"


def load_manifest(path: Path) -> dict:
    if not path.exists():
        return {"version": 1, "assets": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("assets"), dict):
        raise MirrorError(f"Invalid image manifest: {path}")
    data.setdefault("version", 1)
    return data


def save_manifest(path: Path, manifest: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True)
    path.write_text(text + "\n", encoding="utf-8")


def collect_references(root: Path) -> dict[str, set[str]]:
    references: dict[str, set[str]] = defaultdict(set)
    base = root / "docs"
    for language in LANGUAGES:
        directory = base / language
        files = sorted(directory.rglob("*.md"))
        if not files:
            raise MirrorError(f"No Markdown content found in {directory}")
        for path in files:
            for reference in image_references(path.read_text(encoding="utf-8")):
                url = reference["url"].strip()
                if url:
                    references[url].add(path.relative_to(root).as_posix())
    return dict(references)


def manifest_asset_names(manifest: dict) -> set[str]:
    return {
        str(entry.get("asset"))
        for entry in manifest["assets"].values()
        if entry.get("asset")
    }


def is_release_url(url: str, repo: str, tag: str) -> bool:
    match = RELEASE_URL_RE.match(url)
    return bool(match and match["repo"] == repo and match["tag"] == tag)


def downloaded_from_bytes(
    url: str, data: bytes, content_type: str, sha256: str | None = None
) -> DownloadedImage:
    if not data:
        raise MirrorError(f"Empty image response: {url}")
    extension = detect_extension(data, content_type)
    digest = sha256 or hashlib.sha256(data).hexdigest()
    return DownloadedImage(
        data=data,
        content_type=content_type,
        extension=extension,
        sha256=digest,
        asset=f"{digest[:20]}{extension}",
    )


def detect_extension(data: bytes, content_type: str) -> str:
    media_type = (content_type or "").split(";", 1)[0].strip().lower()
    if media_type in EXTENSIONS:
        return EXTENSIONS[media_type]
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data[:6] in {b"GIF87a", b"GIF89a"}:
        return ".gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if b"ftypavif" in data[:64] or b"ftypavis" in data[:64]:
        return ".avif"
    if data[:2] == b"BM":
        return ".bmp"
    head = data[:512].lstrip().lower()
    if head.startswith(b"<?xml") or head.startswith(b"<svg"):
        return ".svg"
    raise MirrorError(f"Unsupported image content type: {content_type or 'unknown'}")


def fetch_image(
    url: str, cache_dir: Path, timeout: int, refresh: bool
) -> DownloadedImage:
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"}:
        raise MirrorError(f"Not a remote image URL: {url}")
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file = cache_dir / f"{hashlib.sha256(url.encode()).hexdigest()}.bin"
    if cache_file.exists() and not refresh:
        data = cache_file.read_bytes()
        return downloaded_from_bytes(url, data, "")

    encoded = quote(url, safe=":/?&=#%+@!$,;~*'()[]-._")
    request = Request(
        encoded,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "image/avif,image/webp,image/png,image/jpeg,image/*;q=0.8,*/*;q=0.5",
            "Referer": f"{parsed.scheme}://{parsed.netloc}/",
        },
    )
    last_error: Exception | None = None
    for attempt in range(DOWNLOAD_ATTEMPTS):
        try:
            with urlopen(request, timeout=timeout) as response:
                data = response.read()
                content_type = response.headers.get("Content-Type", "")
                downloaded = downloaded_from_bytes(url, data, content_type)
                cache_file.write_bytes(data)
                return downloaded
        except HTTPError as error:
            last_error = error
            if (
                error.code in {429, 500, 502, 503, 504}
                and attempt + 1 < DOWNLOAD_ATTEMPTS
            ):
                retry_after = error.headers.get("Retry-After", "")
                delay = (
                    int(retry_after) if retry_after.isdigit() else 2 ** (attempt + 1)
                )
                time.sleep(delay)
                continue
            break
        except (URLError, TimeoutError, OSError) as error:
            last_error = error
            if attempt + 1 < DOWNLOAD_ATTEMPTS:
                time.sleep(2 ** (attempt + 1))
                continue
            break
    raise MirrorError(f"Cannot download {url}: {last_error}") from last_error


def run_gh(args: list[str], repo: str, repo_flag: bool = True) -> str:
    command = ["gh", *args]
    if repo_flag:
        command.extend(["--repo", repo])
    try:
        result = subprocess.run(
            command, check=True, capture_output=True, text=True, env=os.environ.copy()
        )
    except FileNotFoundError as error:
        raise MirrorError("The GitHub CLI (`gh`) is required for publishing") from error
    except subprocess.CalledProcessError as error:
        detail = (error.stderr or error.stdout or "").strip()
        raise MirrorError(f"gh {' '.join(args)} failed: {detail}") from error
    return result.stdout


def ensure_release(repo: str, tag: str) -> None:
    try:
        run_gh(["release", "view", tag, "--json", "tagName"], repo)
    except MirrorError:
        run_gh(
            [
                "release",
                "create",
                tag,
                "--title",
                DEFAULT_RELEASE_TITLE,
                "--notes",
                "Content images mirrored from the pages in this repository.",
                "--latest=false",
            ],
            repo,
        )


def release_assets(repo: str, tag: str) -> dict[str, int]:
    release_id = run_gh(
        ["api", f"repos/{repo}/releases/tags/{tag}", "--jq", ".id"],
        repo,
        repo_flag=False,
    ).strip()
    output = run_gh(
        [
            "api",
            "--paginate",
            f"repos/{repo}/releases/{release_id}/assets?per_page=100",
            "--jq",
            ".[] | [.name, .size] | @tsv",
        ],
        repo,
        repo_flag=False,
    )
    assets: dict[str, int] = {}
    for line in output.splitlines():
        if not line.strip():
            continue
        name, _, size = line.partition("\t")
        assets[name] = int(size or 0)
    return assets


def upload_asset(repo: str, tag: str, asset: str, data: bytes, cache_dir: Path) -> None:
    upload_dir = cache_dir / "upload"
    upload_dir.mkdir(parents=True, exist_ok=True)
    path = upload_dir / asset
    path.write_bytes(data)
    try:
        run_gh(["release", "upload", tag, str(path), "--clobber"], repo)
    finally:
        path.unlink(missing_ok=True)


def rewrite_docs(root: Path, replacements: dict[str, str]) -> int:
    if not replacements:
        return 0
    variants: dict[str, str] = {}
    for source, target in replacements.items():
        variants[source] = target
        escaped = html.escape(source, quote=True)
        if escaped != source:
            variants[escaped] = target
    changed = 0
    ordered = sorted(variants.items(), key=lambda item: len(item[0]), reverse=True)
    for language in LANGUAGES:
        for path in sorted((root / "docs" / language).rglob("*.md")):
            text = path.read_text(encoding="utf-8")
            updated = text
            for source, target in ordered:
                if source in updated:
                    updated = updated.replace(source, target)
            if updated != text:
                path.write_text(updated, encoding="utf-8")
                changed += 1
    return changed


def publish(
    root: Path,
    manifest_path: Path,
    repo: str,
    tag: str,
    workers: int,
    timeout: int,
    refresh: bool,
    match: str | None,
) -> int:
    manifest = load_manifest(manifest_path)
    manifest["release"] = {
        "repo": repo,
        "tag": tag,
        "base_url": release_base(repo, tag),
    }
    references = collect_references(root)
    external = {
        url: pages
        for url, pages in references.items()
        if not is_release_url(url, repo, tag)
    }
    if match:
        external = {url: pages for url, pages in external.items() if match in url}
    if not external:
        print("No external image references left to publish.")
        save_manifest(manifest_path, manifest)
        return check(root, manifest_path, repo, tag, verify=False)

    ensure_release(repo, tag)
    assets = release_assets(repo, tag)
    cache_dir = root / ".cache" / "image-mirror"
    failures: list[str] = []
    published: list[tuple[str, DownloadedImage, set[str]]] = []
    reused: list[tuple[str, dict, set[str]]] = []

    def load(url: str) -> tuple[str, DownloadedImage | None, Exception | None]:
        try:
            existing = manifest["assets"].get(url)
            if (
                isinstance(existing, dict)
                and existing.get("asset") in assets
                and not refresh
            ):
                return url, None, None
            return url, fetch_image(url, cache_dir, timeout, refresh), None
        except Exception as error:  # report per URL and continue publishing
            return url, None, error

    with ThreadPoolExecutor(max_workers=max(1, workers)) as executor:
        results = list(executor.map(load, external))

    for url, downloaded, error in results:
        pages = external[url]
        if error is not None:
            failures.append(f"{url}: {error}")
            continue
        if downloaded is None:
            entry = manifest["assets"][url]
            entry["pages"] = sorted(pages)
            reused.append((url, entry, pages))
            continue
        if downloaded.asset not in assets:
            try:
                upload_asset(repo, tag, downloaded.asset, downloaded.data, cache_dir)
            except MirrorError as upload_error:
                failures.append(f"{url}: {upload_error}")
                continue
            assets[downloaded.asset] = len(downloaded.data)
        entry = {
            "asset": downloaded.asset,
            "sha256": downloaded.sha256,
            "bytes": len(downloaded.data),
            "content_type": downloaded.content_type,
            "pages": sorted(pages),
        }
        manifest["assets"][url] = entry
        published.append((url, downloaded, pages))

    replacements = {
        url: f"{release_base(repo, tag)}{entry['asset']}"
        for url, entry in manifest["assets"].items()
        if url in external and entry.get("asset") in assets
    }
    rewritten = rewrite_docs(root, replacements)
    save_manifest(manifest_path, manifest)

    print(
        f"Published {len(published)} new image(s), reused {len(reused)}, "
        f"rewrote {rewritten} Markdown file(s)."
    )
    for url, _entry, _pages in reused:
        print(f"reused  {url}")
    for url, _downloaded, _pages in published:
        print(f"uploaded {url} -> {manifest['assets'][url]['asset']}")
    if failures:
        print(f"\n{len(failures)} image(s) were not published:", file=sys.stderr)
        for failure in failures:
            print(f"  {failure}", file=sys.stderr)
    return check(root, manifest_path, repo, tag, verify=False) or (1 if failures else 0)


def check(root: Path, manifest_path: Path, repo: str, tag: str, verify: bool) -> int:
    manifest = load_manifest(manifest_path)
    references = collect_references(root)
    known_assets = manifest_asset_names(manifest)
    base = release_base(repo, tag)
    errors: list[str] = []
    release_refs = 0
    external_refs: list[str] = []
    unknown_assets: set[str] = set()
    for url in references:
        if is_release_url(url, repo, tag):
            release_refs += 1
            asset = url[len(base) :]
            if asset not in known_assets:
                unknown_assets.add(asset)
        else:
            external_refs.append(url)

    for asset in sorted(unknown_assets):
        errors.append(f"Release image has no manifest entry: {asset}")
    for url in sorted(external_refs):
        errors.append(f"External image URL remains: {url}")

    if verify:
        try:
            assets = release_assets(repo, tag)
        except MirrorError as error:
            errors.append(str(error))
        else:
            for entry in manifest["assets"].values():
                asset = str(entry.get("asset", ""))
                if asset not in assets:
                    errors.append(f"Manifest asset missing from release: {asset}")
                elif int(entry.get("bytes", 0)) != assets[asset]:
                    errors.append(
                        f"Asset size mismatch: {asset} "
                        f"(manifest {entry.get('bytes')}, release {assets[asset]})"
                    )
            # Replaced assets are deliberately retained in the release for
            # historical pages, so release-only names are reported, not
            # failed; they should still be visible when auditing drift.
            release_only = sorted(set(assets) - known_assets)
            if release_only:
                listed = ", ".join(release_only[:10])
                suffix = ", ..." if len(release_only) > 10 else ""
                print(
                    f"Note: {len(release_only)} release asset(s) are not in the "
                    f"manifest (retained replaced assets): {listed}{suffix}"
                )

    used_assets = {
        url[len(base) :] for url in references if is_release_url(url, repo, tag)
    }
    unused = known_assets - used_assets
    print(
        f"{len(references)} distinct image URLs; {release_refs} release URL(s), "
        f"{len(external_refs)} external URL(s); "
        f"{len(known_assets)} manifest asset(s), {len(unused)} unused."
    )
    if unused:
        print(f"Note: {len(unused)} manifest asset(s) are no longer referenced.")
    for error in errors[:50]:
        print(f"ERROR: {error}", file=sys.stderr)
    if len(errors) > 50:
        print(f"ERROR: ... and {len(errors) - 50} more", file=sys.stderr)
    return 1 if errors else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--repo", help="GitHub repository, OWNER/REPO")
    parser.add_argument("--tag", default=DEFAULT_TAG)
    parser.add_argument("--publish", action="store_true", help="Upload new images")
    parser.add_argument("--check", action="store_true", help="Validate references")
    parser.add_argument(
        "--verify", action="store_true", help="Ask GitHub whether assets exist"
    )
    parser.add_argument("--workers", type=int, default=2, help="Parallel downloads")
    parser.add_argument("--timeout", type=int, default=60, help="Download timeout")
    parser.add_argument("--refresh", action="store_true", help="Ignore download cache")
    parser.add_argument("--match", help="Only publish URLs containing this text")
    args = parser.parse_args()

    if not args.publish and not args.check:
        args.check = True

    try:
        manifest_repo = load_manifest(args.manifest).get("release", {}).get("repo")
        repo = resolve_repo(args.root, args.repo, manifest_repo)
        if args.publish:
            return publish(
                args.root,
                args.manifest,
                repo,
                args.tag,
                args.workers,
                args.timeout,
                args.refresh,
                args.match,
            )
        return check(args.root, args.manifest, repo, args.tag, args.verify)
    except MirrorError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
