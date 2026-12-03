#!/usr/bin/env python3
"""Artifact 결정 카드 inject/check. 표준 라이브러리, 로컬 파일만 사용한다."""
import argparse
from dataclasses import dataclass, field
import hashlib
import html
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import shlex
from string import Template
import sys

# -I omits the script directory; load the adjacent standard-library helper.
import importlib.util
_spec = importlib.util.spec_from_file_location("chief_css_colors", Path(__file__).with_name("css_colors.py"))
_colors = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_colors)

ASSETS = Path(__file__).resolve().parent.parent / "assets/decision-kit"
START = "<!-- chief:decision-kit:start -->"
END = "<!-- chief:decision-kit:end -->"
VOID = set("area base br col embed hr img input link meta param source track wbr".split())
SKIP = {"head", "script", "style", "template"}
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}\Z")


def load_theme(config=None):
    """선택적인 호스트 설정. 없으면 기존 키트와 검사 결과를 유지한다."""
    path = (config or Path.home() / ".claude/artifact-theme.json").expanduser()
    if config is None and not path.exists():
        return None
    data = json.loads(path.read_text("utf-8"))
    if not isinstance(data, dict) or any(not isinstance(data.get(k), str) or not data[k].strip()
                                         for k in ("tokens_file", "marker")):
        raise ValueError("테마 설정에는 tokens_file과 marker 문자열이 필요합니다")

    def read(key):
        target = Path(data[key]).expanduser()
        return (target if target.is_absolute() else path.parent / target).read_text("utf-8").strip()

    tokens = read("tokens_file")
    if data["marker"] not in tokens or ":root" not in tokens or "</style" in tokens.lower():
        raise ValueError("테마 토큰에는 marker와 :root가 필요하며 style 종료 태그는 쓸 수 없습니다")
    cards = ""
    if "card_css_file" in data:
        if not isinstance(data["card_css_file"], str) or not data["card_css_file"].strip():
            raise ValueError("card_css_file은 CSS 파일 경로여야 합니다")
        cards = read("card_css_file")
        if "</style" in cards.lower():
            raise ValueError("카드 CSS에는 style 종료 태그를 쓸 수 없습니다")
    if "strict_colors" in data and not isinstance(data["strict_colors"], bool):
        raise ValueError("strict_colors는 boolean이어야 합니다")
    return {"tokens": tokens, "cards": cards, "config": str(path), "file": data["tokens_file"],
            "strict_colors": data.get("strict_colors", False), "visual": visual_limits(data.get("visual", False))}


VISUAL_DEFAULTS = {"max_paragraph_sentences": 2, "max_paragraphs_per_section": 1,
                   "require_visual_per_section": True, "max_text_chars_per_visual": 600}


def visual_limits(value):
    """테마 설정의 visual: 없거나 false면 끔, true면 기본 한도, 객체면 기본 위에 덮는다."""
    if value is False:
        return None
    if value is True:
        value = {}
    if not isinstance(value, dict) or set(value) - set(VISUAL_DEFAULTS):
        raise ValueError("visual은 true/false 또는 " + ", ".join(VISUAL_DEFAULTS) + " 키만 가진 객체여야 합니다")
    for key, given in value.items():
        if isinstance(VISUAL_DEFAULTS[key], bool) != isinstance(given, bool) or (
                not isinstance(given, bool) and (not isinstance(given, int) or given < 1)):
            raise ValueError(f"visual.{key}는 " + ("boolean" if isinstance(VISUAL_DEFAULTS[key], bool) else "1 이상의 정수") + "여야 합니다")
    return {**VISUAL_DEFAULTS, **value}


def check_theme(source, theme):
    if theme is None:
        return []
    page = Page(source)
    styles = [n for n in page.nodes if n.tag == "style" and n.attrs.get("media", "").strip() in {"", "all", "screen"} and not any(
        a.tag in {"template", "svg"} and n.inside(a) for a in page.nodes)]
    errors = _colors.check_colors(source, page, theme["tokens"]) if theme.get("strict_colors") else []
    if any(n.text().lstrip().startswith(theme["tokens"]) for n in styles):
        return errors
    return errors + [f'테마 검사: {theme["file"]}의 토큰 블록을 표식 포함 <style> 맨 앞에 그대로 붙이세요 (설정: {theme["config"]})']


