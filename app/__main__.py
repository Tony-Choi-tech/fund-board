import sys
import threading
import webbrowser
from pathlib import Path

from .server import PORT, already_running, keep_fresh, make_server

ADDRESS = f'http://127.0.0.1:{PORT}/'


def main():
    show = '--no-browser' not in sys.argv
    if already_running():
        print('이미 켜져 있음. 화면만 새로 엶.')
        if show:
            webbrowser.open(ADDRESS)
        return 0
    db = Path(__file__).parent.parent / 'data' / 'board.sqlite3'
    db.parent.mkdir(exist_ok=True)
    try:
        server = make_server(db)
    except OSError:
        print(f'다른 프로그램이 {PORT}번 자리를 쓰고 있어 켜지 못함.')
        return 1
    threading.Thread(target=keep_fresh, args=(db,), daemon=True).start()
    print(f'투자 소식 사이트가 켜졌음: {ADDRESS}\n끄려면 이 창을 닫으면 됨.')
    if show:
        webbrowser.open(ADDRESS)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


sys.exit(main())
