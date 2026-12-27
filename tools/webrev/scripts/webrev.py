#!/usr/bin/env python3
"""Review a markdown, text or HTML file in a herdr-app HTML overlay and print the annotations.

Usage:
    webrev.py review FILE [--output PATH] [--title T] [--size N | --fit] [--notes NOTES] [--render]
                                                                open the page, wait, print annotations;
                                                                with --notes the agent's notes are pinned to the
                                                                document and the result is a JSON object;
                                                                --render shows an .html or .htm file as it looks
    webrev.py result PAGE_ID                                    read the outcome of an earlier page
    webrev.py wait PAGE_ID                                      wait again on a page whose waiter was killed
    webrev.py render FILE OUT [--notes NOTES] [--render]        write the page without opening it
    webrev.py claude-hook                                       Claude Code SessionStart hook: tell a resumed session
                                                                about the pages it was waiting on

Exit codes: 0 submitted (stdout holds annotations, empty when none; with --notes a JSON object whose lists are
empty when none), 2 dismissed, 1 error or pending. claude-hook exits 2 when it has pages to report. In a Codex
session review and wait exit 3 once the page is open: Codex starts no turn when a background command ends, so a
detached process waits and queues a message for the thread.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import fcntl
import hashlib
import html
import json
import math
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from bisect import bisect_right
from dataclasses import asdict, dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, NoReturn
from urllib.parse import unquote

ASSETS = Path(__file__).resolve().parent.parent / "assets"
MARKDOWN_IT = ASSETS / "markdown-it-14.1.0.min.js"
HIGHLIGHT = ASSETS / "highlight-11.11.1.min.js"
TEMPLATE = ASSETS / "page.html"
RENDER_TEMPLATE = ASSETS / "render.html"
STYLESHEET = ASSETS / "webrev.css"
SHARED = ASSETS / "shared.js"
MARKDOWN_EXT = {".md", ".markdown", ".mdx"}
HTML_EXT = {".html", ".htm"}
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
LINK_HINTS = {"preconnect", "dns-prefetch", "prefetch", "preload", "modulepreload", "prerender"}
COMMENT_END = re.compile(r"--!?\s*>")
HINT_TAG = re.compile(r"<(link|meta|base|model|iframe)(?=[\t\n\f\r />])", re.IGNORECASE)
HINT_PASSES = 5
HINT_SCAN_BUDGET = 4
LOSSY_REMOVAL = ("removing a tag that would load past the preview's CSP would drop other parts of the page; "
                 "review it without --render")
CSP_META = ('<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; '
            'img-src data:; font-src data:">')
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
# where a markdown link or its [id]: definition points, in <> or with one level of parentheses
LINK_REF = re.compile(r"(?:\]\(|^ {0,3}\[[^\]\n]+\]:)\s*(?:<([^<>\n]+)>|((?:[^()\s]|\([^()\s]*\))+))", re.MULTILINE)
MD_ESCAPE = re.compile(r"\\([!-/:-@\[-`{-~])")
STYLES = ("", "terminal")
NOTE_KINDS = ("question", "remark", "change")
NOTE_KEYS = {"kind", "text", "lines", "options", "multi"}
NOTE_LINES = re.compile(r"(\d+)(?:-(\d+))?")
PANES = ("left", "right", "scratch")
POLL_SECONDS = 1.0
# how long an active mark must stand still before it is replaced; a completed one is replaced at once
MARK_STILL_SECONDS = 30.0
# one record per page being waited on, so `wait` and the resume hook can pick up a page whose waiter was killed
STATE_DIR = (Path.home() / "Library" / "Application Support" if sys.platform == "darwin"
             else Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")) / "herdr-webrev"
RECORD_MAX_AGE_SECONDS = 14 * 86400
# herdr-html's error for a page it has no outcome for, as after a restart
UNKNOWN_PAGE = "no such page"
WAITING_ELSEWHERE = 3
# pauses before each try at queueing a message for a Codex thread
CODEX_QUEUE_DELAYS = (0, 5, 30)
# short-draft geometry in points (--fit), measured at agterm's default HTML zoom of 1.0 and rounded up to fit both
# looks: the width follows the longest line, since nothing enforces a wrap column on a draft;
# the base height carries one spare row, since the page can wrap a line the column estimate says fits
FIT_MIN_COLUMNS = 60
FIT_MAX_COLUMNS = 100
FIT_BASE_WIDTH = 170
FIT_COLUMN_WIDTH = 8.4
FIT_BASE_HEIGHT = 132
FIT_ROW_HEIGHT = 18.9
# agent cards under --fit, an upper bound over cards measured in a browser at 60 columns; card text wraps at ~80%
# of the draft's columns
FIT_CARD_HEIGHT = 60
FIT_CARD_ROW_HEIGHT = 20
FIT_OPTION_HEIGHT = 28
FIT_MULTI_HEIGHT = 56
# the refusal's wording after this prefix differs between agterm releases
POINTS_REFUSED = "--width/--height are not supported for an overlay"


@dataclass
class AgentNote:
    id: str
    kind: str
    text: str
    # [first, last] source line, [] for a file-level note
    lines: list[int]
    options: list[dict] = field(default_factory=list)
    multi: bool = False


@dataclass
class PageData:
    path: str
    kind: str
    source: str
    nonce: str
    sidebar_shift: float = 0.0
    title: str = ""
    style: str = ""
    agent_notes: list[AgentNote] = field(default_factory=list)
    pictures: dict[str, str] = field(default_factory=dict)


@dataclass
class Anchor:
    ls: int
    # the line the start tag text ends on, for a start tag spanning lines
    te: int
    # the end tag's line and the anchor count at that point, only for an element an end tag names
    ce: int | None = None
    hi: int | None = None


@dataclass
class RenderPageData:
    path: str
    stamped: str
    anchors: list[Anchor]
    nonce: str
    sidebar_shift: float = 0.0
    title: str = ""
    style: str = ""
    agent_notes: list[AgentNote] = field(default_factory=list)
    pictures: dict[str, str] = field(default_factory=dict)


@dataclass
class ReviewOptions:
    output: Path | None = None
    title: str = ""
    size: int = 95
    fit: bool = False
    notes: Path | None = None
    render: bool = False


@dataclass(frozen=True)
class PageRecord:
    file: str
    page_file: str
    output: str
    claude_session: str


def display_path(path: Path) -> str:
    """Return the path as annotations name it: relative to cwd when inside it, absolute otherwise."""
    absolute = path.resolve()
    try:
        return str(absolute.relative_to(Path.cwd().resolve()))
    except ValueError:
        return str(absolute)


def sidebar_shift(_settings: Path | None = None) -> float:
    """herdr-app pages use the theme background directly, without agterm's sidebar tint."""
    return 0.0