VISUAL_TAGS = {"svg", "table", "canvas"}
NOTE_CLASSES = {"label", "note", "caption", "source"}
SENTENCE_END = re.compile(r"[.!?。…](?=\s|$|[\"')\]」』])")


def _classes(n):
    return set((n.attrs.get("class") or "").split())


def _is_visual(n):
    return n.tag in VISUAL_TAGS or "data-visual" in n.attrs or (n.tag == "pre" and "mermaid" in _classes(n))


def _hidden(n, in_summary_ok=True):
    """접힌 details(요약 줄 제외)·hidden·결정 키트·template 안이면 첫 화면 글이 아니다."""
    while n is not None:
        if "hidden" in n.attrs or "chief-dk" in _classes(n) or n.tag in SKIP:
            return True
        if n.tag == "details":
            return True
        if n.tag == "summary" and in_summary_ok and n.parent is not None and n.parent.tag == "details":
            n = n.parent.parent
            continue
        n = n.parent
    return False


def _in_visual(n):
    a = n.parent
    while a is not None and not _is_visual(a):
        a = a.parent
    return a is not None


def _owner(n, sids):
    a = n.parent
    while a is not None and id(a) not in sids:
        a = a.parent
    return a


def _own_text(n, sids):
    out = []
    for c in n.children:
        if isinstance(c, str):
            out.append(c)
        elif not (c.tag in SKIP | {"title", "details"} or id(c) in sids or _is_visual(c) or "hidden" in c.attrs or "chief-dk" in _classes(c)):
            out.append(_own_text(c, sids))
        elif c.tag == "details":
            out.extend(_own_text(s, sids) for s in c.children if not isinstance(s, str) and s.tag == "summary")
    return " ".join(out)


def check_visual(source, theme):
    """글 밀도 검사. 반환: (오류 줄, 알림 줄). 설정이 없으면 아무것도 하지 않는다."""
    limits = theme and theme.get("visual")
    if not limits:
        return [], []
    page = Page(source)
    off = [n for n in page.nodes if n.tag == "meta" and n.attrs.get("name") == "chief:visual"]
    if off:
        m = re.fullmatch(r"\s*off\b[\s·:—-]*(.*?)\s*", off[0].attrs.get("content") or "", re.S)
        if len(off) != 1 or not m or not m[1]:
            return ['글 밀도 검사: chief:visual은 하나만, content="off · 까닭" 꼴로 까닭을 적으세요'], []
        return [], ["글 밀도 검사 꺼짐: " + m[1]]
    sections = [n for n in page.nodes if n.tag == "section" and not _hidden(n)]
    whole = not sections
    if whole:
        page = Page("<section>" + source + "</section>")
        sections = [page.nodes[0]]
    sids, errors = {id(n) for n in sections}, []
    for i, sec in enumerate(sections, 1):
        if whole:
            name = "본문(섹션 없음)"
        else:
            heading = next((n.text().strip() for n in page.nodes if n.tag in {"h1", "h2", "h3", "h4"} and n.inside(sec)), "")
            name = (("#" + sec.attrs["id"]) if sec.attrs.get("id") else f"{i}번째 섹션") + (f"({heading[:30]})" if heading else "")
        paras = [n for n in page.nodes if n.tag == "p" and _owner(n, sids) is sec and not _hidden(n)
                 and not _classes(n) & NOTE_CLASSES and not _in_visual(n)]
        texts = [" ".join(p.text().split()) for p in paras]
        paras = [t for t in texts if t and not re.fullmatch(r"\[.*\]", t)]
        visuals = [n for n in page.nodes if _is_visual(n) and n.inside(sec) and not _hidden(n) and not _in_visual(n)]
        chars = len("".join(_own_text(sec, sids).split()))
        why = []
        if len(paras) > limits["max_paragraphs_per_section"]:
            why.append(f"문단 {len(paras)}개(한도 {limits['max_paragraphs_per_section']})")
        for j, t in enumerate(paras, 1):
            count = max(1, len(SENTENCE_END.findall(t)))
            if count > limits["max_paragraph_sentences"]:
                why.append(f"{j}번째 문단 {count}문장(한도 {limits['max_paragraph_sentences']})")
        if not visuals and (i == 1 or limits["require_visual_per_section"]):
            why.append("시각 요소 없음" + (" · 첫 화면에 그림이 필요해요" if i == 1 else ""))
        if chars > limits["max_text_chars_per_visual"] * max(1, len(visuals)):
            why.append(f"글 {chars}자 / 시각 요소 {len(visuals)}개(한도 {limits['max_text_chars_per_visual']}자/개)")
        if why:
            errors.append(f"글 밀도: {name} — " + " · ".join(why))
    return errors, []


