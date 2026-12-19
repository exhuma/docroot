#!/usr/bin/env python3
"""Build the ZIP archives used by the click-through runbooks.

Usage::

    python3 scripts/make_test_corpus.py [OUTPUT_DIR]

OUTPUT_DIR defaults to ``deploy/dev/corpus`` (ignored by git).  Files
named ``ok-*`` must be accepted by an upload, ``bad-*`` rejected, and
``main-*`` are successive builds for a floating ref.  Every page names
the archive it came from, so the served content shows which upload a
URL resolves to.  Only the standard library is used.
"""

import stat
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSS = "body{font-family:sans-serif;max-width:40em;margin:2em auto}"


def page(title: str, body: str, lang: str = "en") -> str:
    """Return a small HTML page linking the other pages of the site.

    :param title: Page title and heading.
    :param body: HTML body content.
    :param lang: Language code of the page.
    :returns: HTML document.
    """
    return (
        f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">'
        f'<title>{title}</title><link rel="stylesheet" href="style.css">'
        f"</head><body><h1>{title}</h1>{body}"
        '<p><a href="index.html">Home</a> · '
        '<a href="guide/install.html">Install</a> · '
        '<a href="api.html">API</a></p></body></html>'
    )


def docs(label: str, lang: str = "en", drop: tuple[str, ...] = ()) -> dict:
    """Return the files of a small documentation site.

    :param label: Text identifying the archive, shown on every page.
    :param lang: Language code.
    :param drop: Paths to leave out.
    :returns: Mapping of archive path to content.
    """
    files = {
        "index.html": page(f"Demo docs {label}", f"<p>Archive: {label}</p>", lang),
        "style.css": CSS,
        "guide/install.html": page(f"Install ({label})", "<p>pip install</p>", lang),
        "api.html": page(f"API ({label})", "<p>Reference.</p>", lang),
    }
    for path in drop:
        files.pop(path)
    return files


def write(out: Path, name: str, files: dict) -> None:
    """Write *files* as the ZIP archive *name* in *out*."""
    with zipfile.ZipFile(out / name, "w", zipfile.ZIP_DEFLATED) as zf:
        for path, content in files.items():
            zf.writestr(path, content)


def many_pages(label: str, total: int) -> dict:
    """Return a site padded with extra pages to *total* files."""
    files = docs(label)
    extra = total - len(files)
    files.update({f"pages/p{i:03}.html": f"<p>{i}</p>" for i in range(extra)})
    return files


def main() -> None:
    """Write all archives into the output directory."""
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "deploy/dev/corpus"
    out.mkdir(parents=True, exist_ok=True)

    write(out, "ok-1.0.0-en.zip", docs("1.0.0 en"))
    write(out, "ok-1.0.0-fr.zip", docs("1.0.0 fr", "fr"))
    write(out, "ok-1.1.0-en.zip", docs("1.1.0 en"))
    write(out, "ok-1.2.0-en-no-api-page.zip", docs("1.2.0 en", drop=("api.html",)))
    write(out, "ok-2.0.0-rc.1-en.zip", docs("2.0.0-rc.1 en"))
    write(out, "ok-10.0.0-en.zip", docs("10.0.0 en"))
    files = docs("metadata en")
    files["metadata.toml"] = 'uploader_subject = "mallory"\n'
    write(out, "ok-with-metadata-toml.zip", files)
    files = docs("unicode en")
    files["Überblick und Ärger.html"] = page("Unicode", "<p>ÄÖÜ ß 日本語</p>")
    files["with space/page one.html"] = page("Spaces", "<p>space</p>")
    write(out, "ok-unicode-names.zip", files)
    write(out, "ok-500-files.zip", many_pages("500 files", 500))

    files = docs("main A en")
    files["old.html"] = page("Old page (main A)", "<p>Removed in main B.</p>")
    write(out, "main-a-en.zip", files)
    write(out, "main-b-en.zip", docs("main B en"))
    write(out, "main-b-de.zip", docs("main B de", "de"))

    write(out, "bad-no-index.zip", docs("bad", drop=("index.html",)))
    write(out, "bad-nested-index.zip", {f"site/{k}": v for k, v in docs("bad").items()})
    write(out, "bad-traversal.zip", {**docs("bad"), "../evil.html": "evil"})
    write(out, "bad-absolute.zip", {**docs("bad"), "/tmp/evil.html": "evil"})
    write(out, "bad-501-files.zip", many_pages("501 files", 501))

    with zipfile.ZipFile(out / "bad-symlink.zip", "w") as zf:
        for path, content in docs("bad").items():
            zf.writestr(path, content)
        link = zipfile.ZipInfo("passwd.html")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(link, "/etc/passwd")

    # 501 MiB of zeros: small on the wire, over the 500 MB limit.
    with zipfile.ZipFile(out / "bad-too-large.zip", "w", zipfile.ZIP_DEFLATED) as zf:
        for path, content in docs("bad").items():
            zf.writestr(path, content)
        info = zipfile.ZipInfo("blob.bin")
        info.compress_type = zipfile.ZIP_DEFLATED
        with zf.open(info, "w", force_zip64=True) as blob:
            for _ in range(501):
                blob.write(b"\0" * (1024 * 1024))

    (out / "bad-not-a-zip.zip").write_text("this is not a zip archive\n")
    print(f"Test archives written to {out}")


if __name__ == "__main__":
    main()