def page_style() -> str:
    """Return the page look from WEBREV_STYLE: empty for the default, "terminal" for the flat revdiff-like one."""
    style = os.environ.get("WEBREV_STYLE", "")
    if style not in STYLES:
        raise ValueError(f"WEBREV_STYLE={style!r} is not supported, use terminal or leave it unset")
    return style


def fill_template(template: Path, title: str, style: str, data: object) -> str:
    libs = {}
    for name, path in (("MARKDOWN_IT", MARKDOWN_IT), ("HIGHLIGHT", HIGHLIGHT), ("SHARED", SHARED)):
        libs[name] = path.read_text(encoding="utf-8")
        if "</script" in libs[name].lower():
            raise ValueError(f"{path} contains </script and cannot be inlined")
    css = STYLESHEET.read_text(encoding="utf-8")
    if "</style" in css.lower():
        raise ValueError(f"{STYLESHEET} contains </style and cannot be inlined")
    payload = json.dumps(asdict(data))
    # json escapes nothing that ends a script element, so "<" is encoded to keep "</script>" in a document inert
    payload = payload.replace("<", "\\u003c")
    page = template.read_text(encoding="utf-8").replace("/*__WEBREV_CSS__*/", css)
    for name, lib in libs.items():
        page = page.replace(f"/*__WEBREV_{name}__*/", lib)
    page = page.replace("__WEBREV_STYLE__", html.escape(style))
    page = page.replace("__WEBREV_TITLE__", html.escape(title))
    # the title follows the assets and the document goes in last, so an asset marker in a title and any
    # placeholder in the document stay literal
    return page.replace("__WEBREV_DATA__", payload)


def build_page(data: PageData) -> str:
    """Return the self-contained review page for one document."""
    return fill_template(TEMPLATE, data.title or Path(data.path).name, data.style, data)


def doc_kind(file: Path) -> str:
    return "markdown" if file.suffix.lower() in MARKDOWN_EXT else "text"


class PageParser(HTMLParser):
    """PageParser holds the tokenizer settings the stamper and the check of its removals share."""

    # older parsers end raw text at script and style only, and would stamp tags a browser shows as text
    CDATA_CONTENT_ELEMENTS = ("script", "style", "textarea", "title", "xmp", "iframe", "noembed", "noframes")

    def __init__(self, source: str) -> None:
        # a malformed character reference stops a parser that reports references apart from text
        super().__init__(convert_charrefs=True)
        self.source = source
        self.starts = [0]
        for line in source.split("\n"):
            self.starts.append(self.starts[-1] + len(line) + 1)

    def position(self) -> int:
        line, col = self.getpos()
        return self.starts[line - 1] + col

    def parse_marked_section(self, i: int, report: int = 1) -> int:
        # an unknown section raises on Python 3.9, where a browser reads a bogus comment
        if self.rawdata.startswith("<![CDATA[", i):
            return super().parse_marked_section(i, report)
        return self.parse_bogus_comment(i)


class PageTags(PageParser):
    """PageTags collects the offset and name of every start tag, end tag and comment end."""

    def __init__(self, source: str) -> None:
        super().__init__(source)
        self.tags: set[tuple[int, str]] = set()
        self.feed(source)
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.add((self.position(), tag))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.add((self.position(), tag))

    def handle_endtag(self, tag: str) -> None:
        self.tags.add((self.position(), "/" + tag))

    def handle_comment(self, data: str) -> None:
        # a comment the page leaves open is reported too, some parsers dropping a trailing -- from its text
        end = self.position() + len("<!--") + len(data)
        if self.source.startswith("<!--", self.position()) and COMMENT_END.match(self.source, end):
            self.tags.add((end, "-->"))


