"""Text helpers shared by modules."""

from __future__ import annotations

import re

# A word is a run of letters and digits. Indic scripts (Devanagari to Malayalam,
# U+0900-U+0DFF) also need their vowel signs and viramas, which are combining marks
# rather than letters: with a plain [^\W_]+, "फीस" splits into "फ" and "स".
WORD_RE = re.compile(r"(?:[^\W_]|[\u0900-\u0DFF])+")
