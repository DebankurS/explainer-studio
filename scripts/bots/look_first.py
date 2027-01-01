import html
import re

CODE_BLOCK = re.compile(r"[\s>]*(?:[-*+]\s+|\d+[.)]\s+)?(`{3,}|~{3,})(.*)", re.DOTALL)
INDENTED = re.compile(r"(?:> ?)*(?: {4}| {0,3}\t)(?!\s*(?:[-*+]|\d+[.)])\s)")
HIDING = re.compile(r"<[^>]*>|[*_~\\]")
PROGRAMS = (
    "apt|apt-get|awk|bash|brew|bun|bunx|bzip2|cargo|chmod|chown|claude|cmd|codex|conda|cp|crontab|curl|dd|deno|docker|ftp|gem|gh|git|"
    "iex|irm|iwr|kubectl|launchctl|ln|mkfs|mv|nc|ncat|netcat|node|npm|npx|osascript|perl|php|pip3?|pipx|pnpm|podman|"
    r"powershell|pwsh|python[\d.]*|rm|rsync|ruby|scp|sed|sftp|sh|ssh|sudo|systemctl|tar|tee|uv|uvx|wget|xargs|yarn|zsh"
)
ADDRESSES = (
    re.compile(r"(?:[\w+.-]+:)?//[^\s<>\"'`)\]]+|(?:mailto|javascript|data|file|tel|ssh):[^\s<>\"'`)\]]+", re.IGNORECASE),
    re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)*(?::[^\s`)]*)?"),
    re.compile(r"(?<![\w./-])(?:\d{1,3}\.){3}\d{1,3}[^\s`)]*|\blocalhost\b[^\s`)]*", re.IGNORECASE),
    re.compile(r"\]\s*\(\s*([^\s)]*)"),
    re.compile(r"\]\s*\[([^\]]*)\]"),
    re.compile(r"^\s*(?:> ?)*\[[^\]]+\]:\s*(\S+)"),
    re.compile(r"<\s*[a-z/!][^>]*", re.IGNORECASE),
)
DOMAIN = re.compile(r"(?<![\w./-])[\w-]+(?:\.[\w-]+)*\.[^\W\d_]{2,}(?![\w-])[^\s`)]*")
WITH_PATH = re.compile(r"(?<![\w./-])[\w-]+(?:\.[\w-]+)*\.[^\W\d_]{2,}(?::\d+)?/[^\s`)]*")
ALSO_WORDS = "eval|explainer|export|make|open|source"
OUR_FILE = re.compile(r"(?:[\w-]+/)*[\w.-]+\.(?:csv|html|json|md|py|toml|tsx?|txt|ya?ml)", re.ASCII)
COMMANDS = (
    re.compile(rf"(?<![\w./-])(?:{PROGRAMS})(?![\w/-]|\.\w).*", re.IGNORECASE),
    re.compile(r"(?<![^\s`\"'(])/[a-z][\w:-]*(?![\w/]).*", re.IGNORECASE),
    re.compile(r"\$[({\w][^\s`]*|&&.*|\|\|.*"),
)
IN_PROPOSAL = (
    *ADDRESSES,
    DOMAIN,
    *COMMANDS,
    re.compile(rf"(?<![\w./-])(?:{ALSO_WORDS})(?![\w/-]|\.\w).*", re.IGNORECASE),
    re.compile(r"(?<!\w)--?[A-Za-z][\w-]*(?:=\S*)?"),
    re.compile(r"(?<![\w-])\w+=\S+"),
    re.compile(r"(?<![\w./-])[\w.@~-]*/[\w./@~-]+"),
)
IN_REASON = (*ADDRESSES, WITH_PATH, *COMMANDS)


def code_lines(lines):
    found, fence = set(), None
    for number, line in enumerate(lines, 1):
        mark = CODE_BLOCK.fullmatch(line)
        if fence:
            found.add(number)
            if mark and mark[1].startswith(fence) and not mark[2].strip():
                fence = None
        elif mark and not (mark[1][0] == "`" and "`" in mark[2]):
            found.add(number)
            fence = mark[1]
    return found


def code_spans(text):
    return {part.strip() for part in re.split("`+", text)[1::2]}


def our_files(paths):
    names = {name for path in paths for name in (path, path.rsplit("/", 1)[-1]) if OUR_FILE.fullmatch(name)}
    return names | {HIDING.sub("", name) for name in names}


def find_all(patterns, text):
    shown = html.unescape(text)
    return {found for form in (text, shown, HIDING.sub("", shown)) for pattern in patterns for found in pattern.findall(form)}


def needs_a_look(old, new, why, files=(), in_code=False):
    if new.strip() and (in_code or INDENTED.match(old) or INDENTED.match(new)):
        return True
    added = code_spans(new) - code_spans(old) | find_all(IN_PROPOSAL, new) - find_all(IN_PROPOSAL, old)
    added |= find_all(IN_REASON, why) - find_all(IN_REASON, old)
    return any(found.rstrip(".,;:)") not in files for found in added)
