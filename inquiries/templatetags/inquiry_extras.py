from django import template

register = template.Library()


@register.filter
def visit_ordinal(value):
    """Format an integer visit number as '1st Visit', '2nd Visit', etc."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        return f"{value} Visit"
    if 10 <= n % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix} Visit"
