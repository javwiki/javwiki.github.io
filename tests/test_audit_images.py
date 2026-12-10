from pathlib import Path

import pytest

from scripts.checks.audit_images import image_references, inventory


def test_all_reference_types_without_claiming_visual_verification(
    tmp_path: Path,
) -> None:
    body = """---
thumbnail: "https://example.test/portrait---2026.jpg"
---
<img src='https://example.test/portrait---2026.jpg' alt="Person" />
![Portrait](https://example.test/other.png)
![Archive][photo]
[photo]: https://example.test/archive.jpg
```html
<img src="https://example.test/example-only.jpg">
```
"""
    for language in ("zh", "ja", "en"):
        base = tmp_path / "docs" / language / "人物" / "女优" / "あ" / "あ"
        base.mkdir(parents=True)
        (base / "Person.md").write_text(body)
        (base / "Missing.md").write_text("# No image\n")
    report = inventory(tmp_path)
    assert report["unique_images"] == 3
    assert report["counts"]["zh"] == {"markdown_pages_scanned": 2, "references": 4}
    assert len(report["pages"]) == 6
    assert report["translation_drift"] == []
    assert {p["review_status"] for p in report["pages"]} == {
        "not_reviewed",
        "not_applicable",
    }
    assert all(p["issues"] == [] for p in report["pages"])
    translated = tmp_path / "docs" / "en" / "人物" / "女优" / "あ" / "あ" / "Person.md"
    translated.write_text(body.replace("other.png", "wrong.png"))
    assert inventory(tmp_path)["translation_drift"] == [
        {"page": "人物/女优/あ/あ/Person.md", "language": "en"}
    ]


def test_empty_old_content_root_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    with pytest.raises(ValueError, match="refusing an empty audit"):
        inventory(tmp_path)


def test_html_sources_and_missing_alt_are_retained() -> None:
    refs = image_references(
        '<picture><source srcset="a.webp 1x, b.webp 2x"><img src="a.jpg"></picture>'
    )
    assert [r["url"] for r in refs] == ["a.webp", "b.webp", "a.jpg"]
    assert refs[-1]["alt"] == ""


def test_missing_alt_and_thumbnail_disagreement(tmp_path: Path) -> None:
    body = "---\nthumbnail: wrong.jpg\n---\n<img src='portrait.jpg'>\n"
    for language in ("zh", "ja", "en"):
        page = tmp_path / "docs" / language / "page.md"
        page.parent.mkdir(parents=True)
        page.write_text(body)
    assert inventory(tmp_path)["pages"][0]["issues"] == [
        "thumbnail_display_mismatch",
        "missing_alt",
    ]


def test_metadata_only_thumbnail_is_not_a_display_mismatch(tmp_path: Path) -> None:
    for language in ("zh", "ja", "en"):
        page = tmp_path / "docs" / language / "work.md"
        page.parent.mkdir(parents=True)
        page.write_text("---\nthumbnail: cover.jpg\n---\n# Work\n")
    assert inventory(tmp_path)["pages"][0]["issues"] == ["thumbnail_metadata_only"]


def test_img_srcset_inherits_alt_and_is_checked() -> None:
    body = '<img src="a.jpg" srcset="a.webp 1x, b.webp 2x" alt="Person">\n'
    refs = image_references(body)
    assert [(r["kind"], r["url"], r["alt"]) for r in refs] == [
        ("html", "a.jpg", "Person"),
        ("srcset", "a.webp", "Person"),
        ("srcset", "b.webp", "Person"),
    ]
    refs = image_references('<img srcset="a.webp 1x, b.webp 2x">\n')
    assert refs and all(not r["alt"] for r in refs)


def test_srcset_url_containing_comma_is_kept_intact() -> None:
    refs = image_references(
        '<img src="a.jpg" alt="P" '
        'srcset="https://example.test/a,b.jpg 1x, https://example.test/c.jpg 2x">\n'
    )
    assert [r["url"] for r in refs if r["kind"] == "srcset"] == [
        "https://example.test/a,b.jpg",
        "https://example.test/c.jpg",
    ]


def test_picture_source_srcset_without_img_alt_is_not_double_counted() -> None:
    refs = image_references(
        '<picture><source srcset="a.webp 1x"><img src="a.jpg" alt="Person"></picture>'
    )
    assert [(r["kind"], r["alt"]) for r in refs] == [
        ("picture_source", ""),
        ("html", "Person"),
    ]


def test_metadata_only_thumbnail_fails_main(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts.checks.audit_images import main

    for language in ("zh", "ja", "en"):
        page = tmp_path / "docs" / language / "work.md"
        page.parent.mkdir(parents=True)
        page.write_text("---\nthumbnail: cover.jpg\n---\n# Work\n")
    monkeypatch.setattr(
        "sys.argv", ["audit_images.py", "--root", str(tmp_path)]
    )
    assert main() == 1
