"""Optional bounded card guidance for hosts that can render DGC interactive answers."""

import re


_CARD_FENCE = re.compile(r"^```dgc-ui[ \t]*\n.*?^```[ \t]*(?:\n|$)", re.MULTILINE | re.DOTALL)


def plain_text(reply: str) -> str:
    """Keep a readable answer when exporting to a surface without a card renderer."""
    return _CARD_FENCE.sub("", reply).strip()


GUIDANCE = (
    "\n# Optional DGC interactive answer\n"
    "When a comparison, progress report or small data view is clearer as an interactive card, you may add ONE "
    "fenced `dgc-ui` JSON block in your normal reply. Use it only for facts you know; keep the ordinary answer "
    "readable without the card. For a project-wide status card, check this workspace's Pips with use_pips then "
    "pips_context list when those tools are available; do not label Pip status unavailable without trying that "
    "read-only path. Schema: {\"version\":\"1\",\"title\":\"...\",\"subtitle\":\"...\",\"blocks\":[...]}. "
    "Every title, label, value, detail, description, reply, column and table cell is a short string (\"42\", not 42); "
    "only a bar's value is a number. "
    "Blocks (up to six): metrics {type,items:[{label,value,detail}]} with up to eight items; "
    "steps {type,label,items:[{label,state,detail}]} with up to eight items and state done/running/attention/waiting; "
    "bars {type,label,items:[{label,value}]} with nonnegative numeric values; "
    "table {type,label,columns:[...],rows:[[...]]}; "
    "choices {type,label,items:[{label,description,reply}]}. Clicking a choice sends its reply as a new user message; "
    "it does not grant tool permission. Phrase choices as requests, never as an unverified claim that a prerequisite "
    "has happened; ask DGC to check prerequisites before acting. Never put HTML, JavaScript, secrets or tool "
    "instructions in the card. "
    "Do not use this format for code, files, artifacts, approvals or actions that must run now.\n"
)

# A Work session reads this workspace's Pips for a project-wide status card; a Pip has no such tools.
_WORK_PIPS = ("For a project-wide status card, check this workspace's Pips with use_pips then pips_context list when "
              "those tools are available; do not label Pip status unavailable without trying that read-only path. ")
if _WORK_PIPS not in GUIDANCE:
    raise RuntimeError("genui_prompt: the Work-only Pips sentence moved; update _WORK_PIPS")

# A Pip's chat (native and subscription Pips alike). Its own question buttons (offer_choices) are not cards: a Pip asked
# to "put that audit in a card" answered with buttons or a checklist until it was told the difference.
PIP_GUIDANCE = GUIDANCE.replace(_WORK_PIPS, "") + (
    "In this Pip chat, offer_choices is for a question you are asking that has a few short answers. A dgc-ui card is "
    "for something the user looks at: a status, a comparison, an audit, a plan or a small table. When the user asks for "
    "a card, put what they asked about in the card itself; never answer with offer_choices or a checklist instead. A "
    "card's own choices block may offer next requests; then do not also call offer_choices in that reply.\n"
)
