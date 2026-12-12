"""Documentation provider.

Cleanly separated sources (Yelp help topics, man pages, .desktop metadata,
local markdown/text folders).  To add a new documentation source subclass
DocSource, implement topics(ctx) and open(topic), and add it to
DocsProvider(sources=[...]).
"""

from __future__ import annotations

import abc
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from ..model import HelpItem, WindowContext
from .base import HelpProvider

Opener = Callable[[List[str]], None]


def _default_opener(argv: List[str]) -> None:
    subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


@dataclass
class DocTopic:
    id: str          # unique within the source
    title: str
    description: str = ""
    open_argv: Optional[List[str]] = None  # None -> informational only
    breadcrumb: str = ""


class AppInfo:
    """What we can learn about the focused app from its .desktop file."""

    def __init__(self, desktop_id: str = "", name: str = "", comment: str = "",
                 doc_path: str = "", exe: str = "") -> None:
        self.desktop_id = desktop_id
        self.name = name
        self.comment = comment
        self.doc_path = doc_path  # X-GNOME-DocPath
        self.exe = exe

    @property
    def doc_name(self) -> str:
        """Yelp document name, e.g. 'gnome-calculator' from 'gnome-calculator/index.page'."""
        if self.doc_path:
            return self.doc_path.split("/")[0]
        return ""


def resolve_app(ctx: WindowContext) -> AppInfo:
    """Find the .desktop entry for the window (best effort, read-only)."""
    try:
        from gi.repository import Gio
    except Exception:
        return AppInfo(exe=(ctx.wm_class or ctx.app_id).lower())
    candidates = []
    for ident in (ctx.app_id, ctx.wm_class):
        if ident:
            candidates.append(ident if ident.endswith(".desktop") else ident + ".desktop")
            candidates.append(ident.lower() + ".desktop")
    info = None
    for c in candidates:
        info = Gio.DesktopAppInfo.new(c)
        if info is not None:
            break
    if info is None:
        key = ctx.wm_class or ctx.app_id
        if key:
            try:
                for group in Gio.DesktopAppInfo.search(key):
                    if group:
                        info = Gio.DesktopAppInfo.new(group[0])
                        if info is not None:
                            break
            except Exception:
                info = None
    if info is None:
        return AppInfo(exe=(ctx.wm_class or ctx.app_id).split(".")[-1].lower())
    exe = ""
    try:
        exe = os.path.basename((info.get_executable() or "").strip())
    except Exception:
        pass
    doc = ""
    try:
        doc = info.get_string("X-GNOME-DocPath") or ""
    except Exception:
        pass
    return AppInfo(
        desktop_id=info.get_id() or "",
        name=info.get_name() or "",
        comment=info.get_description() or "",
        doc_path=doc,
        exe=exe,
    )


class DocSource(abc.ABC):
    name = ""

    @abc.abstractmethod
    def topics(self, ctx: WindowContext, app: AppInfo) -> List[DocTopic]:
        ...

    def search(self, ctx: WindowContext, app: AppInfo, query: str) -> List[DocTopic]:
        return []


class DesktopEntrySource(DocSource):
    name = "desktop"

    def topics(self, ctx: WindowContext, app: AppInfo) -> List[DocTopic]:
        if not app.name:
            return []
        return [DocTopic(
            id="about:" + (app.desktop_id or app.name),
            title="About " + app.name,
            description=app.comment,
            breadcrumb=app.name,
        )]


