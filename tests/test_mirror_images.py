from pathlib import Path

import pytest

from scripts.content import mirror_images as mirror


def write_page(root: Path, language: str, url: str, alt: str = "Person") -> None:
    page = root / "docs" / language / "page.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(
        f"---\nthumbnail: {url}\n---\n\n"
        f'<img src="{url}" alt="{alt}" class="actress-photo" />\n',
        encoding="utf-8",
    )


def write_docs(root: Path, url: str) -> None:
    for language in mirror.LANGUAGES:
        write_page(root, language, url)


def manifest_for(asset: str, source: str = "https://example.test/source.jpg") -> dict:
    return {
        "version": 1,
        "release": {"repo": "owner/repo", "tag": "images"},
        "assets": {
            source: {
                "asset": asset,
                "sha256": "a" * 64,
                "bytes": 3,
                "content_type": "image/jpeg",
                "pages": ["docs/zh/page.md"],
            }
        },
    }


def test_check_accepts_release_urls(tmp_path: Path) -> None:
    url = mirror.release_base("owner/repo", "images") + "abc.jpg"
    write_docs(tmp_path, url)
    manifest = tmp_path / "maintenance" / "image-assets.json"
    mirror.save_manifest(manifest, manifest_for("abc.jpg"))

    assert mirror.check(tmp_path, manifest, "owner/repo", "images", verify=False) == 0


def test_check_rejects_external_urls(tmp_path: Path) -> None:
    write_docs(tmp_path, "https://example.test/old.jpg")
    manifest = tmp_path / "maintenance" / "image-assets.json"
    mirror.save_manifest(manifest, manifest_for("abc.jpg"))

    assert mirror.check(tmp_path, manifest, "owner/repo", "images", verify=False) == 1


def test_check_rejects_release_asset_without_manifest_entry(tmp_path: Path) -> None:
    url = mirror.release_base("owner/repo", "images") + "missing.jpg"
    write_docs(tmp_path, url)
    manifest = tmp_path / "maintenance" / "image-assets.json"
    mirror.save_manifest(manifest, manifest_for("abc.jpg"))

    assert mirror.check(tmp_path, manifest, "owner/repo", "images", verify=False) == 1


def test_rewrite_docs_updates_all_languages_and_escaped_urls(tmp_path: Path) -> None:
    source = "https://example.test/a.jpg?x=1&y=2"
    target = mirror.release_base("owner/repo", "images") + "abc.jpg"
    for language in mirror.LANGUAGES:
        write_page(tmp_path, language, source)
    escaped = source.replace("&", "&amp;")
    page = tmp_path / "docs" / "en" / "escaped.md"
    page.write_text(f'<img src="{escaped}" alt="Person" />\n', encoding="utf-8")

    changed = mirror.rewrite_docs(tmp_path, {source: target})

    assert changed == 4
    for language in mirror.LANGUAGES:
        text = (tmp_path / "docs" / language / "page.md").read_text(encoding="utf-8")
        assert source not in text
        assert target in text
    assert target in page.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("data", "content_type", "extension"),
    [
        (b"\xff\xd8\xffrest", "", ".jpg"),
        (b"\x89PNG\r\n\x1a\nrest", "application/octet-stream", ".png"),
        (b"RIFF\x00\x00\x00\x00WEBPrest", "", ".webp"),
        (b"<svg xmlns='http://www.w3.org/2000/svg'></svg>", "", ".svg"),
        (b"anything", "image/avif", ".avif"),
    ],
)
def test_detect_extension(data: bytes, content_type: str, extension: str) -> None:
    assert mirror.detect_extension(data, content_type) == extension


def test_verify_notes_release_assets_missing_from_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    url = mirror.release_base("owner/repo", "images") + "abc.jpg"
    write_docs(tmp_path, url)
    manifest = tmp_path / "maintenance" / "image-assets.json"
    mirror.save_manifest(manifest, manifest_for("abc.jpg"))
    monkeypatch.setattr(
        mirror,
        "release_assets",
        lambda repo, tag: {"abc.jpg": 3, "retained-old.jpg": 10},
    )

    # Retained replaced assets are expected in the release: note, not error.
    assert mirror.check(tmp_path, manifest, "owner/repo", "images", verify=True) == 0
    out = capsys.readouterr().out
    assert "not in the manifest" in out
    assert "retained-old.jpg" in out


def test_is_release_url_distinguishes_repository_and_tag() -> None:
    base = mirror.release_base("owner/repo", "images")

    assert mirror.is_release_url(base + "a.jpg", "owner/repo", "images")
    assert not mirror.is_release_url(base + "a.jpg", "owner/other", "images")
    assert not mirror.is_release_url(base + "a.jpg", "owner/repo", "old-images")