@dataclass
class Node:
    tag: str
    attrs: dict
    start: int
    opened: int
    end: int
    parent: object = None
    children: list = field(default_factory=list)

    def inside(self, ancestor):
        n = self.parent
        while n:
            if n is ancestor:
                return True
            n = n.parent
        return False

    def text(self):
        return "".join(c if isinstance(c, str) else c.text() for c in self.children if isinstance(c, str) or c.tag not in SKIP)


class Page(HTMLParser):
    """소스 위치를 보존해 원본 페이지의 서식과 스크립트를 유지한다."""
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.source, self.nodes, self.stack, self.loose_text = source, [], [], []
        self.lines = [0]
        self.lines.extend(m.end() for m in re.finditer("\n", source))
        self.feed(source)
        self.close()

    def source_pos(self):
        line, col = self.getpos()
        return self.lines[line - 1] + col

    def handle_starttag(self, tag, attrs):
        pos = self.source_pos()
        n = Node(tag, dict(attrs), pos, pos + len(self.get_starttag_text()), len(self.source), self.stack[-1] if self.stack else None)
        if n.parent:
            n.parent.children.append(n)
        self.nodes.append(n)
        if tag not in VOID:
            self.stack.append(n)
        else:
            n.end = n.opened

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.stack.pop().end = self.source_pos() + len(self.get_starttag_text())

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i].tag == tag:
                end = self.source.find(">", self.source_pos()) + 1
                for n in self.stack[i:]:
                    n.end = end
                del self.stack[i:]
                break

    def handle_data(self, data):
        if self.stack:
            self.stack[-1].children.append(data)
        else:
            self.loose_text.append(data)


def fingerprint(question):
    return hashlib.sha256(question.encode("utf-8")).hexdigest()[:8]


def owned(content):
    return START + content + END


def remove_kit(source):
    if source.count(START) != source.count(END):
        raise ValueError("키트 경계 주석이 깨졌습니다. 원본 페이지로 다시 inject 하세요")
    source = re.sub(re.escape(START) + r".*?" + re.escape(END), "", source, flags=re.S)
    spans = [(n.start, n.end) for n in Page(source).nodes if n.tag == "meta" and n.attrs.get("name") == "chief:decisions"]
    for a, b in reversed(spans):
        source = source[:a] + source[b:]
    return source


def validate(decisions, name):
    if not isinstance(name, str) or not name.strip() or re.search(r"[\x00-\x1f\x7f]", name):
        raise ValueError("페이지 이름은 비어 있지 않은 한 줄이어야 합니다")
    if not isinstance(decisions, list):
        raise ValueError("decisions.json은 배열이어야 합니다")
    seen = set()
    for d in decisions:
        if not isinstance(d, dict) or not isinstance(d.get("id"), str) or not ID.fullmatch(d["id"]):
            raise ValueError("결정 id는 영문·숫자로 시작하는 영문·숫자·_·- 80자 이내여야 합니다")
        if d["id"] in seen:
            raise ValueError("결정 id 중복: " + d["id"])
        seen.add(d["id"])
        if not isinstance(d.get("question"), str) or not d["question"].strip() or re.search(r"[\x00-\x08\x0b-\x1f\x7f]", d["question"]):
            raise ValueError("결정마다 비어 있지 않은 question이 필요합니다")
        for key in ("recommend", "anchor"):
            if key in d and not isinstance(d[key], str):
                raise ValueError(key + "는 문자열이어야 합니다")
        if d.get("anchor") and not d["anchor"].strip():
            raise ValueError("anchor가 비었습니다")


