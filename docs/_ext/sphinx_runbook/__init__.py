"""Sphinx extension for click-through runbooks with tickable steps.

A ``runbook`` directive holds ``step`` directives.  In HTML each step
gets a tick box; a ticked step collapses, a progress bar counts the
ticked steps and a reset button clears them.  Progress lives in the
reader's ``localStorage``, keyed by document and runbook, so it
survives reloads.  Without JavaScript every step is shown expanded.

MyST example (the outer fence needs more colons than the inner)::

    ::::{runbook}
    :::{step} Open the namespace list
    Do this.

    **Expect:** that.
    :::
    ::::

A step is identified by its title, made URL-safe, or by an explicit
``:id:``.  Ticks survive inserting or reordering steps; renaming a
step without ``:id:`` resets its tick.

The extension is self-contained so it can later move into its own
package unchanged.
"""

import re
import unicodedata
from pathlib import Path

from docutils import nodes
from docutils.parsers.rst import directives
from sphinx.application import Sphinx
from sphinx.util.docutils import SphinxDirective
from sphinx.writers.html5 import HTML5Translator

STATIC_DIR = Path(__file__).parent / "static"


class runbook(nodes.General, nodes.Element):
    """A runbook: a container of steps with shared progress."""


class runbook_step(nodes.General, nodes.Element):
    """One step of a runbook."""


class runbook_step_title(nodes.TextElement):
    """The title of a step, shown next to its tick box."""


def make_step_id(title: str) -> str:
    """Return a URL-safe identifier for a step title.

    :param title: Plain-text step title.
    :returns: Lowercase ASCII words joined by hyphens.
    """
    ascii_title = (
        unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    )
    return re.sub(r"[^a-z0-9]+", "-", ascii_title.lower()).strip("-")


class RunbookDirective(SphinxDirective):
    """``runbook`` directive: holds the steps of one runbook."""

    has_content = True
    optional_arguments = 1
    final_argument_whitespace = False

    def run(self) -> list[nodes.Node]:
        """Parse the steps and check that runbook and step IDs are unique.

        :returns: The runbook node.
        """
        name = self.arguments[0] if self.arguments else "runbook"
        seen = self.env.temp_data.setdefault("runbook_names", set())
        if name in seen:
            raise self.error(
                f"Duplicate runbook {name!r} in this document; "
                "give each runbook a distinct argument."
            )
        seen.add(name)

        node = runbook(key=f"{self.env.docname}#{name}")
        self.set_source_info(node)
        self.state.nested_parse(self.content, self.content_offset, node)

        step_ids: set[str] = set()
        for step in node.findall(runbook_step):
            if step["step_id"] in step_ids:
                raise self.error(
                    f"Duplicate step id {step['step_id']!r} in runbook "
                    f"{name!r}; give one of the steps an explicit :id:."
                )
            step_ids.add(step["step_id"])
        return [node]


class StepDirective(SphinxDirective):
    """``step`` directive: one tickable step with a title and a body."""

    has_content = True
    required_arguments = 1
    final_argument_whitespace = True
    option_spec = {"id": directives.unchanged_required}

    def run(self) -> list[nodes.Node]:
        """Build the step node from its title and body.

        :returns: The step node.
        """
        title = self.arguments[0]
        step_id = self.options.get("id") or make_step_id(title)
        if not step_id:
            raise self.error(f"Step {title!r} needs an explicit :id:.")

        node = runbook_step(step_id=step_id)
        self.set_source_info(node)
        title_nodes, messages = self.state.inline_text(title, self.lineno)
        node += runbook_step_title(title, "", *title_nodes)
        node += messages
        self.state.nested_parse(self.content, self.content_offset, node)
        return [node]


def visit_runbook_html(translator: HTML5Translator, node: runbook) -> None:
    """Open the runbook container."""
    translator.body.append(
        translator.starttag(
            node, "div", CLASS="runbook", **{"data-runbook": node["key"]}
        )
    )


def depart_runbook_html(translator: HTML5Translator, node: runbook) -> None:
    """Close the runbook container."""
    translator.body.append("</div>\n")


def visit_step_html(translator: HTML5Translator, node: runbook_step) -> None:
    """Open a step as an expanded ``<details>`` element."""
    translator.body.append(
        translator.starttag(
            node,
            "details",
            CLASS="runbook-step",
            open="open",
            **{"data-step": node["step_id"]},
        )
    )


def depart_step_html(translator: HTML5Translator, node: runbook_step) -> None:
    """Close the step."""
    translator.body.append("</details>\n")


def visit_step_title_html(
    translator: HTML5Translator, node: runbook_step_title
) -> None:
    """Open the step summary with its tick box."""
    translator.body.append(
        '<summary class="runbook-step-title">'
        '<button type="button" class="runbook-tick" role="checkbox"'
        ' aria-checked="false" aria-label="Done"></button>'
        "<span>"
    )


def depart_step_title_html(
    translator: HTML5Translator, node: runbook_step_title
) -> None:
    """Close the step summary."""
    translator.body.append("</span></summary>\n")


def visit_passthrough(translator: object, node: nodes.Element) -> None:
    """Render only the children in non-HTML builders."""


def depart_passthrough(translator: object, node: nodes.Element) -> None:
    """Counterpart of :func:`visit_passthrough`."""


def copy_static(app: Sphinx, exception: Exception | None) -> None:
    """Copy the extension's script and stylesheet into the HTML output.

    :param app: Sphinx application.
    :param exception: Build exception, if the build failed.
    """
    if exception is not None or app.builder.format != "html":
        return
    target = Path(app.outdir) / "_static"
    target.mkdir(parents=True, exist_ok=True)
    for asset in ("runbook.js", "runbook.css"):
        (target / asset).write_bytes((STATIC_DIR / asset).read_bytes())


def setup(app: Sphinx) -> dict[str, object]:
    """Register the directives, nodes and assets.

    :param app: Sphinx application.
    :returns: Extension metadata.
    """
    passthrough = (visit_passthrough, depart_passthrough)
    others = {name: passthrough for name in ("latex", "text", "man", "texinfo")}
    app.add_node(runbook, html=(visit_runbook_html, depart_runbook_html), **others)
    app.add_node(runbook_step, html=(visit_step_html, depart_step_html), **others)
    app.add_node(
        runbook_step_title,
        html=(visit_step_title_html, depart_step_title_html),
        **others,
    )
    app.add_directive("runbook", RunbookDirective)
    app.add_directive("step", StepDirective)
    app.add_js_file("runbook.js", defer="defer")
    app.add_css_file("runbook.css")
    app.connect("build-finished", copy_static)
    return {"version": "0.1", "parallel_read_safe": True, "parallel_write_safe": True}