class YelpSource(DocSource):
    """Yelp help topics under /usr/share/help/<lang>/<doc>/*.page|*.docbook."""

    name = "yelp"
    TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.S)

    def __init__(self, help_dirs: Optional[Sequence[str]] = None,
                 langs: Optional[Sequence[str]] = None, max_pages: int = 120,
                 yelp: Optional[str] = None) -> None:
        self.help_dirs = list(help_dirs) if help_dirs is not None else ["/usr/share/help"]
        if langs is None:
            lang = os.environ.get("LANG", "C").split(".")[0]
            langs = [lang, lang.split("_")[0], "C"]
        self.langs = list(langs)
        self.max_pages = max_pages
        self.yelp = yelp if yelp is not None else (shutil.which("yelp") or "yelp")

    def _doc_dir(self, doc: str) -> Optional[str]:
        for base in self.help_dirs:
            for lang in self.langs:
                d = os.path.join(base, lang, doc)
                if os.path.isdir(d):
                    return d
        return None

    def topics(self, ctx: WindowContext, app: AppInfo) -> List[DocTopic]:
        docs: List[str] = []
        if app.doc_name:
            docs.append(app.doc_name)
        for guess in (app.exe, ctx.app_id.split(".")[-1].lower() if ctx.app_id else ""):
            if guess and guess not in docs:
                docs.append(guess)
        out: List[DocTopic] = []
        for doc in docs:
            d = self._doc_dir(doc)
            if not d:
                continue
            title = app.name or doc
            out.append(DocTopic(
                id="%s" % doc, title="%s Help" % title,
                description="Open the %s manual in Yelp" % title,
                open_argv=[self.yelp, "help:" + doc], breadcrumb="Help"))
            count = 0
            for fn in sorted(os.listdir(d)):
                if not fn.endswith((".page", ".docbook", ".xml")) or fn == "legal.xml":
                    continue
                if count >= self.max_pages:
                    break
                page_title = self._page_title(os.path.join(d, fn))
                if not page_title:
                    continue
                stem = fn.rsplit(".", 1)[0]
                if stem == "index":
                    continue
                count += 1
                out.append(DocTopic(
                    id="%s/%s" % (doc, stem), title=page_title,
                    description="%s help topic" % title,
                    open_argv=[self.yelp, "help:%s/%s" % (doc, stem)],
                    breadcrumb="Help"))
            break  # first doc dir found wins
        return out

    def _page_title(self, path: str) -> str:
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                head = fh.read(6000)
        except OSError:
            return ""
        m = self.TITLE_RE.search(head)
        if not m:
            return ""
        return re.sub(r"<[^>]+>", "", m.group(1)).strip()


class ManSource(DocSource):
    """man pages for the app's executable (whatis) plus apropos for queries."""

    name = "man"

    def __init__(self, runner: Optional[Callable[[List[str]], str]] = None,
                 opener_prefix: Optional[List[str]] = None) -> None:
        self._run = runner or self._default_run
        self._open_prefix = opener_prefix

    @staticmethod
    def _default_run(argv: List[str]) -> str:
        if shutil.which(argv[0]) is None:
            return ""
        try:
            cp = subprocess.run(argv, capture_output=True, text=True, timeout=2.5)
        except (subprocess.SubprocessError, OSError):
            return ""
        return cp.stdout

    WHATIS_RE = re.compile(r"^(\S+)\s+\((\w+)\)\s+-\s+(.*)$")

    def _parse(self, text: str, limit: int) -> List[DocTopic]:
        out: List[DocTopic] = []
        for line in text.splitlines():
            m = self.WHATIS_RE.match(line.strip())
            if not m:
                continue
            page, sect, desc = m.groups()
            out.append(DocTopic(
                id="%s(%s)" % (page, sect),
                title="man %s(%s)" % (page, sect),
                description=desc,
                open_argv=self._open_prefix_for(page, sect),
                breadcrumb="Manual Pages"))
            if len(out) >= limit:
                break
        return out

    def _open_prefix_for(self, page: str, sect: str) -> List[str]:
        if self._open_prefix is not None:
            return self._open_prefix + ["man:%s(%s)" % (page, sect)]
        if shutil.which("yelp"):
            return ["yelp", "man:%s(%s)" % (page, sect)]
        return ["x-terminal-emulator", "-e", "man", sect, page]

    def topics(self, ctx: WindowContext, app: AppInfo) -> List[DocTopic]:
        exe = app.exe or ""
        if not exe or not re.fullmatch(r"[A-Za-z0-9_.+-]+", exe):
            return []
        return self._parse(self._run(["whatis", "-w", exe]), 5)

    def search(self, ctx: WindowContext, app: AppInfo, query: str) -> List[DocTopic]:
        q = query.strip()
        if len(q) < 3 or not re.fullmatch(r"[A-Za-z0-9_. +-]+", q):
            return []
        return self._parse(self._run(["apropos", "-s", "1,5,7,8", q.split()[0]]), 8)