class HtmlAnchors(PageParser):
    """HtmlAnchors stamps every start tag of an html document with a webrev anchor and records its source lines.

    The end line it records is only a candidate: the page keeps it when the browser's own tree agrees.
    """

    def __init__(self, source: str, nonce: str) -> None:
        super().__init__(self.neutralize(source))
        self.nonce = nonce
        # each edit is (offset, text inserted there)
        self.edits: list[tuple[int, str]] = []
        self.anchors: list[Anchor] = []
        self.open: list[tuple[str, int | None]] = []
        # how many of each tag are on the open stack, so an end tag with none open costs no scan
        self.open_count: dict[str, int] = {}
        self.csp_at: int | None = None

    def stamp(self) -> tuple[str, list[Anchor]]:
        """Return the stamped document with its CSP, and the anchors in source order."""
        self.feed(self.source)
        self.close()
        csp_at = self.csp_at if self.csp_at is not None else (1 if self.source.startswith("\ufeff") else 0)
        self.edits.append((csp_at, CSP_META))
        parts, prev = [], 0
        for at, text in sorted(self.edits):
            parts += [self.source[prev:at], text]
            prev = at
        parts.append(self.source[prev:])
        # srcdoc is parsed from a string, where a byte order mark is a character that starts the body
        out = "".join(parts).removeprefix("\ufeff")
        # an anchor's quote can end an attribute value where HTMLParser saw a tag inside it, turning the rest of
        # that value into live attributes; only a crafted page gets here, so it is refused rather than repaired
        if self.remove_hints(out) != out:
            raise ValueError("the page hides a tag that would load past the preview's CSP once stamped")
        return out, self.anchors

    def neutralize(self, source: str) -> str:
        """Remove every tag that could load or navigate past the CSP, keeping its newlines.

        A removal joins the text around it, which can form a new tag, so the scan repeats; a page that
        still forms one after a few passes is refused, since each pass costs a scan of the whole page.
        """
        for _ in range(HINT_PASSES):
            out = self.remove_hints(source)
            if out == source:
                return source
            source = out
        raise ValueError("the page nests tags that would load past the preview's CSP too deep to remove")

    def remove_hints(self, source: str) -> str:
        """Remove, in one pass, every tag that could load or navigate past the CSP, keeping its newlines.

        Any opening of such a tag counts, wherever it sits: HTMLParser reads CDATA, svg style and title
        and script double escapes differently from a browser. An opening inside another tag is still
        checked, since the outer one may be a comment to the browser, so overlapping unclosed openings
        could make a pass quadratic; past a scan budget of a few page lengths the page is refused.
        A frame keeps its bare tag, since without one its fallback text would become markup.
        A removal that takes another tag with it, as from script text, would drop the page after it, so
        the page is refused.
        """
        parts, prev, budget = [], 0, HINT_SCAN_BUDGET * len(source) + 65536
        # where each kept run starts, in the result and in source
        size, kept, runs = 0, [0], [0]
        removed: set[int] = set()
        for m in HINT_TAG.finditer(source):
            if m.start() < prev:
                continue
            end, attrs = self.tag_attrs(source, m.end())
            budget -= (end or len(source)) - m.end()
            if budget < 0:
                raise ValueError("the page holds too many unclosed tag openings to check for loads past "
                                 "the preview's CSP")
            if end is None or not self.neutralized(m.group(1).lower(), attrs):
                continue
            # only a browser reads such a closer in svg and script text, so check_kept would miss its loss
            if source.endswith(("-->", "--!>", "]]>"), m.start(), end):
                raise ValueError(LOSSY_REMOVAL)
            lines = "\n" * source.count("\n", m.start(), end)
            left = f"<iframe{lines}>" if m.group(1).lower() == "iframe" else lines
            parts += [source[prev:m.start()], left]
            size += m.start() - prev + len(left)
            prev = end
            kept.append(size)
            runs.append(end)
            removed.add(m.start())
        parts.append(source[prev:])
        out = "".join(parts)
        if removed:
            self.check_kept(source, out, removed, kept, runs)
        return out

    @staticmethod
    def check_kept(source: str, out: str, removed: set[int], kept: list[int], runs: list[int]) -> None:
        """Refuse a result that lost a tag other than the removed ones, since the page after it goes too.

        Tags match by their offset in source, so one a removal forms never stands in for one it took.
        """
        after = set()
        for at, name in PageTags(out).tags:
            i = bisect_right(kept, at) - 1
            after.add((runs[i] + at - kept[i], name))
        # a < in a name is an opening spliced into another, which a removal is meant to break up
        if any(at not in removed and "<" not in name for at, name in PageTags(source).tags - after):
            raise ValueError(LOSSY_REMOVAL)

    @staticmethod
    def tag_attrs(source: str, i: int) -> tuple[int | None, list[tuple[str, str]]]:
        """Read a start tag's attributes from i, just past its name, as the HTML tokenizer does.

        Returns the offset past the closing > and the attributes in order; the offset is None for a tag
        cut off by the end of the source, which a browser drops.
        """
        ws, n, attrs = "\t\n\f\r ", len(source), []
        while i < n:
            if source[i] in ws or source[i] == "/":
                i += 1
                continue
            if source[i] == ">":
                return i + 1, attrs
            # the first character always belongs to the name, even an = or a quote
            j = i + 1
            while j < n and source[j] not in ws + "/>=":
                j += 1
            name, i = source[i:j].lower(), j
            while i < n and source[i] in ws:
                i += 1
            if i >= n or source[i] != "=":
                attrs.append((name, ""))
                continue
            i += 1
            while i < n and source[i] in ws:
                i += 1
            if i < n and source[i] in "\"'":
                close = source.find(source[i], i + 1)
                if close < 0:
                    return None, attrs
                value, i = source[i + 1:close], close + 1
            else:
                j = i
                while j < n and source[j] not in ws + ">":
                    j += 1
                value, i = source[i:j], j
            attrs.append((name, html.unescape(value)))
        return None, attrs

    @staticmethod
    def neutralized(tag: str, attrs: list[tuple[str, str]]) -> bool:
        """Report a tag that could load or navigate past the CSP, a frame whose escaped document can hold one included."""
        first: dict[str, str] = {}
        # the browser keeps the first of duplicated attributes
        for name, value in attrs:
            first.setdefault(name, value.lower())
        if tag in {"base", "model"}:
            return True
        if tag == "iframe":
            return "srcdoc" in first
        if tag == "meta":
            return first.get("http-equiv", "").strip() == "refresh"
        return tag == "link" and bool(LINK_HINTS & set(first.get("rel", "").split()))

    def handle_decl(self, decl: str) -> None:
        # a policy the parser meets after text or a tag lands in the body, where the browser ignores it
        at = self.position()
        if decl.lower().startswith("doctype") and self.csp_at is None and self.leading(at):
            self.csp_at = self.source.index(">", at) + 1

    def leading(self, end: int) -> bool:
        """Report whether only a BOM, whitespace and comments come before end, each comment closed at its first end."""
        i = 1 if self.source.startswith("\ufeff") else 0
        while i < end:
            if self.source[i] in "\t\n\f\r ":
                i += 1
                continue
            if not self.source.startswith("<!--", i):
                return False
            abrupt = next((c for c in ("<!-->", "<!--->") if self.source.startswith(c, i)), None)
            if abrupt:
                i += len(abrupt)
                continue
            closes = [(j, len(t)) for t in ("-->", "--!>") if (j := self.source.find(t, i + 4)) >= 0]
            if not closes:
                return False
            j, n = min(closes)
            i = j + n
        return i == end

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        anchor = self.start(tag)
        if tag not in VOID_TAGS:
            self.open.append((tag, anchor))
            self.open_count[tag] = self.open_count.get(tag, 0) + 1

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # the default calls handle_endtag, so <div/> would close an open div the browser keeps open
        self.start(tag)

    def start(self, tag: str) -> int | None:
        """Stamp one start tag and return its anchor's index, None for a template and what it holds."""
        # a browser keeps a template's content out of the page's tree
        if tag == "template" or self.open_count.get("template"):
            return None
        text, line = self.get_starttag_text() or "", self.getpos()[0]
        self.edits.append((self.position() + 1 + len(tag), f' data-webrev-a="{len(self.anchors)}"'))
        self.anchors.append(Anchor(line, line + text.count("\n")))
        return len(self.anchors) - 1

    def handle_endtag(self, tag: str) -> None:
        if not self.open_count.get(tag):
            return
        while self.open:
            # an end tag inside a template closes nothing outside it
            if tag != "template" and self.open[-1][0] == "template":
                return
            name, i = self.open.pop()
            self.open_count[name] -= 1
            if name != tag:
                continue
            if i is not None:
                at = self.position()
                end = self.source.index(">", at) + 1
                self.anchors[i].ce = self.getpos()[0] + self.source.count("\n", at, end)
                self.anchors[i].hi = len(self.anchors)
                self.edits.append((end, f"<!--webrev-{self.nonce}-e{i}-->"))
            return


