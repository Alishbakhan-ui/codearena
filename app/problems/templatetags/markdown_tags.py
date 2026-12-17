from django import template

from problems.rendering import render_markdown

register = template.Library()


@register.filter(name="markdown")
def markdown_filter(text):
    """Usage in a template: {% load markdown_tags %} {{ problem.statement|markdown }}"""
    return render_markdown(text)