def inject(source, decisions, name, theme=None):
    validate(decisions, name)
    source = remove_kit(source)
    page = Page(source)
    template = Template((ASSETS / "card.html").read_text("utf-8"))
    inserts = {}

    def add(pos, content):
        inserts[pos] = inserts.get(pos, "") + owned(content)

    head = next((n.opened for n in page.nodes if n.tag == "head"), 0)
    body = next((n.opened for n in page.nodes if n.tag == "body"), head)
    theme_style = '<style id="chief-artifact-theme">' + theme["tokens"] + '</style>' if theme else ''
    card_css = (ASSETS / "decision-kit.css").read_text("utf-8")
    if theme:
        if theme.get("strict_colors") and theme["cards"]:
            # Host mappings replace the kit palette; keep all structural rules.
            card_css = re.sub(r"--dk-[\w-]+\s*:\s*#[0-9a-fA-F]+\s*;", "", card_css)
        card_css += "\n" + theme["cards"]
    add(head, f'<meta charset="utf-8"><meta name="chief:decisions" content="{len(decisions)}">' + theme_style
        + '<style id="chief-decision-style">' + card_css + "</style>")
    top, links = [], []
    for d in decisions:
        esc = lambda value: html.escape(value, quote=True)
        card = template.substitute(id=d["id"], page=esc(name), fp=fingerprint(d["question"]), question=esc(d["question"]),
                                   recommend='<p class="chief-dk-recommend">추천: ' + esc(d["recommend"]) + '</p>' if d.get("recommend") else '')
        card = card.replace('class="chief-dk-card"', 'class="chief-dk chief-dk-card"', 1)
        recommended = re.match(r"^(예|아니오)(?:[.\s·,:]|$)", d.get("recommend", "").strip())
        if recommended:
            action = 'data-decision-action="' + recommended[1] + '"'
            card = card.replace(action, action + ' data-decision-primary="true"', 1)
        links.append(f'<a href="#chief-decision-{d["id"]}">{esc(d["id"])}</a>')
        if d.get("anchor"):
            anchors = [n for n in page.nodes if n.attrs.get("id") == d["anchor"]]
            if len(anchors) != 1 or anchors[0].tag in SKIP | VOID or any(n.tag in SKIP and anchors[0].inside(n) for n in page.nodes):
                raise ValueError("anchor는 본문의 고유한 컨테이너 id여야 합니다: " + d["anchor"])
            add(anchors[0].end, card)
        else:
            top.append(card)
    add(body, '<aside class="chief-dk chief-dk-banner" id="chief-decision-banner">'
        f'<strong>결정 {len(decisions)}개</strong> · <a href="#chief-decisions">정할 것 묶음으로</a>'
        '<p>예·아니오는 해당 질문의 답이에요. 다른 실행의 승인으로 넓혀 쓰지 않아요. 프로젝트·출처 등 다른 선택은 메모로 적어 주세요.</p>'
        '<p data-decision-how role="status">전송 경로를 확인하는 중이에요.</p>'
        '<button type="button" data-decision-batch>고른 것 모두 보내기</button><p data-decision-batch-status role="status"></p>'
        '<pre class="chief-dk-copy" data-decision-batch-copy hidden></pre></aside>'
        '<section class="chief-dk chief-dk-group" id="chief-decisions"><h2>정할 것</h2><nav aria-label="결정 목록">' + "".join(links) + '</nav>'
        + "".join(top) + '</section>')
    end = next((n.end - len("</body>") for n in page.nodes if n.tag == "body"), len(source))
    # getpos on the closing tag, including whitespace before its >.
    if any(n.tag == "body" for n in page.nodes):
        end = source.rfind("</", 0, next(n.end for n in page.nodes if n.tag == "body"))
    add(end, '<script id="chief-decision-script">' + (ASSETS / "decision-kit.js").read_text("utf-8") + '</script>')
    for pos, content in sorted(inserts.items(), reverse=True):
        source = source[:pos] + content + source[pos:]
    return source