def parse_note(nid: str, item: object, count: int) -> AgentNote:
    """Validate one notes-file item against a document of count lines; errors are ValueError naming nid."""
    def bad(msg: str) -> ValueError:
        return ValueError(f"{nid}: {msg}")
    if not isinstance(item, dict):
        raise bad("must be an object")
    if extra := sorted(set(item) - NOTE_KEYS):
        raise bad(f"unknown key {extra[0]}")
    for key in ("kind", "text", "lines"):
        if key not in item:
            raise bad(f"missing {key}")
    kind, text, lines = item["kind"], item["text"], item["lines"]
    if kind not in NOTE_KINDS:
        raise bad("kind must be question, remark or change")
    if not isinstance(text, str) or not text.strip():
        raise bad("text must be a non-blank string")
    span: list[int] = []
    if lines is not None:
        m = NOTE_LINES.fullmatch(lines) if isinstance(lines, str) else None
        if not m:
            raise bad('lines must be "N", "N-M" or null')
        first, last = int(m.group(1)), int(m.group(2) or m.group(1))
        if not 1 <= first <= last <= count:
            raise bad(f"lines {lines} is outside 1..{count}")
        span = [first, last]
    options: list[dict] = []
    if "options" in item:
        if kind != "question":
            raise bad("options need kind question")
        if not isinstance(item["options"], list) or not item["options"]:
            raise bad("options must be a non-empty array")
        for opt in item["options"]:
            if not isinstance(opt, dict):
                raise bad("each option must be an object")
            if extra := sorted(set(opt) - {"label", "description", "recommended", "checked"}):
                raise bad(f"unknown option key {extra[0]}")
            label, desc = opt.get("label"), opt.get("description", "")
            if not isinstance(label, str) or not label.strip():
                raise bad("option label must be a non-blank string")
            if not isinstance(desc, str):
                raise bad("option description must be a string")
            if any(o["label"] == label for o in options):
                raise bad(f"duplicate option label {label}")
            rec = opt.get("recommended", False)
            if not isinstance(rec, bool):
                raise bad("option recommended must be true or false")
            if rec and any(o.get("recommended") for o in options):
                raise bad("only one option can be recommended")
            checked = opt.get("checked", False)
            if not isinstance(checked, bool):
                raise bad("option checked must be true or false")
            options.append({"label": label, "description": desc, **({"recommended": True} if rec else {}),
                            **({"checked": True} if checked else {})})
    multi = item.get("multi", False)
    if "multi" in item and not options:
        raise bad("multi needs options")
    if not isinstance(multi, bool):
        raise bad("multi must be true or false")
    if not multi and any(o.get("checked") for o in options):
        raise bad("checked needs multi")
    return AgentNote(nid, kind, text, span, options, multi)


