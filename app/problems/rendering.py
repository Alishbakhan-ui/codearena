"""Turn Markdown written by teachers into safe HTML."""
import markdown as markdown_lib
import nh3
from django.utils.safestring import mark_safe


def render_markdown(text):
    """
    1. markdown turns the text into HTML (with code blocks and tables).
    2. nh3 removes anything dangerous: <script>, onclick=..., javascript:
       links and every tag that is not on its safe list.
    Only after step 2 do we mark the HTML as safe for the template.
    """
    html = markdown_lib.markdown(text or "", extensions=["fenced_code", "tables", "sane_lists"])
    return mark_safe(nh3.clean(html))
