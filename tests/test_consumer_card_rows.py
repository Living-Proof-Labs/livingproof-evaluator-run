# SPDX-License-Identifier: Apache-2.0
"""More of the card-row check (#96, #97): what it must refuse and the markup it must still read.

The failing-first test covers a removed card row, a plain ``li`` and a Failed row. These add
the other ways a row can drop off the card while the raw JSON viewer keeps its label, the
Not checked and Setting rows the check must not require, and light markup changes the
reporter could make without changing what a reader sees. Added in review (Vera).
"""

from __future__ import annotations

import pytest
from test_consumer import ROW_LABELS, artifacts, card_row, consumer, run  # noqa: F401

LABEL = ROW_LABELS[2]
PAGE = "unitree-g1-stock-mujoco-hallway/stock/report.html"
SR = "<span class='eval-sr'>Passed: </span>"


def _rewrite(fixture, change):
    html = fixture[0] / PAGE
    text = change(html.read_text())
    assert f"&quot;{LABEL}&quot;" in text
    html.write_text(text)


def _row(change):
    return lambda text: text.replace(card_row(LABEL), change(card_row(LABEL)))


REFUSED = {
    "title-renamed": _row(lambda row: row.replace(LABEL, "Trials match plan")),
    "label-only-in-eval-sr": _row(
        lambda row: row.replace(f"{SR}{LABEL}", f"<span class='eval-sr'>Passed: {LABEL}</span>")
    ),
    "label-only-in-tag": _row(
        lambda row: row.replace(f"{SR}{LABEL}", f"{SR}<span class='eval-check-tag'>{LABEL}</span>")
    ),
    "label-only-in-detail": _row(
        lambda row: row.replace(f"{SR}{LABEL}</p>", f"{SR}</p>").replace("ok.", LABEL)
    ),
    "not-checked": _row(lambda row: row.replace("is-passed", "is-not-checked")),
    "setting": _row(lambda row: row.replace("is-passed", "is-setting")),
    "no-state": _row(lambda row: row.replace(" is-passed", "")),
    "card-dropped": lambda text: "".join(
        text.split("<ul class='eval-checklist'>")[0:1]
        + ["<ul class='eval-checklist'></ul>"]
        + text.split("</ul>", 1)[1:]
    ),
}


@pytest.mark.parametrize("kind", sorted(REFUSED))
def test_refuses_a_check_row_the_card_does_not_show_as_passed(artifacts, kind):  # noqa: F811
    _rewrite(artifacts, REFUSED[kind])
    with pytest.raises(ValueError, match="report omits the row"):
        run(artifacts)


READ = {
    "whitespace-between-tags": _row(
        lambda row: row.replace("><", ">\n    <").replace(
            f"</span>{LABEL}</p>", f"</span>\n  {LABEL}\n</p>"
        )
    ),
    "nested-spans": _row(
        lambda row: row.replace(
            f"{SR}{LABEL}",
            f"{SR}<span class='x'><strong>Trials</strong> match <em>the</em> plan</span>",
        )
    ),
    "attribute-order-and-quotes": _row(
        lambda row: row.replace(
            "<li class='eval-check is-passed'>",
            '<li data-row="3" class="is-passed eval-check  extra">',
        ).replace("<p class='eval-check-title'>", '<p id="t3" class="eval-check-title big">')
    ),
    "uppercase-tags": _row(
        lambda row: (
            row.replace("<li ", "<LI ")
            .replace("</li>", "</LI>")
            .replace("<p class='eval-check-title'>", "<P CLASS='eval-check-title'>")
        )
    ),
    "character-references": _row(lambda row: row.replace(LABEL, "&#84;rials match&#x20;the plan")),
    "comment-in-title": _row(lambda row: row.replace(LABEL, "Trials match <!-- x -->the plan")),
    "eval-sr-after-label": _row(
        lambda row: row.replace(f"{SR}{LABEL}", f"{LABEL}<span class='eval-sr'> (passed)</span>")
    ),
    "void-tags": _row(
        lambda row: row.replace(
            "<div class='eval-check-body'>",
            "<div class='eval-check-body'><br/><img src='x.png' alt=''><wbr>",
        )
    ),
}


@pytest.mark.parametrize("kind", sorted(READ))
def test_reads_a_passed_row_through_light_markup_changes(artifacts, kind):  # noqa: F811
    _rewrite(artifacts, READ[kind])
    assert run(artifacts)["checks"]


def test_does_not_require_the_not_checked_or_setting_rows(artifacts):  # noqa: F811
    """The live card also lists Not checked items and Settings; only the five checks must pass."""
    extra = (
        "<li class='eval-check is-not-checked'><div class='eval-check-body'><p class='eval-check-title'>"
        "<span class='eval-sr'>Not checked: </span>Spec files<span class='eval-check-tag'>Not checked</span>"
        "</p></div></li><li class='eval-check is-setting'><div class='eval-check-body'>"
        "<p class='eval-check-title'><span class='eval-sr'>Setting: </span>Longest gap allowed</p></div></li>"
    )
    _rewrite(artifacts, lambda text: text.replace("</ul>", f"{extra}</ul>", 1))
    shown = consumer.card_rows((artifacts[0] / PAGE).read_text())
    assert shown["Spec files"] == "not-checked"
    assert shown["Longest gap allowed"] == "setting"
    assert run(artifacts)["checks"]
    _rewrite(artifacts, lambda text: text.replace(extra, ""))
    assert run(artifacts)["checks"]