def load_notes(path: Path, source: str) -> list[AgentNote]:
    """Read and validate the agent's notes file for a document; ids follow the array order."""
    try:
        items = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ValueError(f"notes {path}: {e}") from e
    if not isinstance(items, list) or not items:
        raise ValueError(f"notes {path}: must be a non-empty JSON array")
    count = len(fit_lines(source)) if source else 0
    try:
        return [parse_note(f"A{i + 1}", item, count) for i, item in enumerate(items)]
    except ValueError as e:
        raise ValueError(f"notes {path}: {e}") from e


def picture_data(ref: str, base: Path) -> str | None:
    path = base / ref
    mime = IMAGE_TYPES.get(path.suffix.lower())
    if ":" in ref or not mime or not path.is_file():
        return None
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}"


def note_pictures(notes: list[AgentNote], base: Path) -> dict[str, str]:
    texts = [t for n in notes for t in (n.text, *(s for o in n.options for s in (o["label"], o["description"])))]
    refs = dict.fromkeys(MD_ESCAPE.sub(r"\1", m[1] or m[2]) for t in texts for m in LINK_REF.finditer(t))
    # the page looks up the undecoded path even when the file lookup needs the decoded one
    return {ref: link for ref in refs if (link := picture_data(ref, base) or picture_data(unquote(ref), base))}


def review_key(file: Path, source: str, notes: Path | None) -> str:
    """Return what the page saves its notes under: the same review opened again, as after a restart of the app,
    finds them, and a changed document starts clean, since its lines moved."""
    parts = [str(file.resolve()), source, notes.read_text(encoding="utf-8") if notes else ""]
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:32]


def render(file: Path, out: Path, title: str = "", notes: Path | None = None) -> None:
    """Write the review page for file to out."""
    source = file.read_text(encoding="utf-8")
    agent_notes = load_notes(notes, source) if notes else []
    kind = doc_kind(file)
    data = PageData(display_path(file), kind, source, review_key(file, source, notes), sidebar_shift(), title, page_style(),
                    agent_notes, note_pictures(agent_notes, file.parent))
    out.write_text(build_page(data), encoding="utf-8")


def render_html(file: Path, out: Path, title: str = "", notes: Path | None = None) -> None:
    """Write the rendered-html review page for file to out."""
    if file.suffix.lower() not in HTML_EXT:
        raise ValueError(f"--render takes an .html or .htm file, not {file.name}")
    source = file.read_text(encoding="utf-8")
    agent_notes = load_notes(notes, source) if notes else []
    nonce = review_key(file, source, notes)
    stamped, anchors = HtmlAnchors(source, nonce).stamp()
    data = RenderPageData(display_path(file), stamped, anchors, nonce, sidebar_shift(), title,
                          page_style(), agent_notes, note_pictures(agent_notes, file.parent))
    out.write_text(fill_template(RENDER_TEMPLATE, title or file.name, data.style, data), encoding="utf-8")


def fit_lines(source: str) -> list[str]:
    """Return the draft's lines as rendered: tabs expanded to the page's default stops of eight."""
    text = source.replace("\r\n", "\n").expandtabs(8)
    return text.removesuffix("\n").split("\n")


def fit_columns(source: str) -> int:
    """Return the text columns a short draft gets: its longest line within 60..100."""
    longest = max(len(line) for line in fit_lines(source))
    return min(FIT_MAX_COLUMNS, max(FIT_MIN_COLUMNS, longest))


def fit_rows(source: str, columns: int) -> int:
    """Count the rows a short draft renders at columns: one per line, a longer line wrapping onto more."""
    return sum(max(1, math.ceil(len(line) / columns)) for line in fit_lines(source))


def fit_cards(cards: list[dict], columns: int) -> int:
    """Estimate the points the agent's cards add to a short draft at columns."""
    wrap = max(1, int(columns * 0.8))
    total = 0
    for card in cards:
        total += FIT_CARD_HEIGHT + FIT_CARD_ROW_HEIGHT * (fit_rows(card.get("text", ""), wrap) - 1)
        for opt in card.get("options", []):
            total += FIT_OPTION_HEIGHT * fit_rows(f"{opt.get('label', '')} {opt.get('description') or ''}".strip(), wrap)
        if card.get("multi"):
            total += FIT_MULTI_HEIGHT
    return total


def fit_size(source: str, cards: list[dict] | None = None) -> tuple[int, int]:
    """Return the overlay (width, height) in points for a short draft and its agent cards; Herdr clamps each to
    the tab."""
    cols = fit_columns(source)
    width = math.ceil(FIT_BASE_WIDTH + FIT_COLUMN_WIDTH * cols)
    height = FIT_BASE_HEIGHT + FIT_ROW_HEIGHT * fit_rows(source, cols) + fit_cards(cards or [], cols)
    return width, math.ceil(height)


