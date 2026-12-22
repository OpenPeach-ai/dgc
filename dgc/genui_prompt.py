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

# A Pip's chat (native and subscription Pips alike). A Pip's other cards come from its tools (Connect, Allow, a draft, its
# question buttons), so asked to "put that audit in a card" it looked for a card tool, said it had none, or used
# offer_choices or a checklist (29 Nov, live, deepseek-v4.1-flash). So: there is no card tool, the Pip writes the block
# itself, one small example, and what offer_choices is for beside it.
PIP_GUIDANCE = GUIDANCE.replace(_WORK_PIPS, "") + (
    "In this Pip chat you draw such a card yourself: there is no card tool. Write the block as text inside your reply, "
    "exactly like this, and DGC shows it as the card, its choices as buttons:\n"
    "```dgc-ui\n"
    '{"version":"1","title":"Cart audit","blocks":[{"type":"steps","label":"Problems","items":[{"label":"Duplicate rows",'
    '"state":"attention","detail":"Adding a tile twice makes two rows"}]},{"type":"choices","label":"Next","items":'
    '[{"label":"Fix it","description":"Merge duplicates","reply":"Merge duplicate rows in the cart"}]}]}\n'
    "```\n"
    "When the user asks for a card (a status, a comparison, an audit, a plan or a small table), write that block in this "
    "reply. Never say you can't make a card, and never answer with offer_choices or a checklist instead. offer_choices "
    "is something else: buttons for a question you are asking that has a few short answers. A card's own choices block "
    "may offer next requests; then do not also call offer_choices in that reply.\n"
)