class LocalDocsSource(DocSource):
    """Markdown / text files under directories listed in AMMONITE_HELP_DOCS
    (os.pathsep separated).  Placeholder for project docs, doclog, manuals."""

    name = "local"
    EXTS = (".md", ".txt", ".rst")

    def __init__(self, dirs: Optional[Sequence[str]] = None, opener: str = "xdg-open",
                 max_files: int = 300) -> None:
        if dirs is None:
            env = os.environ.get("AMMONITE_HELP_DOCS", "")
            dirs = [d for d in env.split(os.pathsep) if d]
        self.dirs = list(dirs)
        self.opener = opener
        self.max_files = max_files

    def topics(self, ctx: WindowContext, app: AppInfo) -> List[DocTopic]:
        out: List[DocTopic] = []
        for base in self.dirs:
            for root, dnames, fnames in os.walk(base):
                dnames[:] = [d for d in dnames if not d.startswith(".")]
                for fn in sorted(fnames):
                    if not fn.lower().endswith(self.EXTS):
                        continue
                    path = os.path.join(root, fn)
                    out.append(DocTopic(
                        id=path, title=self._title(path) or os.path.splitext(fn)[0],
                        description=path, open_argv=[self.opener, path],
                        breadcrumb="Documents"))
                    if len(out) >= self.max_files:
                        return out
        return out

    @staticmethod
    def _title(path: str) -> str:
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                for _ in range(15):
                    line = fh.readline()
                    if not line:
                        break
                    s = line.strip()
                    if s.startswith("#"):
                        return s.lstrip("#").strip()
        except OSError:
            pass
        return ""


class DocsProvider(HelpProvider):
    name = "docs"

    def __init__(self, sources: Optional[List[DocSource]] = None, opener: Opener = _default_opener,
                 app_resolver: Callable[[WindowContext], AppInfo] = resolve_app) -> None:
        super().__init__()
        self.sources = sources if sources is not None else [
            DesktopEntrySource(), YelpSource(), ManSource(), LocalDocsSource()]
        self._opener = opener
        self._resolve = app_resolver
        self._open: Dict[str, List[str]] = {}

    def _item(self, src: DocSource, t: DocTopic) -> HelpItem:
        iid = "docs:%s:%s" % (src.name, t.id)
        if t.open_argv:
            self._open[iid] = t.open_argv
        crumb = (t.breadcrumb + " \u2192 " if t.breadcrumb else "") + t.title
        return HelpItem(id=iid, title=t.title, breadcrumb=crumb, kind="doc", provider="docs",
                        description=t.description, can_activate=bool(t.open_argv), can_point=False)

    def discover(self, ctx: WindowContext) -> List[HelpItem]:
        self.notes = []
        app = self._resolve(ctx)
        items: List[HelpItem] = []
        for src in self.sources:
            try:
                items.extend(self._item(src, t) for t in src.topics(ctx, app))
            except Exception as exc:
                self.notes.append("%s source failed: %s" % (src.name, exc))
        return items

    def search(self, ctx: WindowContext, query: str) -> List[HelpItem]:
        app = self._resolve(ctx)
        items: List[HelpItem] = []
        for src in self.sources:
            try:
                items.extend(self._item(src, t) for t in src.search(ctx, app, query))
            except Exception as exc:
                self.notes.append("%s search failed: %s" % (src.name, exc))
        return items

    def activate(self, item_id: str, ctx: WindowContext) -> Dict[str, Any]:
        argv = self._open.get(item_id)
        if argv is None:
            self.discover(ctx)
            argv = self._open.get(item_id)
        if not argv:
            return {"ok": False, "error": "nothing to open for " + item_id}
        try:
            self._opener(argv)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "opened": argv}