def herdr_html_bin() -> str:
    """Find the helper that shows the page over the tab of this terminal."""
    if env := os.environ.get("HERDR_HTML"):
        return env
    local = Path(__file__).resolve().parents[2] / "html-overlay" / "herdr-html"
    if local.is_file():
        return str(local)
    found = shutil.which("herdr-html")
    if found:
        return found
    raise ValueError("herdr-html is not found: put it on PATH or set HERDR_HTML")


def herdr_html(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([herdr_html_bin(), *args], capture_output=True, text=True, check=False)


def read_outcome(page_id: str) -> tuple[str, str]:
    """Return (state, text): submitted with the annotations, dismissed, pending, or error with its message."""
    return parse_outcome(herdr_html("state", page_id))


def parse_outcome(res: subprocess.CompletedProcess[str]) -> tuple[str, str]:
    try:
        data = json.loads(res.stdout)
    except json.JSONDecodeError as e:
        return "error", (res.stderr or res.stdout).strip() or f"could not read page state: {e}"
    outcome = data.get("outcome")
    if outcome == "pending":
        return "pending", ""
    if outcome == "submitted":
        value = data.get("value", "")
        if not isinstance(value, str):
            value = json.dumps(value, ensure_ascii=False)
        return "submitted", value
    if outcome == "dismissed":
        return "dismissed", ""
    return "error", str(data.get("error") or f"unexpected outcome: {data}")


def wait_outcome(page_id: str) -> tuple[str, str]:
    """Wait for the page to submit annotations or be dismissed. One helper waits all the time: a new process for
    each look took a fifth of a core."""
    prev = signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        return parse_outcome(herdr_html("wait", page_id))
    finally:
        signal.signal(signal.SIGTERM, prev)


def exit_for(state: str, text: str) -> int:
    """Print an outcome the way the skill reads it and return its exit code."""
    if state == "submitted":
        sys.stdout.write(text)
        return 0
    print(f"webrev: {text or state}", file=sys.stderr)
    return 2 if state == "dismissed" else 1


def write_backup(path: Path, state: str, text: str) -> None:
    """Write an outcome to the backup file: annotations as-is, otherwise a "pending <id>" or "dismissed" line.

    Annotations always start with "## " or are empty, and a --notes result is a JSON object starting with "{",
    so the forms cannot be mistaken for each other. A failure loses only the backup, so the review goes on.
    """
    body = text if state == "submitted" else f"{state} {text}".strip() + "\n"
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(body, encoding="utf-8")
        tmp.replace(path)
    except OSError as e:
        print(f"webrev: could not write {path}: {e}", file=sys.stderr)


def review(file: Path, opts: ReviewOptions) -> int:
    workdir = Path(tempfile.gettempdir()) / "webrev"
    workdir.mkdir(exist_ok=True)
    page_file = workdir / f"{uuid.uuid4().hex}.html"
    if opts.render:
        render_html(file, page_file, opts.title, opts.notes)
    else:
        render(file, page_file, opts.title, opts.notes)
    # the page is a new file each time; its saved notes belong to the reviewed one
    cmd = ["open", "--html", str(page_file), "--js", "--store", f"webrev:{file.resolve()}"]
    if opts.fit:
        cards = json.loads(opts.notes.read_text(encoding="utf-8")) if opts.notes else []
        width, height = fit_size(file.read_text(encoding="utf-8"), cards)
        cmd += ["--width", str(width), "--height", str(height)]
    else:
        cmd += ["--size-percent", str(opts.size)]
    res = herdr_html(*cmd)
    if res.returncode != 0:
        print(f"webrev: overlay open failed: {(res.stderr or res.stdout).strip()}", file=sys.stderr)
        page_file.unlink(missing_ok=True)
        return 1
    try:
        page_id = json.loads(res.stdout)["id"]
    except (json.JSONDecodeError, KeyError, TypeError) as e:
        print(f"webrev: overlay open returned an unexpected answer: {e}", file=sys.stderr)
        page_file.unlink(missing_ok=True)
        return 1
    print(f"webrev: page {page_id}", file=sys.stderr, flush=True)
    record = PageRecord(str(file.resolve()), str(page_file), str(opts.output.absolute()) if opts.output else "",
                        os.environ.get("CLAUDE_CODE_SESSION_ID", ""))
    remember_page(page_id, record)
    if opts.output:
        write_backup(opts.output, "pending", page_id)
    if thread := codex_thread():
        return detach_codex_wait(page_id, thread, record)
    return finish(page_id, record)


def record_path(page_id: str) -> Path:
    return STATE_DIR / f"{page_id}.json"


def remember_page(page_id: str, record: PageRecord) -> None:
    """Record a page being waited on; a failure loses only its recovery, so the review goes on."""
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        record_path(page_id).write_text(json.dumps(asdict(record)), encoding="utf-8")
        for old in (*STATE_DIR.glob("*.json"), *STATE_DIR.glob("*.lock")):
            # a review of the same file opened again replaces one whose waiter gave up
            replaced = old != record_path(page_id) and same_review(load_record(old), record)
            if replaced or time.time() - old.stat().st_mtime > RECORD_MAX_AGE_SECONDS:
                old.unlink(missing_ok=True)
    except OSError as e:
        print(f"webrev: could not record the page: {e}", file=sys.stderr)


def same_review(old: PageRecord | None, new: PageRecord) -> bool:
    return bool(old and new.claude_session) and (old.file, old.claude_session) == (new.file, new.claude_session)


def load_record(path: Path) -> PageRecord | None:
    try:
        return PageRecord(**json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return None


def close_page(page_id: str, record: PageRecord, state: str, text: str) -> None:
    """Save a final outcome and drop what the page needed; a failure here must not keep the caller from printing it."""
    final = state in ("submitted", "dismissed")
    # the file backs theme reloads while the page is up, so a killed waiter or a failed read leaves it
    if not final and UNKNOWN_PAGE not in text:
        return
    if final and record.output:
        write_backup(Path(record.output), state, "" if state == "dismissed" else text)
    try:
        if record.page_file:
            Path(record.page_file).unlink(missing_ok=True)
        record_path(page_id).unlink(missing_ok=True)
    except OSError as e:
        print(f"webrev: could not clean up after page {page_id}: {e}", file=sys.stderr)


def finish(page_id: str, record: PageRecord) -> int:
    """Wait for the page's outcome, save it and print it."""
    state, text = wait_outcome(page_id)
    close_page(page_id, record, state, text)
    return exit_for(state, text)


def wait_again(page_id: str) -> int:
    if read_outcome(page_id)[0] != "pending":
        return result(page_id)
    # without a record the wait still works, it only has no --output file to write
    record = load_record(record_path(page_id)) or PageRecord("", "", "", "")
    print(f"webrev: page {page_id}", file=sys.stderr, flush=True)
    if thread := codex_thread():
        return detach_codex_wait(page_id, thread, record)
    return finish(page_id, record)


def codex_thread() -> str:
    """Return the Codex thread this command runs in, empty elsewhere and in a Claude Code session."""
    return "" if os.environ.get("CLAUDE_CODE_SESSION_ID") else os.environ.get("CODEX_THREAD_ID", "")


def detach_codex_wait(page_id: str, thread: str, record: PageRecord) -> int:
    """Leave the wait to a process of its own session, which outlives this command and Codex itself."""
    with contextlib.ExitStack() as stack:
        log = subprocess.DEVNULL
        # the page is already open, so a missing log must not leave it without a waiter
        with contextlib.suppress(OSError):
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            log = stack.enter_context((STATE_DIR / "codex.log").open("a", encoding="utf-8"))
        subprocess.Popen([sys.executable, str(Path(__file__).absolute()), "codex-wait", page_id, thread, json.dumps(asdict(record))],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=log, start_new_session=True)
    print("webrev: waiting in the background; end the turn, a [webrev] message brings the outcome", file=sys.stderr)
    return WAITING_ELSEWHERE


def codex_wait(page_id: str, thread: str, record: PageRecord) -> int:
    lock = STATE_DIR / f"{page_id}.{thread}.lock"
    with contextlib.ExitStack() as stack:
        # the lock only prevents a second message to the same thread, so the wait goes on without one
        with contextlib.suppress(OSError):
            held = stack.enter_context(lock.open("a", encoding="utf-8"))
            try:
                fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                # an earlier waiter outlived the command that started it and will queue the message
                return 0
        try:
            return wait_and_wake(page_id, thread, record)
        finally:
            with contextlib.suppress(OSError):
                lock.unlink()


def wait_and_wake(page_id: str, thread: str, record: PageRecord) -> int:
    code = 1
    try:
        code = finish(page_id, record)
    finally:
        # nobody else watches the page, so a failed wait has to reach the thread too
        wake_codex(page_id, thread, codex_message(page_id, record, code))
    return code


def codex_message(page_id: str, record: PageRecord, code: int) -> str:
    """Say what happened to the page and where the answer is; the notes stay out of the message."""
    script = shlex.quote(str(Path(__file__).absolute()))
    page = f"page {page_id} ({record.file})" if record.file else f"page {page_id}"
    if code == 0:
        where = f"Read the answer in {record.output}; if that is missing or still pending, run" if record.output else "Get the answer with"
        what = f"the user submitted {page}. {where} `{script} result {page_id}`. Handle it as the webrev skill says."
    elif code == 2:
        what = f"{page} was dismissed. Stop and change nothing."
    else:
        what = (f"the wait on {page} failed. Run `{script} result {page_id}`: if the page is still pending, run "
                f"`{script} wait {page_id}`; otherwise act on what it returns.")
    return f"[webrev] Automated notice, not typed by the user: {what}"


def wake_codex(page_id: str, thread: str, message: str) -> None:
    """Queue message for the thread: an idle one starts a turn, a busy or closed one takes it later."""
    cmd = [shutil.which("codex") or "codex", "queue", "--thread", thread, "--message", message]
    for delay in CODEX_QUEUE_DELAYS:
        time.sleep(delay)
        try:
            res = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False, timeout=60)
            if res.returncode == 0:
                return
            failure = (res.stderr or res.stdout).strip()
        except (OSError, subprocess.TimeoutExpired) as e:
            failure = str(e)
        # a full disk can fail the log together with the queue
        with contextlib.suppress(OSError):
            print(f"webrev: page {page_id}: codex queue failed: {failure}", file=sys.stderr, flush=True)
    body = f"Codex could not be told about page {page_id}. Ask it to run webrev.py result {page_id}."
    if sys.platform == "darwin":
        with contextlib.suppress(OSError):
            subprocess.run(["osascript", "-e",
                            f"display notification {json.dumps(body)} with title {json.dumps('webrev')}"],
                           stdin=subprocess.DEVNULL, capture_output=True, check=False, timeout=10)


def resume_note(page_id: str, record: PageRecord) -> str:
    """Say what became of a page and what to do about it, closing it when `wait` has nothing left to do."""
    state, text = read_outcome(page_id)
    if state != "submitted":
        close_page(page_id, record, state, text)
    if state == "dismissed":
        return ("it was dismissed, by the user. Change nothing, and ask the user before opening it again.")
    if state == "error" and UNKNOWN_PAGE in text:
        return "it is gone, as after a restart. Open it again as before if the file still needs the review."
    what = {"submitted": "the user answered it", "pending": "it is still open"}.get(
        state, f"its state could not be read ({text}), so do not open it again while it may be open")
    # /resume inside a running Claude Code fires the hook too, and there the waiter can be alive
    script = shlex.quote(str(Path(__file__).absolute()))
    return (f"{what}. Unless a background task of this session still waits on it, run `{script} wait {page_id}` "
            "as a background task, as in Launch, and handle its result as the webrev skill says.")


def claude_hook() -> int:
    """Run as an asyncRewake SessionStart hook: exit 2 starts a turn with stderr as its message."""
    event = json.load(sys.stdin)
    # /clear and a compaction keep the waiters running; a `claude -p` started in the pane is not interactive
    if (event.get("source") != "resume" or os.environ.get("CLAUDE_CODE_ENTRYPOINT") != "cli"):
        return 0
    notes = []
    for path in sorted(STATE_DIR.glob("*.json")):
        record = load_record(path)
        if record and record.claude_session and record.claude_session == event.get("session_id"):
            notes.append(f"- {record.file} (page {path.stem}): {resume_note(path.stem, record)}")
    if not notes:
        return 0
    print("[webrev] This session was waiting on review pages when it stopped:", *notes, sep="\n", file=sys.stderr)
    return 2


def result(page_id: str) -> int:
    state, text = read_outcome(page_id)
    if record := load_record(record_path(page_id)):
        close_page(page_id, record, state, text)
    return exit_for(state, text)


def size_percent(value: str) -> int:
    """Parse --size within the 1..100 herdr-html accepts for --size-percent."""
    n = int(value)
    if not 1 <= n <= 100:
        raise argparse.ArgumentTypeError(f"{n} is outside 1..100")
    return n


def output_file(value: str) -> Path:
    """an empty --output names the current directory, which has no file name for the backup."""
    path = Path(value)
    # Path.is_dir raises under an unreadable parent on Python 3.9 and 3.12, and that must not stop the review
    if os.path.isdir(path):
        raise argparse.ArgumentTypeError(f"{value!r} is a directory")
    return path


class Parser(argparse.ArgumentParser):
    """Exit 1 on a usage error; callers read 2 as a review the user cancelled."""

    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        print(f"webrev: {message}", file=sys.stderr)
        sys.exit(1)


def main() -> int:
    parser = Parser(description="review a file in a herdr-app overlay")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_review = sub.add_parser("review", help="open the page and wait for annotations")
    p_review.add_argument("file", type=Path)
    p_review.add_argument("--output", type=output_file, help="file to save the outcome to, besides printing it")
    p_review.add_argument("--title", default="", help="header title instead of the file name, for generated content")
    p_review.add_argument("--size", type=size_percent, help="overlay size in percent, 1..100 (default 95)")
    p_review.add_argument("--fit", action="store_true", help="size the overlay for a short draft: as wide as its longest line within 60..100 columns, as tall as its text and agent cards")
    p_review.add_argument("--notes", type=Path, help="agent notes file (JSON) pinned to the document; the result becomes JSON")
    p_review.add_argument("--render", action="store_true", help="review an .html file as the rendered page instead of its source")
    p_result = sub.add_parser("result", help="read the outcome of an earlier page")
    p_result.add_argument("page_id")
    p_wait = sub.add_parser("wait", help="wait again on a page whose waiter was killed")
    p_wait.add_argument("page_id")
    p_codex = sub.add_parser("codex-wait", help="internal: wait on a page, then queue a message for a Codex thread")
    p_codex.add_argument("page_id")
    p_codex.add_argument("thread")
    p_codex.add_argument("record", help="the page's record as JSON")
    sub.add_parser("claude-hook", help="Claude Code SessionStart hook: tell a resumed session about its pages")
    p_render = sub.add_parser("render", help="write the page without opening it")
    p_render.add_argument("file", type=Path)
    p_render.add_argument("out", type=Path)
    p_render.add_argument("--title", default="")
    p_render.add_argument("--notes", type=Path)
    p_render.add_argument("--render", action="store_true")
    args = parser.parse_args()
    if args.cmd == "review" and args.fit and args.size is not None:
        print("webrev: --fit sizes the overlay itself and cannot be combined with --size", file=sys.stderr)
        return 1
    if args.cmd == "review" and args.fit and args.render:
        print("webrev: --fit sizes a short text draft and cannot be combined with --render", file=sys.stderr)
        return 1
    try:
        if args.cmd == "review":
            size = 95 if args.size is None else args.size
            return review(args.file, ReviewOptions(args.output, args.title, size, args.fit, args.notes, args.render))
        if args.cmd == "result":
            return result(args.page_id)
        if args.cmd == "wait":
            return wait_again(args.page_id)
        if args.cmd == "codex-wait":
            return codex_wait(args.page_id, args.thread, PageRecord(**json.loads(args.record)))
        if args.cmd == "claude-hook":
            return claude_hook()
        if args.render:
            render_html(args.file, args.out, args.title, args.notes)
            return 0
        render(args.file, args.out, args.title, args.notes)
        return 0
    except (OSError, ValueError, KeyError) as e:
        print(f"webrev: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
