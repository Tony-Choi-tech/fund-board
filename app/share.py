"""동료에게 보여 줄 보기 전용 화면. 공고와 화면 코드를 한 쪽에 모두 담는다."""
import base64
import json
from pathlib import Path

WEB = Path(__file__).parent.parent / 'web'
POLICY = "default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline' data:; frame-ancestors 'none'"


def modules():
    """하이킹 화면의 코드. 파일 하나 안에서는 옆 파일을 부를 수 없어 이름표(importmap)로 잇는다."""
    out = {}
    for name, file in (('./hike.js', 'hike.js'), ('three', 'vendor/three.module.js'), ('three-core', 'vendor/three.core.js')):
        code = (WEB / file).read_text('utf-8').replace("'./vendor/three.module.js'", "'three'").replace("'./three.core.js'", "'three-core'")
        out[name] = 'data:text/javascript;base64,' + base64.b64encode(code.encode()).decode()
    return json.dumps({'imports': out})


def page(snapshot):
    data = json.dumps(snapshot, ensure_ascii=False).replace('<', '\\u003c')  # 공고 제목이 화면 코드로 읽히지 않게 한다
    html = (WEB / 'index.html').read_text('utf-8')
    for old, new in (
            ('<link rel="stylesheet" href="app.css">', f"<style>{(WEB / 'app.css').read_text('utf-8')}</style>"),
            ('<script type="module" src="app.js"></script>',
             f"<script>window.SNAPSHOT = {data}</script>\n<script type=\"importmap\">{modules()}</script>\n"
             f"<script type=\"module\">{(WEB / 'app.js').read_text('utf-8')}</script>")):
        html = html.replace(old, new, 1)
    return html
