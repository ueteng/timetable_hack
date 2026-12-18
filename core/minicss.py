"""A small built-in replacement for the Tailwind CSS CDN, so the interactive HTML timetable
works offline and has no outside dependency. It writes CSS only for the utility classes the
page uses (collected from the page itself)."""
import re

COLORS = {
    "slate": {"100": "#f1f5f9", "300": "#cbd5e1", "400": "#94a3b8", "600": "#475569", "700": "#334155",
              "800": "#1e293b", "900": "#0f172a"},
    "indigo": {"300": "#a5b4fc", "500": "#6366f1", "600": "#4f46e5"},
    "emerald": {"500": "#10b981", "600": "#059669"},
}
FIXED = {
    "flex": "display:flex", "grid": "display:grid", "hidden": "display:none", "inline-block": "display:inline-block",
    "flex-col": "flex-direction:column", "flex-row": "flex-direction:row", "flex-wrap": "flex-wrap:wrap",
    "flex-1": "flex:1 1 0%", "grid-cols-2": "grid-template-columns:repeat(2,minmax(0,1fr))",
    "items-center": "align-items:center", "justify-between": "justify-content:space-between",
    "justify-center": "justify-content:center", "align-middle": "vertical-align:middle",
    "overflow-auto": "overflow:auto", "overflow-hidden": "overflow:hidden", "overflow-y-auto": "overflow-y:auto",
    "w-full": "width:100%", "h-full": "height:100%", "min-h-screen": "min-height:100vh", "min-w-full": "min-width:100%",
    "text-xs": "font-size:.75rem;line-height:1rem", "text-sm": "font-size:.875rem;line-height:1.25rem",
    "text-lg": "font-size:1.125rem;line-height:1.75rem", "text-xl": "font-size:1.25rem;line-height:1.75rem",
    "text-center": "text-align:center", "text-left": "text-align:left",
    "font-normal": "font-weight:400", "font-medium": "font-weight:500", "font-semibold": "font-weight:600",
    "font-bold": "font-weight:700", "uppercase": "text-transform:uppercase",
    "tracking-tight": "letter-spacing:-.025em", "tracking-wide": "letter-spacing:.025em",
    "tracking-wider": "letter-spacing:.05em", "leading-tight": "line-height:1.25",
    "truncate": "overflow:hidden;text-overflow:ellipsis;white-space:nowrap",
    "rounded": "border-radius:.25rem", "rounded-lg": "border-radius:.5rem", "rounded-xl": "border-radius:.75rem",
    "rounded-full": "border-radius:9999px", "border": "border-width:1px", "border-b": "border-bottom-width:1px",
    "border-r": "border-right-width:1px", "border-b-2": "border-bottom-width:2px", "border-collapse": "border-collapse:collapse",
    "border-transparent": "border-color:transparent", "text-white": "color:#fff",
    "shadow-sm": "box-shadow:0 1px 2px 0 rgba(0,0,0,.05)",
    "shadow-md": "box-shadow:0 4px 6px -1px rgba(0,0,0,.1),0 2px 4px -2px rgba(0,0,0,.1)",
    "shadow-xl": "box-shadow:0 20px 25px -5px rgba(0,0,0,.1),0 8px 10px -6px rgba(0,0,0,.1)",
    "opacity-80": "opacity:.8", "cursor-pointer": "cursor:pointer",
    "transition": "transition:color .15s,background-color .15s,border-color .15s,opacity .15s,box-shadow .15s",
    "duration-150": "transition-duration:.15s", "w-32": "width:8rem", "w-80": "width:20rem",
}
SPACING = {"p": ["padding"], "px": ["padding-left", "padding-right"], "py": ["padding-top", "padding-bottom"],
           "pb": ["padding-bottom"], "mb": ["margin-bottom"], "mt": ["margin-top"], "gap": ["gap"]}
PREFLIGHT = """*,::before,::after{box-sizing:border-box;border-width:0;border-style:solid;border-color:#e5e7eb}
html{line-height:1.5;-webkit-text-size-adjust:100%}
body{margin:0;font-family:system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif}
h1,h2,h3,h4,p{margin:0;font-size:inherit;font-weight:inherit}
button,input{font:inherit;color:inherit;margin:0}
button{background:transparent;cursor:pointer;padding:0}
table{border-collapse:collapse;text-indent:0;border-color:inherit}
"""


def _hex_rgba(h, alpha):
    h = h.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{alpha})"


def _color(name):
    """'slate-800/50' -> css colour."""
    base, _, alpha = name.partition("/")
    if base == "white":
        val = "#ffffff"
    else:
        fam, _, shade = base.rpartition("-")
        val = COLORS.get(fam, {}).get(shade)
        if val is None:
            return None
    return _hex_rgba(val, int(alpha) / 100) if alpha else val


def _decl(token):
    if token in FIXED:
        return FIXED[token]
    m = re.fullmatch(r"(p|px|py|pb|mb|mt|gap)-([\d.]+)", token)
    if m:
        v = f"{float(m.group(2)) * 0.25:g}rem"
        return ";".join(f"{p}:{v}" for p in SPACING[m.group(1)])
    m = re.fullmatch(r"text-\[(\d+)px\]", token)
    if m:
        return f"font-size:{m.group(1)}px"
    m = re.fullmatch(r"max-h-\[(\d+)px\]", token)
    if m:
        return f"max-height:{m.group(1)}px"
    for prefix, prop in (("bg-", "background-color"), ("text-", "color"), ("border-", "border-color")):
        if token.startswith(prefix):
            c = _color(token[len(prefix):])
            if c:
                return f"{prop}:{c}"
    return None


def _esc(token):
    return re.sub(r"([:/.\[\]])", r"\\\1", token)


def css_for(html_text):
    """CSS for every utility class used in the page."""
    tokens = set()
    for m in re.finditer(r"""class(?:Name)?\s*=\s*\\?["']([^"']+)["']""", html_text):
        tokens.update(m.group(1).split())
    for m in re.finditer(r"classList\.(?:add|remove|toggle)\(([^)]*)\)", html_text):
        tokens.update(re.findall(r"['\"]([^'\"]+)['\"]", m.group(1)))
    rules, media = [PREFLIGHT], {"sm": [], "lg": []}
    for t in sorted(tokens):
        variant, _, base = t.rpartition(":")
        if t == "divide-y":
            rules.append(".divide-y>:not(:first-child){border-top-width:1px}")
            continue
        if base.startswith("divide-"):
            c = _color(base[len("divide-"):])
            if c:
                rules.append(f".{_esc(t)}>:not(:first-child){{border-color:{c}}}")
            continue
        d = _decl(base)
        if not d:
            continue
        if variant == "hover":
            rules.append(f".{_esc(t)}:hover{{{d}}}")
        elif variant == "focus":
            continue
        elif variant in media:
            media[variant].append(f".{_esc(t)}{{{d}}}")
        elif not variant:
            rules.append(f".{_esc(t)}{{{d}}}")
    out = "\n".join(rules)
    if media["sm"]:
        out += "\n@media (min-width:640px){" + "".join(media["sm"]) + "}"
    if media["lg"]:
        out += "\n@media (min-width:768px){" + "".join(media["lg"]) + "}"   # lg from 768px: filters beside the grid in the app
    return out
