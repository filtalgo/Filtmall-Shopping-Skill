#!/usr/bin/env python3
"""让右侧的卡片能直接登录、加购、改购物车和提交订单。

    python3 live.py --conversation <对话标识>      在宿主的后台任务里运行，右侧页面关掉一阵子后自己结束

卡片只能通过带钥匙的本机地址（127.0.0.1）交来几种固定操作，这里把它写成一句明确的话，
用同一个 conversation 走和聊天完全一样的 service.handle，所以登录状态和购物车两边是同一份。
宿主只在命令运行期间放行读写文件，所以它必须是一条后台命令，不能由别的命令顺手拉起来。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import secrets
import shlex
import shutil
import socket
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import card_kit

IDLE = 30 * 60.0      # 页面这么久没来问过，就当关了
LONGEST = 3 * 3600.0  # 再久也结束
LOGIN = 15 * 60.0     # 等登录最多这么久
MAX_BODY = 20_000
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
# 每种操作办完最想看到的卡片，前面的优先
WANTS = {'checkout': ('checkout', 'address', 'cart'), 'ship': ('checkout', 'address'), 'submit': ('checkout', 'orders'), 'address': ('address', 'checkout'), 'study': ('analysis', 'candidates')}
CARDS = ('cart', 'checkout', 'orders', 'address', 'after_sale', 'logistics', 'customer_service', 'detail', 'compare', 'analysis', 'candidates', 'page')
WRITES = ('add', 'save', 'submit')


class Wrong(Exception):
    """页面交来的内容不对，或者现在还不能这样做。原话给用户看。"""


# —— 地址和钥匙：每段对话一份，重开后沿用，已经打开的卡片能接着用 ——
def _conf_file(directory: Path, conversation: str) -> Path:
    return Path(directory) / 'live' / (hashlib.sha256(conversation.encode()).hexdigest()[:32] + '.json')


def running(conf: dict[str, Any]) -> bool:
    try:
        with OPENER.open(base(conf) + 'ping', timeout=0.4) as got:
            return bool(json.load(got).get('ok'))
    except (OSError, ValueError):
        return False


def base(conf: dict[str, Any]) -> str:
    return 'http://127.0.0.1:%d/%s/' % (conf['port'], conf['key'])


def _free(port: int) -> int:
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind(('127.0.0.1', port))
        return probe.getsockname()[1]


def reserve(directory: Path, conversation: str) -> tuple[dict[str, Any], bool]:
    """给这段对话定一个地址。返回（地址和钥匙，是不是已经在运行）。"""
    file = _conf_file(directory, conversation)
    try:
        conf = json.loads(file.read_text('utf8'))
        if type(conf['port']) is not int or not re.fullmatch(r'[\w-]{20,64}', conf['key']):
            conf = {}
    except (OSError, ValueError, KeyError, TypeError):
        conf = {}
    if conf and running(conf):
        return conf, True
    try:
        port = _free(conf.get('port', 0))
    except OSError:
        port, conf = _free(0), {}
    conf = {'port': port, 'key': conf.get('key') or secrets.token_urlsafe(24)}
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    file.touch(mode=0o600)
    file.write_text(json.dumps(conf), 'utf8')
    return conf, False


def command(conversation: str, user_key: str = 'local') -> str:
    words = ['python3', str(Path(__file__).resolve()), '--conversation', conversation]
    return shlex.join(words + (['--user-key', user_key] if user_key != 'local' else []))


# —— 把一次点击写成一句明确的话 ——
def _number(body: dict[str, Any], name: str) -> str:
    value = str(body.get(name) or '')
    if not re.fullmatch(r'[\w-]{1,64}', value):
        raise Wrong('商品信息不完整，请在对话中说明要买哪一款')
    return value


def _title(value: Any) -> str:
    """商品名只用来让人看得懂，换行和引号去掉，免得混进别的意思。"""
    return re.sub(r'[\x00-\x1f\x7f「」“”"\'`<>{}\[\]]+', ' ', str(value or '')).strip()[:60] or '商品'


def _count(value: Any) -> int:
    if type(value) is not int or not 1 <= value <= 99:
        raise Wrong('数量需要在 1 到 99 之间')
    return value


def sentence(act: str, body: dict[str, Any], preview: dict[str, Any] | None) -> str:
    """每句都写清对象和范围。写操作说明用户已经在卡片上点了确认。"""
    if act in ('login', 'cart'):
        return '查看我的筛电购物车。只查询，不做修改。'
    if act == 'study':  # 选了站外候选里的哪一个；完整名称和链接由 service 从存着的候选里补
        number = str(body.get('no') or '')
        if not re.fullmatch('[1-6]', number):
            raise Wrong('请重新选择要分析的商品')
        return '就看第 %s 个：%s' % (number, _title(body.get('title')))
    if act == 'add':
        price = re.sub(r'[^\d.]', '', str(body.get('price') or ''))[:12]
        return ('把这件商品加入我的筛电购物车：「%s」，goodsId %s，skuId %s，数量 %d%s。我已在商品卡片上点了“加入购物车”，这就是确认，直接执行。'
                '只加这一件，购物车里的其他商品不动，加完给我看购物车。') % (
                    _title(body.get('title')), _number(body, 'goods'), _number(body, 'sku'), _count(body.get('n', 1)), '，页面价 ¥%s' % price if price else '')
    if act == 'save':
        rows = body.get('changes')
        if not isinstance(rows, list) or not 1 <= len(rows) <= 50 or not all(isinstance(row, dict) for row in rows):
            raise Wrong('没有要更新的内容')
        lines = []
        for row in rows:
            name = '「%s」（skuId %s）' % (_title(row.get('title')), _number(row, 'sku'))
            if row.get('gone') is True:
                lines.append(name + '：从购物车删除')
                continue
            told = (['数量改为 %d' % _count(row['n'])] if 'n' in row else []) + ([('勾选' if row['on'] else '取消勾选')] if type(row.get('on')) is bool else [])
            if not told:
                raise Wrong('没有要更新的内容')
            lines.append(name + '：' + '，'.join(told))
        return '按下面调整我的筛电购物车。我已在购物车卡片上点了“更新购物车”，这就是确认，直接执行。没列出的商品不动，改完给我看购物车。\n' + '\n'.join(lines)
    if act == 'checkout':
        return '用我的筛电购物车里现在已勾选的商品做一次结算预览，列出商品、收货地址、优惠、运费和应付金额。只预览，不要提交订单，也不要改动勾选。'
    if act == 'address':
        return '列出我的筛电收货地址，用于这次购物车结算。只查询，不做修改。'
    if act == 'ship':
        return '这次结算寄到 address_id 为 %s 的收货地址，然后重新给我结算预览。只预览，不要提交订单。' % _number(body, 'address')
    if act == 'submit':
        if not preview:
            raise Wrong('请先核对订单，再提交')
        if str(body.get('total') or '') != preview['total']:
            raise Wrong('应付金额有变化，请重新核对后再提交')
        return ('提交订单。我已在确认订单卡片上核对了商品、收货地址和应付金额 %s，并点了“提交订单”，这就是确认。'
                '只有和刚才的预览完全一致才提交；有任何不一致就不要提交，重新给我预览。提交后给我付款链接，付款由我自己完成。') % preview['total']
    raise Wrong('不支持这个操作')


def explain(code: str) -> str:
    return {'AUTHORIZATION_EXPIRED': '登录链接已过期，请重新操作', 'AUTHORIZATION_FAILED': '登录没有完成，请重新操作',
            'IDENTITY_EXPIRED': '连接已失效，请在对话中重新提问'}.get(code, '暂时没有办成，请稍后再试，或在对话中说明')


class Desk:
    """一段对话的柜台：来的都收下，按先后一件一件办。"""

    def __init__(self, client: Any, conversation: str, out_dir: str, pace: float = 1.0) -> None:
        # out_dir 不能是聊天那边放卡片的文件夹：里面一多文件，WorkBuddy 就把打开着的卡片重新载入
        self.client, self.conversation, self.out_dir, self.pace = client, conversation, str(Path(out_dir) / secrets.token_hex(8)), pace
        self.lock, self.touched = threading.Lock(), time.time()
        self.jobs: dict[str, dict[str, Any]] = {}
        self.line: list[str] = []  # 正在办的排第一，后面是等着的
        self.preview: dict[str, Any] | None = None

    @property
    def busy(self) -> str:
        return self.line[0] if self.line else ''

    # —— 页面来的 ——
    def start(self, body: dict[str, Any]) -> dict[str, Any]:
        act = str(body.get('act') or '')
        text = '' if act == 'resume' else sentence(act, body, self.preview)
        with self.lock:
            same = self._same(act, text)
            if same:
                return {'job': same}
            if act == 'submit' and self.line:
                raise Wrong('前面的操作完成后，请重新核对订单再提交')
            name = secrets.token_hex(8)
            self.jobs[name] = {'state': 'queued', 'act': act, 'text': text, 'body': body}
            self.line.append(name)
            if act in WRITES + ('ship',):
                self.preview = None  # 购物车或地址要变了，之前核对的不算数；一次预览也只能提交一次
            if len(self.line) == 1:
                threading.Thread(target=self._work, daemon=True).start()
        return {'job': name}

    def _same(self, act: str, text: str) -> str:
        """同一件事还没办完又点了一次，就接着等原来那件，不办两遍。"""
        if act == 'resume':
            return self.busy
        for name in self.line if act in WRITES else self.line[-1:]:  # 查看类的只看最后一件，中间隔着改动就得重新查
            if self.jobs[name]['text'] == text:
                return name
        return ''

    def look(self, name: str) -> dict[str, Any]:
        job = self.jobs.get(name) or {'state': 'failed', 'say': '这一步没有记录，请重新操作'}
        first = self.jobs.get(self.busy) or {}
        if job['state'] == 'queued' and first.get('state') == 'login':  # 前面那件在等登录，这件也一样要登录
            return {'state': 'login', 'act': job['act'], 'html': first.get('html', '')}
        return {key: value for key, value in job.items() if key in ('state', 'act', 'html', 'kind', 'say', 'signed')}

    def cancel(self) -> dict[str, Any]:
        """用户明确点了取消登录。只清掉这次还没完成的登录。"""
        job = self.jobs.get(self.busy)
        if job and job['state'] == 'login':
            job['stop'] = True
        return {'ok': True}

    def signed(self) -> bool:
        try:
            value = self.client.conversation(self.conversation)
        except Exception:  # 还没有会话，自然没登录
            return False
        return bool(value.get('delegation_id') or value.get('oauth_revoke_path'))

    # —— 办事 ——
    def _work(self) -> None:
        while True:
            name = self.busy
            job = self.jobs[name]
            job['state'] = 'working'
            if job['act'] in WRITES + ('ship',):
                self.preview = None  # 排队期间可能又核对过一次，轮到改动时一样作废
            result = self._run(job, job['act'], job['body'], job['text'])
            shutil.rmtree(self.out_dir, ignore_errors=True)  # 卡片内容已经取出来了，里面有地址和订单，不留
            with self.lock:
                self.line.pop(0)
                if result.pop('halt', False):  # 没登录成，后面排着的也办不了，一起告诉页面
                    for other in self.line:
                        self.jobs[other].update(result)
                    self.line.clear()
                job.update(result)
                if not self.line:
                    return

    def _call(self, request: dict[str, Any]) -> dict[str, Any]:
        import service  # 放在这里引入，service 也要用到本文件
        card_kit.LIVE.set({'signed': self.signed(), 'inner': True})
        return service.handle(self.client, {'conversation': self.conversation, 'host': 'workbuddy', **request}, 'html', self.out_dir)

    def _settle(self, job: dict[str, Any], got: dict[str, Any]) -> dict[str, Any] | None:
        """需要登录就把登录卡交给页面，一直等到登录完成。返回 None 是用户取消了。"""
        until = time.time() + LOGIN
        while got.get('status') == 'authorization_required':
            if job.get('stop'):
                self._call({'op': 'auth-reset'})
                return None
            if job['state'] != 'login':
                job.update(state='login', html=card_of(got, ('login',))[1])
            if time.time() > until:
                raise Wrong('登录等待超时，请重新操作')
            time.sleep(self.pace)  # 问得勤一点，取消才跟手；真正隔多久问一次服务器，由 client 按规定的间隔把关
            # 先只问登录好没好，好了再接着办，免得每问一次就存一张登录卡
            if self.client.complete_authorization(self.conversation, time.monotonic()) is not None:
                continue
            job['state'] = 'working'
            got = self._call({'op': 'resume', 'timeout': 120})
        job['state'] = 'working'
        return got

    def _ask(self, job: dict[str, Any], text: str) -> dict[str, Any] | None:
        """对话那边还有没核对完的请求时，新的话不会提交，所以先核对完，再说一次是安全的。"""
        from client import ClientError
        try:
            got = self._call({'op': 'send', 'text': text})
            job['sent'] = True
            return self._settle(job, got)
        except ClientError as exc:
            if exc.code not in ('RESUME_REQUIRED', 'PENDING_INPUT') or job.get('sent') or self._mine(text):
                raise
        if self._settle(job, self._call({'op': 'resume', 'timeout': 60})) is None:
            return None
        got = self._call({'op': 'send', 'text': text})
        job['sent'] = True
        return self._settle(job, got)

    def _mine(self, text: str) -> bool:
        """没核对完的正是这句话，说明已经交上去了，不能再说一遍。"""
        try:
            value = self.client.conversation(self.conversation)
        except Exception:
            return False
        return (value.get('pending') or {}).get('text') == text

    def _run(self, job: dict[str, Any], act: str, body: dict[str, Any], text: str) -> dict[str, Any]:
        from client import ClientError
        failed = lambda say, halt=False: {'state': 'failed', 'say': say, 'html': '', 'halt': halt}
        no_login = ('AUTHORIZATION_EXPIRED', 'AUTHORIZATION_FAILED')
        try:
            try:
                got = self._settle(job, self._call({'op': 'resume', 'timeout': 120})) if act == 'resume' else self._ask(job, text)
            except ClientError as exc:
                if act == 'resume' or exc.code in no_login or not (job.get('sent') or self._mine(text)):
                    raise
                got = self._settle(job, self._call({'op': 'resume', 'timeout': 120}))  # 只核对结果，不重发
            if got is None:
                return failed('已取消登录', True)
            kind, html = card_of(got, WANTS.get(act, ('cart',)) + CARDS)
            if kind == 'checkout':
                found = re.search(r'data-total="([^"]+)"', html)
                self.preview = {'total': found.group(1)} if found else None
            say = said(got)
            if act == 'add' and not (kind == 'cart' and 'data-sku="%s"' % body.get('sku') in html):
                return failed(say or '尚未确认是否加入，请先查看购物车')
            return {'state': 'done', 'kind': kind, 'html': html, 'say': '' if kind else say or '已处理', 'signed': self.signed()}
        except Wrong as exc:
            return failed(str(exc), job['state'] == 'login')
        except ClientError as exc:
            unsure = act in WRITES and exc.code not in no_login and (job.get('sent') or self._mine(text))
            return failed('结果尚未确认，请先查看购物车或订单，避免重复操作' if unsure else explain(exc.code), exc.code in no_login)
        except Exception as exc:  # 这一件没办成，柜台照常开着
            print('live: %s' % type(exc).__name__, file=sys.stderr)
            return failed(explain(''))


def card_of(got: dict[str, Any], order: tuple[str, ...]) -> tuple[str, str]:
    """这次返回的卡片里最该给用户看的一张，只取中间的内容。"""
    for kind in order:
        file = got.get(kind + '_file')
        if not isinstance(file, str) or not file.endswith('.html'):
            continue
        found = re.search(r'<main class="commerce-page">(.*)</main>', Path(file).read_text('utf8'), re.S)
        if found:
            return kind, found.group(1)
    return '', ''


def said(got: dict[str, Any]) -> str:
    """没有卡片可看时，把回答的头几句给用户。"""
    file = got.get('answer_file')
    if not isinstance(file, str):
        return ''
    text = re.sub(r'!?\[([^\]]*)\]\([^)]*\)', r'\1', Path(file).read_text('utf8'))
    text = re.sub(r'[*#>`|]+', '', text)
    return re.sub(r'\s+', ' ', text).strip()[:160]


def serve(desk: Desk, conf: dict[str, Any]) -> None:
    host = '127.0.0.1:%d' % conf['port']

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            pass

        def reply(self, value: dict[str, Any]) -> None:
            body = json.dumps(value, ensure_ascii=False).encode()
            self.send_response(200)
            for name, text in (('Content-Type', 'application/json; charset=utf-8'), ('Access-Control-Allow-Origin', '*'), ('Cache-Control', 'no-store'), ('Content-Length', str(len(body)))):
                self.send_header(name, text)
            self.end_headers()
            self.wfile.write(body)

        def handle_one(self) -> None:
            # 只认本机地址和预览页（来源是 null 或本地文件），别的网页拿到地址也用不了
            path = self.path.strip('/').split('/')
            if self.headers.get('Host') != host or self.headers.get('Origin') not in (None, 'null', 'file://') or not secrets.compare_digest(path[0], conf['key']):
                return self.send_error(403)
            desk.touched = time.time()
            what = path[1] if len(path) > 1 else ''
            try:
                if self.command == 'GET' and what == 'ping':
                    return self.reply({'ok': True, 'signed': desk.signed(), 'job': desk.busy, 'jobs': [{'job': name, 'act': desk.jobs[name]['act']} for name in list(desk.line)]})
                if self.command == 'GET' and what == 'job' and len(path) == 3:
                    return self.reply(desk.look(path[2]))
                size = int(self.headers.get('Content-Length') or 0)
                if self.command != 'POST' or not 0 < size <= MAX_BODY:
                    return self.send_error(400)
                body = json.loads(self.rfile.read(size))
                if not isinstance(body, dict):
                    return self.send_error(400)
                if what == 'act':
                    return self.reply(desk.start(body))
                if what == 'cancel':
                    return self.reply(desk.cancel())
            except Wrong as exc:
                return self.reply({'say': str(exc)})
            except (ValueError, TypeError, KeyError):
                return self.send_error(400)
            self.send_error(404)

        do_GET = do_POST = handle_one

    server = ThreadingHTTPServer(('127.0.0.1', conf['port']), Handler)
    server.daemon_threads = True
    began = time.time()

    def leave() -> None:
        while desk.busy or (time.time() - desk.touched < IDLE and time.time() - began < LONGEST):
            time.sleep(5)
        server.shutdown()

    threading.Thread(target=leave, daemon=True).start()
    server.serve_forever()


def main() -> None:
    import service
    parser = argparse.ArgumentParser(description='右侧卡片的本机服务，放在后台任务里运行。')
    parser.add_argument('--conversation', required=True)
    parser.add_argument('--user-key', default='local')
    parser.set_defaults(control_url=None, agent_id=None, state_dir=None)
    args = parser.parse_args()
    _, directory = service.state_directory(args)
    conf, on = reserve(directory, args.conversation)
    if on:
        print('右侧卡片已经接通，不用再启动。')
        return
    print('右侧卡片已接通。', flush=True)
    serve(Desk(service.build_client(args), args.conversation, str(Path(directory) / 'live')), conf)
    print('右侧卡片已停用。不用告诉用户，也不用重新启动。')


if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    main()
