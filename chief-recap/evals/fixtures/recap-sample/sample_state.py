#!/usr/bin/env python3
"""평가용 표본 상태 준비·정리. 제품 CLI가 아니라 evals fixture예요. 표준 라이브러리만 써요.

  python3 sample_state.py prepare   # 합성 SQL로 시스템 임시 폴더에 상태 폴더를 만들고 경로와 DB 해시를 출력
  python3 sample_state.py finish <폴더>  # DB 해시를 다시 출력하고 이 스크립트가 만든 폴더만 지운다

상태 폴더는 작업 폴더 밖(시스템 임시 폴더)에 있어서 평가 수집 경로에 들어가지 않아요.
"""
import hashlib
import json
import sqlite3
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
MARK = ".chief-recap-sample"


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def prepare():
    state = Path(tempfile.mkdtemp(prefix="chief-recap-sample-"))
    con = sqlite3.connect(state / "lite.db")
    con.executescript((HERE / "sample-state.sql").read_text(encoding="utf-8"))
    con.close()
    (state / MARK).write_text("sample\n")
    print(json.dumps({"state": str(state), "db_sha256": sha(state / "lite.db"), "files": sorted(p.name for p in state.iterdir())},
                     ensure_ascii=False))


def finish(path):
    state = Path(path).resolve()
    if not (state / MARK).is_file() or not state.name.startswith("chief-recap-sample-"):
        sys.exit("표본 폴더가 아니에요. 지우지 않았어요.")
    files = sorted(p.name for p in state.iterdir())
    digest = sha(state / "lite.db")
    for p in state.iterdir():
        p.unlink()
    state.rmdir()
    print(json.dumps({"state": str(state), "db_sha256": digest, "files": files, "removed": not state.exists()}, ensure_ascii=False))


if __name__ == "__main__":
    if sys.argv[1:2] == ["prepare"]:
        prepare()
    elif sys.argv[1:2] == ["finish"] and len(sys.argv) == 3:
        finish(sys.argv[2])
    else:
        sys.exit(__doc__)
