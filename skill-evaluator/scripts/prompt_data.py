"""Lossless prompt transport: JSON metadata and verbatim, length-framed text files.

Only the model input representation changes. Persisted records, citable paths,
numbered evidence lines and all text (including whitespace) remain untouched.
"""

import json


def compact_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def text_record(label, data, files):
    """Frame by Unicode character count, so even delimiter-looking data is literal."""
    parts = [f"{label} {compact_json({'data': data, 'file_count': len(files)})}\n"]
    for path, text in files.items():
        parts.extend(
            [
                f"FILE {compact_json({'path': path, 'chars': len(text)})}\n",
                text,
                "\n",
            ]
        )
    return "".join(parts)


def source_data(analysis):
    return text_record(
        "SOURCE",
        {key: value for key, value in analysis.items() if key != "contents"},
        analysis["contents"],
    )


def judge_data(packet):
    return "".join(text_record("CASE", p["case"], p["evidence"]) for p in packet)


def source_prompt_data(analysis):
    literal = (
        "SOURCE의 data는 분석 metadata이며 FILE은 경로와 chars(Unicode 글자 수) 뒤의 원문입니다. 모든 파일을 읽으세요.\n"
        + source_data(analysis)
    )
    # Framing overhead can exceed escaping savings for a very small skill.
    return min((compact_json(analysis), literal), key=len)


def judge_prompt_data(packet):
    literal = (
        "CASE의 data는 사례 전체이며 FILE은 path와 chars(Unicode 글자 수) 뒤의 줄 번호가 붙은 원문입니다. 모든 파일을 읽고 원래 path·줄 번호로 인용하세요.\n"
        + judge_data(packet)
    )
    return min((compact_json(packet), literal), key=len)