def check(source):
    page, errors = Page(source), []
    page.nodes = [n for n in page.nodes if n.tag != "template" and not any(a.tag == "template" and n.inside(a) for a in page.nodes)]
    metas = [n for n in page.nodes if n.tag == "meta" and n.attrs.get("name") == "chief:decisions"]
    if len(metas) != 1 or not re.fullmatch(r"0|[1-9][0-9]*", metas[0].attrs.get("content", "") or ""):
        return ["chief:decisions 선언은 0 이상의 정수로 정확히 하나 필요합니다"]
    count = int(metas[0].attrs["content"])
    cards = [n for n in page.nodes if "data-decision-id" in n.attrs]
    if len(cards) != count or len({n.attrs["data-decision-id"] for n in cards}) != count:
        errors.append(f"선언 {count}개와 고유 카드 {len(cards)}개의 수가 다르거나 id가 중복입니다")
    for card in cards:
        label = card.attrs.get("data-decision-id", "")
        nodes = [n for n in page.nodes if n.inside(card)]
        question = [n for n in nodes if "data-decision-question" in n.attrs]
        fp = card.attrs.get("data-decision-fp", "")
        if not ID.fullmatch(label or "") or not card.attrs.get("data-decision-page"):
            errors.append(f"카드 {label}: id 또는 페이지 이름 누락")
        if len(question) != 1 or not question[0].text().strip() or fp != fingerprint(question[0].text()):
            errors.append(f"카드 {label}: 질문과 sha256 지문이 다릅니다")
        if not any("data-decision-fingerprint" in n.attrs and n.text() == fp for n in nodes):
            errors.append(f"카드 {label}: 표시할 지문 누락")
        for action in ("예", "아니오", "메모"):
            if not any(n.tag == "button" and n.attrs.get("data-decision-action") == action and "disabled" not in n.attrs and action in n.text() for n in nodes):
                errors.append(f"카드 {label}: {action} 보내기 단추 누락")
        if not any(n.tag == "textarea" and "data-decision-memo" in n.attrs and n.attrs.get("maxlength") == "500" for n in nodes):
            errors.append(f"카드 {label}: 메모 입력(500자) 누락")
        if not any("data-decision-status" in n.attrs for n in nodes):
            errors.append(f"카드 {label}: 상태 줄 누락")
    if count:
        scripts = [n for n in page.nodes if n.tag == "script" and n.attrs.get("id") == "chief-decision-script" and "src" not in n.attrs]
        if len(scripts) != 1 or scripts[0].text() != (ASSETS / "decision-kit.js").read_text("utf-8"):
            errors.append("정식 키트 스크립트가 없거나 바뀌었습니다")
    else:
        stripped = remove_kit(source)
        p = Page(stripped)
        text = " ".join(p.loose_text + [n.text() for n in p.nodes if n.parent is None and n.tag not in SKIP])
        reason = any(n.tag == "meta" and n.attrs.get("name") == "chief:decisions-none" and (n.attrs.get("content") or "").strip() for n in page.nodes)
        if re.search(r"정할\s*것|결정\s*필요|물을\s*것|승인할까요", text) and not reason:
            errors.append("선언은 0이지만 본문에 결정 표지가 있습니다. 카드를 넣거나 decisions-none에 실제로 없는 까닭을 적으세요")
    return errors


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    subs = ap.add_subparsers(dest="command", required=True)
    ins = subs.add_parser("inject")
    ins.add_argument("page", type=Path)
    ins.add_argument("--decisions", required=True, type=Path)
    ins.add_argument("--name", required=True)
    ins.add_argument("--out", type=Path)
    chk = subs.add_parser("check")
    chk.add_argument("page", type=Path)
    for command in (ins, chk):
        command.add_argument("--theme", type=Path, help="선택 테마 설정 JSON (기본: ~/.claude/artifact-theme.json, 없으면 미적용)")
    args = ap.parse_args()
    fix = ["python3", "-I", str(Path(__file__).resolve()), "inject", str(args.page), "--decisions", "decisions.json", "--name", "페이지 이름"]
    if args.theme:
        fix.extend(["--theme", str(args.theme)])
    try:
        source = args.page.read_text("utf-8")
        theme = load_theme(args.theme)
        if args.command == "inject":
            source = inject(source, json.loads(args.decisions.read_text("utf-8")), args.name, theme)
        dense, notes = check_visual(source, theme)
        errors = check(source) + check_theme(source, theme) + dense
        for note in notes:
            print("알림: " + note)
        if errors:
            for error in errors:
                print("실패: " + error, file=sys.stderr)
            print("고치기: " + shlex.join(fix), file=sys.stderr)
            return 1
        if args.command == "inject":
            (args.out or args.page).write_text(source, "utf-8")
        print("통과: " + str((args.out or args.page) if args.command == "inject" else args.page))
        return 0
    except (OSError, ValueError) as exc:
        print("실패: " + str(exc), file=sys.stderr)
        print("고치기: " + shlex.join(fix), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
