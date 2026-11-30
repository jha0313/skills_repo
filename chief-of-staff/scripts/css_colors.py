"""Optional CSS literal-color audit; no host palette or third-party parser."""
import html
import re

# CSS named colors (including aliases and rebeccapurple); transparent/currentColor
# are deliberately absent. Match values, never selectors or quoted content.
NAMES = set('''aliceblue antiquewhite aqua aquamarine azure beige bisque black
blanchedalmond blue blueviolet brown burlywood cadetblue chartreuse chocolate
coral cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod
darkgray darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange
darkorchid darkred darksalmon darkseagreen darkslateblue darkslategray
darkslategrey darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey
dodgerblue firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite gold
goldenrod gray green greenyellow grey honeydew hotpink indianred indigo ivory
khaki lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral
lightcyan lightgoldenrodyellow lightgray lightgreen lightgrey lightpink
lightsalmon lightseagreen lightskyblue lightslategray lightslategrey
lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine
mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue
mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream
mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered
orchid palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff
peru pink plum powderblue purple rebeccapurple red rosybrown royalblue
saddlebrown salmon sandybrown seagreen seashell sienna silver skyblue slateblue
slategray slategrey snow springgreen steelblue tan teal thistle tomato turquoise
violet wheat white whitesmoke yellow yellowgreen'''.split())
MASK = re.compile(r'/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|url\(\s*(?:"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[^)])*\)|var\([^)]*\)', re.S | re.I)
LITERAL = re.compile(r'#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?)\([^)]*\)|(?<![\w-])[a-z]+(?![\w-])', re.I)
DECL = re.compile(r'(?:^|[;{])\s*(?:--[\w-]+|[\w-]+)\s*:\s*([^;{}]*)', re.S)


def literals(css, inline=False):
    """Yield (offset, spelling). Masking preserves character/line positions."""
    clean = MASK.sub(lambda m: re.sub(r'[^\n]', ' ', m[0]), css)
    values = [(0, clean)] if inline else [(m.start(1), m[1]) for m in DECL.finditer(clean)]
    for offset, value in values:
        for match in LITERAL.finditer(value):
            word = match[0]
            if word.startswith('#') or '(' in word or word.lower() in NAMES:
                start = offset + match.start()
                yield start, css[start:start + len(word)]


def check_colors(source, page, tokens):
    errors = []
    for node in page.nodes:
        if node.tag in {'template', 'svg'} or any(a.tag in {'template', 'svg'} and node.inside(a) for a in page.nodes):
            continue
        chunks = []
        if node.tag == 'style':
            css = node.text()
            start = node.opened
            # Exempt only the exact, leading configured token block.
            leading = len(css) - len(css.lstrip())
            if css.lstrip().startswith(tokens):
                removed = leading + len(tokens)
                start += removed
                css = css[removed:]
            chunks.append((css, start, False))
        # Read raw attribute spelling to retain accurate source line numbers.
        tag = source[node.start:node.opened]
        for attr in re.finditer(r'''\sstyle\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))''', tag, re.I):
            group = next(i for i in (1, 2, 3) if attr[i] is not None)
            raw = attr[group]
            # Decode entities with an offset map (e.g. color:&#114;ed).
            decoded, positions, cursor = [], [], 0
            for entity in re.finditer(r'&(?:#\d+|#x[0-9a-f]+|\w+);', raw, re.I):
                for i in range(cursor, entity.start()):
                    decoded.append(raw[i]); positions.append(i)
                for char in html.unescape(entity[0]):
                    decoded.append(char); positions.append(entity.start())
                cursor = entity.end()
            for i in range(cursor, len(raw)):
                decoded.append(raw[i]); positions.append(i)
            base = node.start + attr.start(group)
            for offset, word in literals(''.join(decoded), inline=True):
                line = source.count('\n', 0, base + positions[offset]) + 1
                errors.append(f'색 검사: {line}줄 {word} — 토큰 참조를 쓰세요')
        for css, base, inline in chunks:
            for offset, word in literals(css, inline):
                line = source.count('\n', 0, base + offset) + 1
                errors.append(f'색 검사: {line}줄 {word} — 토큰 참조를 쓰세요')
    return errors
