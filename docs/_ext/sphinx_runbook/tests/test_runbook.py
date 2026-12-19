"""Tests for the runbook Sphinx extension.

Each test builds a one-page MyST project with the extension and
inspects the HTML output or the build warnings.
"""

import io
import sys
from pathlib import Path

from sphinx.application import Sphinx

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def build(tmp_path: Path, page: str) -> tuple[str, str, Path]:
    """Build *page* as ``index.md`` and return HTML, warnings and outdir.

    :param tmp_path: Empty directory for sources and output.
    :param page: MyST source of the page.
    :returns: Rendered ``index.html``, warning text and output path.
    """
    src = tmp_path / "src"
    src.mkdir()
    (src / "conf.py").write_text(
        'extensions = ["myst_parser", "sphinx_runbook"]\n'
        'myst_enable_extensions = ["colon_fence"]\n'
    )
    (src / "index.md").write_text(page)
    out = tmp_path / "out"
    warnings = io.StringIO()
    app = Sphinx(
        str(src),
        str(src),
        str(out),
        str(tmp_path / "doctrees"),
        "html",
        status=None,
        warning=warnings,
    )
    app.build()
    return (out / "index.html").read_text(), warnings.getvalue(), out


RUNBOOK = """# Page

::::{runbook} public
:::{step} Open the *namespace* list
Body one.
:::
:::{step} Log in again
:id: relogin
Body two.
:::
::::
"""


def test_steps_carry_stable_ids_and_runbook_key(tmp_path: Path) -> None:
    """Ensure steps get title-derived or explicit IDs and a page-scoped key."""
    html, warnings, _ = build(tmp_path, RUNBOOK)

    assert warnings == ""
    assert 'data-runbook="index#public"' in html
    assert 'data-step="open-the-namespace-list"' in html
    assert 'data-step="relogin"' in html
    assert "<em>namespace</em>" in html


def test_duplicate_step_id_is_reported(tmp_path: Path) -> None:
    """Ensure two steps with the same ID in one runbook produce a build error."""
    page = """::::{runbook}
:::{step} Same title
:::
:::{step} Same title
:::
::::
"""
    _, warnings, _ = build(tmp_path, page)

    assert "Duplicate step id 'same-title'" in warnings


def test_assets_are_copied_and_linked(tmp_path: Path) -> None:
    """Ensure the script and stylesheet are linked and present in the output."""
    html, _, out = build(tmp_path, RUNBOOK)

    assert (out / "_static" / "runbook.js").is_file()
    assert (out / "_static" / "runbook.css").is_file()
    assert "_static/runbook.js" in html
