#!/usr/bin/env python3
"""What Claude can do with a paper's PDF in Chat, on either engine:

    view_pages   pages as they look (pictures)          zoom        a figure, a table or any part of a page, up close
    find_text    where words are                        page_text   the text as laid out, and the tables
    pdf_info     figures, tables, outline, links        run_python  anything else: Python on the PDF

Claude Code gets them from this file run as a local MCP server over stdio (mcp_config(); one per message, ended with it);
the API engine gets the same ones from the bridge (TOOLS, call()).

The pictures they make are Claude's to look at; it shows the user one by putting [[image <id>]] in its answer, and the
page draws it there. So each is kept, with what it shows, in ~/.scholar-bridge/pictures/<paper>/<id> (keep_picture());
once an answer is written, those it didn't show are let go (prune()).

Safety: a PDF is opened only in a separate Python process that macOS's sandbox (sandbox-exec) shuts in: no network, no
other programs, and no files but that PDF, the libraries and the conversation's own folder (~/.scholar-bridge/py/<paper>/
<conversation>), which is all it may write. It's also stopped at a limit of time, memory or disk. So neither a malicious
PDF nor code Claude was talked into running can read anything else of yours or send anything anywhere. Outside it, this
file only passes it requests and takes its answers through pipes: it never opens a file the sandbox could have written
(which could be a link to something of yours). The one other thing done outside is fetching a paper's PDF (https, from
public addresses only).

The libraries (PyMuPDF, NumPy, SciPy, Pillow, Matplotlib, pandas) live in ~/.scholar-bridge/pdflib/<python version>, not
in your Python. The bridge installs them when they're missing (ensure()), so no program has to be installed by hand.
"""
import base64, csv, hashlib, ipaddress, json, os, re, secrets, shutil, signal, socket, subprocess, sys, threading, time, urllib.parse, urllib.request, uuid

HOME = os.path.expanduser(os.environ.get('SCHOLAR_BRIDGE_HOME', '~/.scholar-bridge'))
WORK = os.path.join(HOME, 'work')
PAPERS = os.path.join(WORK, 'papers')
PYDIR = os.path.join(HOME, 'py')   # run_python's folders, <paper>/<conversation>: files it saves are there for the next call
# (several conversations about a paper can be answered at once, so they share nothing that's written; not in work/, so
# Claude's file tools never meet what's saved there)
UPLOADS = os.path.join(HOME, 'uploads')
PICS = os.path.join(HOME, 'pictures')   # pictures the tools made, <paper>/<id>.img (+ .json: what it shows), for answers to show
# (written only here, from what the sandbox sent through its pipe: the sandbox can't reach this folder)
PIC_RE = re.compile(r'\[\[\s*(?:image|picture)\s*[:\s]\s*([0-9a-f]{8})\s*\]\]')   # how an answer shows one (index.html has the same)
SELF = os.path.abspath(__file__)
REPO_SRC = os.path.dirname(os.path.dirname(SELF))
LIB = os.path.join(HOME, 'pdflib', 'py%d.%d' % sys.version_info[:2])   # a new Python gets its own
REQUIRES = ['pymupdf>=1.26,<2', 'numpy>=2,<3', 'scipy>=1.13,<2', 'pillow>=11', 'matplotlib>=3.9,<4', 'pandas>=2.2,<4']
SANDBOX = '/usr/bin/sandbox-exec'
PAGE_PX, ZOOM_PX = 1568, 2000   # a picture's long edge (the API takes at most 2000 once a conversation holds more than 20)
TEXT_MAX = 40000
LIMITS = {'run_python': 180}   # seconds (the others: 90)
MEMORY_MB, DISK_MB = 2048, 1024
RESULT_MAX = 80 << 20

PAPER = {'type': 'string', 'description': 'Leave out for the paper being read. Another paper: its library id, or the https address of a PDF (an arXiv page will do).'}


def tool(name, description, props, required):
    return {'name': name, 'description': description,
            'input_schema': {'type': 'object', 'properties': {**props, 'paper': PAPER}, 'required': required, 'additionalProperties': False}}


TOOLS = [
    tool('view_pages', 'See pages of the PDF as pictures: figures, plots, tables and equation layout that the extracted text loses. Pages are numbered as in <paper> ([p.N], from 1), at most 8 per call. They stay in the conversation, so don\'t ask for the same page twice; to read small print in one, use zoom.',
         {'pages': {'type': 'string', 'description': 'Pages, e.g. "3", "4-6" or "2, 7"'}}, ['pages']),
    tool('zoom', 'See part of a page up close, rendered afresh from the PDF (sharp at any size): axis ticks, legends, small panels, subscripts. Name a figure, table or algorithm ("Figure 4", "Table 2"), or give a page and the box to look at. The answer says which box it shows, so you can move or narrow it.',
         {'figure': {'type': 'string', 'description': 'A label as in its caption, e.g. "Figure 4", "Table II", "Algorithm 1". It looks for the caption and takes the part of the page it belongs to.'},
          'page': {'type': 'integer', 'description': 'The page (with box), or which page to look for the figure on if several have one with that label'},
          'box': {'type': 'array', 'items': {'type': 'number'}, 'description': '[left, top, right, bottom] as fractions of the page, 0 to 1, from its top left corner. Leave out with page alone for the whole page at the higher resolution.'}}, []),
    tool('find_text', 'Find words in the PDF: each place, with its page, its box (for zoom) and the words around it. Not case-sensitive; follows words across line breaks.',
         {'query': {'type': 'string'}}, ['query']),
    tool('page_text', 'The text of pages as laid out on them, and their tables as Markdown. Use it for another paper\'s text, or where the text in <paper> is jumbled (columns, tables).',
         {'pages': {'type': 'string', 'description': 'Pages, e.g. "3", "4-6" or "2, 7"; at most 20'}}, ['pages']),
    tool('pdf_info', 'What the PDF holds: pages and their size, outline, every figure, table and algorithm found by its caption (page, box), which pages hold pictures or vector drawings, links, attachments, annotations.', {}, []),
    tool('run_python', 'Run Python on the PDF, for anything the other tools don\'t do: take a vector plot\'s exact data out of its drawing commands, digitize a plot that is a picture, extract embedded images, measure, compare pages, compute on a table\'s numbers, plot something. '
         'Ready to use: doc (PyMuPDF\'s document), page(n) (its page n, from 1), render(n, box=None, dpi=200) (a PIL image of it), show(x) (puts a PIL image, NumPy array or Matplotlib figure in the result, so you see it), PDF (the file\'s path), np, pymupdf. SciPy, Pillow, Matplotlib and pandas can be imported. '
         'print what you need (a last expression is printed for you). Open Matplotlib figures and what you show() come back to you as pictures, which you can then show the user in your answer. Each call is a new process, but files saved in the current folder are there for the next one. No network, no other files, 3 minutes.',
         {'code': {'type': 'string'}}, ['code']),
]
NAMES = {t['name'] for t in TOOLS}


class Problem(Exception):
    """Something Claude should be told, in words it can act on."""


def safe_id(pid): return re.sub(r'[^A-Za-z0-9._-]', '_', pid or '')[:120]
def folder_name(x): return safe_id(x).strip('.')   # (never '.' or '..')
def is_pdf(path):
    try:
        with open(path, 'rb') as f: return b'%PDF-' in f.read(1024)
    except OSError: return False


# ---------- the libraries ----------
_install = threading.Lock()


def ready():
    try:
        with open(os.path.join(LIB, '.installed')) as f: return f.read() == '\n'.join(REQUIRES)
    except OSError: return False


def ensure():
    """Install the PDF libraries if they're missing (or their list changed). A failure says what to do."""
    with _install:
        if ready(): return
        os.makedirs(os.path.dirname(LIB), exist_ok=True)
        tmp = LIB + '.' + uuid.uuid4().hex[:8]
        try:
            r = subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', '--disable-pip-version-check', '--no-input', '--only-binary', ':all:', '--target', tmp] + REQUIRES,
                               capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
            if r.returncode: raise Problem('Installing the PDF libraries on the Mac failed: ' + (r.stderr or r.stdout).strip()[-400:])
            with open(os.path.join(tmp, '.installed'), 'w') as f: f.write('\n'.join(REQUIRES))
            if ready(): return   # another process installed them meanwhile
            shutil.rmtree(LIB, ignore_errors=True)
            os.replace(tmp, LIB)
        except subprocess.TimeoutExpired:
            raise Problem('Installing the PDF libraries on the Mac took too long (is it online?). Try again in a minute.')
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ---------- the PDFs ----------
def public_host(host):
    try: infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError: return False
    return bool(infos) and all(ipaddress.ip_address(i[4][0].split('%')[0]).is_global for i in infos)


def allowed_url(url):
    u = urllib.parse.urlsplit(url)
    if u.scheme != 'https' or not u.hostname or u.username or (u.port or 443) != 443 or not public_host(u.hostname):
        raise Problem('Only https addresses of public sites can be fetched.')


class CheckedRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        allowed_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def direct_pdf(url):
    """The PDF's own address, for pages known to have one (an arXiv abstract page, an OpenReview forum)."""
    u = (url or '').strip()
    m = re.match(r'https?://(?:www\.|export\.)?arxiv\.org/(?:abs|pdf|html)/([\w.\-/]+?)(?:\.pdf)?/?(?:[?#].*)?$', u)
    if m: return 'https://arxiv.org/pdf/' + m.group(1)
    if re.match(r'https?://openreview\.net/forum\?', u): return u.replace('/forum?', '/pdf?').replace('http://', 'https://', 1)
    return re.sub(r'^http://', 'https://', u)


def fetch(url, path, timeout=45, limit=200 << 20):
    """A PDF from the web into path: whole, and really a PDF, or path is left as it was (Problem says why)."""
    url = direct_pdf(url)
    allowed_url(url)
    tmp = path + '.' + uuid.uuid4().hex[:8] + '.part'
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'ScholarDashboard/1'})
        with urllib.request.build_opener(CheckedRedirects()).open(req, timeout=timeout) as r, open(tmp, 'wb') as f:
            n, end, size = 0, time.time() + 240, r.headers.get('Content-Length')
            while True:
                b = r.read(1 << 16)
                if not b: break
                n += len(b)
                if n > limit or time.time() > end: raise Problem(f'{url} is too large to fetch here.')
                f.write(b)
        if size and size.isdigit() and n < int(size) and not r.headers.get('Content-Encoding'): raise Problem(f'{url} was cut short on the way.')
        if not is_pdf(tmp): raise Problem(f'{url} isn\'t a PDF (probably a web page or a login).')
        os.replace(tmp, path)
    except Problem: raise
    except Exception as e:
        raise Problem(f'Couldn\'t fetch {url}: {str(e)[:160] or type(e).__name__}')
    finally:
        try: os.remove(tmp)
        except OSError: pass


def keep(pid, url=None, b64=None, fresh=False):
    """The PDF of the paper being read, from the page: the file itself, or where to get it. What's kept already is only
    replaced by a PDF; a new conversation gets it again if it's from another address or may have changed since."""
    path = os.path.join(PAPERS, safe_id(pid) + '.pdf')
    src = path + '.src'
    try:
        if b64:
            data = base64.b64decode(b64)
            if b'%PDF-' not in data[:1024]: return
            tmp = path + '.' + uuid.uuid4().hex[:8] + '.part'
            with open(tmp, 'wb') as f: f.write(data)
            os.replace(tmp, path)
            with open(src, 'w') as f: f.write('file')
        elif url and url.startswith('https://'):
            have = is_pdf(path)
            try:
                with open(src) as f: was = f.read()
            except OSError: was = url   # kept from before addresses were
            if have and not (fresh and (was != url or time.time() - os.path.getmtime(path) > 86400)): return
            fetch(url, path, timeout=30)
            with open(src, 'w') as f: f.write(url)
    except Exception:
        pass   # what's kept is still there; with nothing kept, locate() looks elsewhere


def has(pid):
    return is_pdf(os.path.join(PAPERS, safe_id(pid) + '.pdf')) or bool(re.fullmatch(r'up-[0-9a-f]{12}', pid or '')) and is_pdf(os.path.join(UPLOADS, pid + '.pdf'))


def database_row(pid):
    for path in (os.path.join(REPO_SRC, 'papers_database.csv'), os.path.join(HOME, 'repo', 'papers_database.csv')):
        try:
            with open(path, newline='', encoding='utf-8') as f:
                for row in csv.DictReader(f):
                    if row.get('id') == pid: return row
        except OSError: continue
    return None


def locate(paper, current):
    """The file of the paper asked for (fetched if it isn't here yet)."""
    want = (paper or '').strip() or current
    url = ''
    m = re.fullmatch(r'(?:arxiv:)?\s*(\d{4}\.\d{4,5}(?:v\d+)?)', want, re.I)
    if m: want = 'https://arxiv.org/abs/' + m.group(1)
    if re.match(r'https?://', want):
        url = direct_pdf(want)
        path = os.path.join(PAPERS, 'web-' + hashlib.sha256(url.encode()).hexdigest()[:16] + '.pdf')
        if is_pdf(path) and time.time() - os.path.getmtime(path) < 7 * 86400: return path
        fetch(url, path)
        return path
    path = os.path.join(PAPERS, safe_id(want) + '.pdf')
    if is_pdf(path): return path
    if re.fullmatch(r'up-[0-9a-f]{12}', want):
        kept = os.path.join(UPLOADS, want + '.pdf')
        if is_pdf(kept): return kept
        raise Problem('The PDF of this uploaded paper isn\'t on the Mac. Ask the user to open it in the dashboard on the device that has it.')
    row = database_row(want)
    if not row:
        raise Problem('No PDF of this paper is here; use the text in <paper>.' if want == current else
                      f'"{want}" isn\'t the id of a paper in the library. Find its id in the library, or give the https address of its PDF.')
    for url in dict.fromkeys(filter(None, (row.get('pdf_url'), row.get('url')))):
        try: fetch(url, path); return path
        except Problem as e: why = str(e)
    raise Problem(f'The PDF of "{row.get("title", want)}" couldn\'t be fetched to the Mac' + (f' ({why})' if url else ' (the library has no open PDF link for it)') + '. Use its text instead, or ask the user to add a PDF link or file to it.')


# ---------- the sandboxed process ----------
PROFILE = r'''(version 1)
(deny default)
(allow process-exec (literal (param "PY")) (literal (param "PYREAL")))
(allow signal (target self))
(allow process-info* (target self))
(allow sysctl-read)
(allow file-read-metadata)
(allow file-read* (literal "/") (subpath "/usr/lib") (subpath "/usr/share") (subpath "/System") (subpath "/Library/Fonts")
  (subpath "/private/var/db/dyld") (subpath "/private/var/db/timezone") (literal "/dev/null") (literal "/dev/random") (literal "/dev/urandom") (literal "/dev/zero")
  (subpath (param "PREFIX")) (subpath (param "BASE")) (subpath (param "LIB")) (literal (param "SELF")) (literal (param "PDF")) (subpath (param "OUT")))
(allow file-write* (subpath (param "OUT")) (literal "/dev/null"))
(deny file-write* (literal (param "OUT")))
(deny network*)
'''
_children = set()


def stop_all():
    for p in list(_children):
        try: os.killpg(p.pid, signal.SIGKILL)
        except OSError: pass


def own_folder(*names):
    """A real folder in PYDIR, made if it's missing (anything else found in its place is removed)."""
    path = os.path.realpath(HOME)
    for n in ('py',) + names:
        path = os.path.join(path, n)
        if os.path.islink(path) or (os.path.exists(path) and not os.path.isdir(path)): os.remove(path)
        os.makedirs(path, exist_ok=True)
    return path


def run(name, inp, pdf, folder, stopped=None):
    """One tool call in the sandboxed process: (text, [(media type, bytes, what it shows)], failed, whether the PDF is damaged)."""
    if not os.path.exists(SANDBOX): raise Problem('This needs macOS\'s sandbox (sandbox-exec), which isn\'t on this Mac.')
    out, real = own_folder(*folder), os.path.realpath
    params = {'PY': sys.executable, 'PYREAL': real(sys.executable), 'PREFIX': real(sys.prefix), 'BASE': real(sys.base_prefix), 'LIB': real(LIB), 'SELF': real(SELF), 'PDF': real(pdf), 'OUT': out}
    back_r, back_w = os.pipe()   # its answer comes back here, what it prints on its output
    args = [SANDBOX, '-p', PROFILE]
    for k, v in params.items(): args += ['-D', f'{k}={v}']
    args += [sys.executable, '-I', '-B', real(SELF), '--worker', real(LIB), str(back_w)]
    env = {'PATH': '/usr/bin:/bin', 'HOME': out, 'TMPDIR': out, 'MPLCONFIGDIR': os.path.join(out, '.mpl'), 'XDG_CACHE_HOME': os.path.join(out, '.cache'), 'MPLBACKEND': 'Agg', 'LANG': 'en_US.UTF-8', 'OPENBLAS_NUM_THREADS': '4'}
    limit, why, got = LIMITS.get(name, 90), '', {'out': b'', 'back': b''}
    try: p = subprocess.Popen(args, cwd=out, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, start_new_session=True, pass_fds=(back_w,))
    except BaseException: os.close(back_r); raise
    finally: os.close(back_w)
    _children.add(p)

    def feed():
        try: p.stdin.write(json.dumps({'tool': name, 'input': inp, 'pdf': real(pdf)}).encode() + b'\n'); p.stdin.flush()   # left open: when this process ends, however it does, that closes, and the sandboxed one ends with it
        except OSError: pass

    def take(key, f, most):   # read to the end, keeping the first part: it never waits for us
        parts, n = [], 0
        try:
            while True:
                b = f.read1(1 << 16) if hasattr(f, 'read1') else f.read(1 << 16)
                if not b: break
                if n < most: parts.append(b[:most - n]); n += len(b)
        except (OSError, ValueError): pass
        got[key] = b''.join(parts)
    ts = [threading.Thread(target=feed, daemon=True), threading.Thread(target=take, args=('out', p.stdout, TEXT_MAX * 4), daemon=True),
          threading.Thread(target=take, args=('back', os.fdopen(back_r, 'rb'), RESULT_MAX), daemon=True)]
    for t in ts: t.start()
    try:
        started, n = time.time(), 0
        while True:
            try: p.wait(0.05 if n < 20 else 0.25); break
            except subprocess.TimeoutExpired: n += 1
            if time.time() - started > limit: why = f'It was stopped after {limit} seconds.'
            elif memory_mb(p.pid) > MEMORY_MB: why = f'It was stopped: it used more than {MEMORY_MB // 1024} GB of memory.'
            elif n % 8 == 0 and folder_mb(out) > DISK_MB: why = f'It was stopped: its folder held more than {DISK_MB // 1024} GB, and was emptied.'
            elif stopped and stopped(): why = 'It was stopped.'
            if why: break
    finally:
        try: os.killpg(p.pid, signal.SIGKILL)
        except OSError: pass
        p.wait(); _children.discard(p)
        for t in ts: t.join(5)
        try: p.stdin.close()
        except OSError: pass
    if folder_mb(out) > DISK_MB:
        shutil.rmtree(out, ignore_errors=True)
        why = why or f'Its folder held more than {DISK_MB // 1024} GB, and was emptied.'
    text = got['out'].decode(errors='replace')
    if len(text) > TEXT_MAX: text = text[:TEXT_MAX] + '\n[cut here: print less]'
    try: res = json.loads(got['back'])
    except ValueError: res = {}
    if not isinstance(res, dict): res = {}
    images, about = [], res.get('about') if isinstance(res.get('about'), list) else []
    for n, i in enumerate((res.get('images') if isinstance(res.get('images'), list) else [])[:10]):
        try: data = base64.b64decode(i)
        except (ValueError, TypeError): continue
        kind = 'image/png' if data[:8] == b'\x89PNG\r\n\x1a\n' else 'image/jpeg' if data[:3] == b'\xff\xd8\xff' else ''
        if kind and len(data) < 6 << 20: images.append((kind, data, shows(name, about[n] if n < len(about) else None)))
    text = '\n'.join(filter(None, [str(res.get('text') or '')[:TEXT_MAX], text.strip('\n'), why]))
    failed = bool(why or res.get('error') or p.returncode or not res)
    if failed and not text: text = f'It ended without a result (exit code {p.returncode}).'
    return text, images, failed, bool(res.get('damaged'))


def shows(name, a):
    """What a picture shows, from what the sandbox said, checked (it's only words for a caption, but they're its words):
    a part of a page ({page, box, label}) or, for run_python, whatever Claude's code drew."""
    if name == 'run_python': return {'kind': 'python'}
    a, out = a if isinstance(a, dict) else {}, {'kind': 'page'}
    if type(a.get('page')) is int and 0 < a['page'] < 100000: out['page'] = a['page']
    b = a.get('box')
    if isinstance(b, list) and len(b) == 4 and all(type(v) in (int, float) and 0 <= v <= 1 for v in b): out['box'] = [round(v, 4) for v in b]
    if isinstance(a.get('label'), str) and a['label'].strip(): out['label'] = a['label'].strip()[:60]
    return out


def image_size(data):
    """(width, height) of a PNG or JPEG, from its header."""
    try:
        if data[:8] == b'\x89PNG\r\n\x1a\n': return int.from_bytes(data[16:20], 'big'), int.from_bytes(data[20:24], 'big')
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF: i += 1; continue
            m, n = data[i + 1], int.from_bytes(data[i + 2:i + 4], 'big')
            if m in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF): return int.from_bytes(data[i + 7:i + 9], 'big'), int.from_bytes(data[i + 5:i + 7], 'big')
            i += 2 + (n if m not in (0xD8, 0x01) and not 0xD0 <= m <= 0xD7 else 0)
    except (IndexError, ValueError): pass
    return 0, 0


# ---------- the pictures answers show ----------
def pics_dir(pid): return os.path.join(PICS, folder_name(pid) or 'none')


def keep_picture(pid, conv, media, data, about, src=''):
    """Keep a picture the tools made in this conversation, for an answer to show: its id (None if it can't be kept)."""
    d = pics_dir(pid)
    try:
        os.makedirs(d, exist_ok=True)
        for _ in range(8):
            pic = secrets.token_hex(4)
            meta = os.path.join(d, pic + '.json')
            try: os.close(os.open(meta, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))   # the id is ours
            except FileExistsError: continue
            w, h = image_size(data)
            for path, body in ((os.path.join(d, pic + '.img'), data),
                               (meta, json.dumps({**about, 'id': pic, 'conv': conv, 'type': media, 'w': w, 'h': h, 'at': time.time(), **({'src': src[:300]} if src else {})}).encode())):
                tmp = path + '.' + uuid.uuid4().hex[:8] + '.part'
                with open(tmp, 'wb') as f: f.write(body)
                os.replace(tmp, path)
            return pic
    except OSError: pass
    return None


def picture(pid, pic):
    """(what it shows, its file) of a picture kept for this paper, or None."""
    if not re.fullmatch(r'[0-9a-f]{8}', pic or ''): return None
    d = pics_dir(pid)
    try:
        with open(os.path.join(d, pic + '.json')) as f: meta = json.load(f)
    except (OSError, ValueError): return None
    path = os.path.join(d, pic + '.img')
    return (meta, path) if isinstance(meta, dict) and os.path.isfile(path) else None


def pictures(pid, texts):
    """What each picture these answers show shows ({id: {kind, page, box, label, src, w, h}}), for the page to draw them."""
    out = {}
    for pic in dict.fromkeys(PIC_RE.findall('\n'.join(t or '' for t in texts))):
        got = picture(pid, pic)
        if got: out[pic] = {k: v for k, v in got[0].items() if k in ('kind', 'page', 'box', 'label', 'src', 'w', 'h')}
    return out


def prune(pid, conv, texts):
    """An answer is written: the pictures this conversation made that none of its answers shows are let go."""
    keep, d = set(PIC_RE.findall('\n'.join(t or '' for t in texts))), pics_dir(pid)
    for f in (os.listdir(d) if os.path.isdir(d) else []):
        if not f.endswith('.json') or f[:-5] in keep: continue
        try:
            with open(os.path.join(d, f)) as fh: mine = json.load(fh).get('conv') == conv
        except (OSError, ValueError, AttributeError): continue
        if mine:
            for x in (f[:-5] + '.img', f):
                try: os.remove(os.path.join(d, x))
                except OSError: pass


def folder_mb(path):
    n = 0
    for d, _, files in os.walk(path):
        for f in files:
            try: n += os.lstat(os.path.join(d, f)).st_blocks * 512
            except OSError: pass
    return n >> 20


def memory_mb(pid):
    """A process's memory, what macOS has compressed or swapped out of it too (ps's resident size leaves that out)."""
    import ctypes
    b = ctypes.create_string_buffer(512)
    try:
        if ctypes.CDLL('/usr/lib/libproc.dylib').proc_pid_rusage(pid, 2, b): return 0
    except (OSError, AttributeError): return 0
    return int.from_bytes(b.raw[72:80], 'little') >> 20   # rusage_info_v2's ri_phys_footprint


def call(name, inp, current, conv='', stopped=None):
    """A tool call in a conversation about the paper current, given up when stopped() says so: ([{'type': 'text', 'text'} | {'type': 'image', 'media_type', 'data': bytes}], failed)."""
    try:
        inp = inp if isinstance(inp, dict) else {}
        props = next((t['input_schema'] for t in TOOLS if t['name'] == name), None)
        if not props: raise Problem(f'There is no tool {name}.')
        missing = [k for k in props['required'] if not inp.get(k)]
        if missing: raise Problem(f'{name} needs {", ".join(missing)}.')
        pdf = locate(str(inp.get('paper') or ''), current)
        ensure()
        folder = (folder_name(current) or 'none', folder_name(conv) or 'chat')
        other = str(inp.get('paper') or '').strip()
        text, images, failed, damaged = run(name, inp, pdf, folder, stopped)
        if damaged and os.path.dirname(pdf) == PAPERS:   # a download cut short: it's fetched again (or the page sends it with your next message)
            os.remove(pdf)
            text, images, failed, _ = run(name, inp, locate(str(inp.get('paper') or ''), current), folder, stopped)
    except Problem as e:
        return [{'type': 'text', 'text': str(e)}], True
    except Exception as e:
        return [{'type': 'text', 'text': f'{type(e).__name__}: {str(e)[:300]}'}], True
    out = [{'type': 'text', 'text': text}] if text else []
    for m, d, about in images:   # each named, so the answer can show it: [[image <id>]]
        pic = keep_picture(current, conv, m, d, about, other if other and other != current else '')
        if pic: out.append({'type': 'text', 'text': f'[picture {pic}]'})
        out.append({'type': 'image', 'media_type': m, 'data': d})
    return out or [{'type': 'text', 'text': '(it printed nothing)'}], failed


def forget(pid):
    """Everything kept here for a paper."""
    base, gone = safe_id(pid), 0
    if os.path.exists(os.path.join(PAPERS, base + '.pdf.src')): os.remove(os.path.join(PAPERS, base + '.pdf.src')); gone += 1
    if folder_name(pid) and os.path.isdir(os.path.join(PYDIR, folder_name(pid))): shutil.rmtree(os.path.join(PYDIR, folder_name(pid)), ignore_errors=True); gone += 1
    if folder_name(pid) and os.path.isdir(pics_dir(pid)): shutil.rmtree(pics_dir(pid), ignore_errors=True); gone += 1
    return gone


def tidy(days=30):
    """Files run_python saved, and PDFs fetched from the web for a question, that nothing has touched for a month; and
    pictures left half kept (the bridge stopped while keeping one)."""
    old, day = time.time() - days * 86400, time.time() - 86400
    for d in [os.path.join(PICS, f) for f in (os.listdir(PICS) if os.path.isdir(PICS) else [])]:
        for f in (os.listdir(d) if os.path.isdir(d) and not os.path.islink(d) else []):
            path, base = os.path.join(d, f), f.split('.')[0]
            try:
                if os.lstat(path).st_mtime > day: continue
                if f.endswith('.part') or (f.endswith('.img') and not os.path.getsize(os.path.join(d, base + '.json'))) or (f.endswith('.json') and not os.path.exists(os.path.join(d, base + '.img'))): os.remove(path)
            except OSError:
                if f.endswith('.img'):
                    try: os.remove(path)   # (its .json is gone)
                    except OSError: pass
    papers = [os.path.join(PYDIR, f) for f in (os.listdir(PYDIR) if os.path.isdir(PYDIR) else [])]
    paths = [os.path.join(d, f) for d in papers if os.path.isdir(d) and not os.path.islink(d) for f in os.listdir(d)]
    paths += [os.path.join(PAPERS, f) for f in (os.listdir(PAPERS) if os.path.isdir(PAPERS) else []) if re.fullmatch(r'web-[0-9a-f]{16}\.pdf', f) or f.endswith('.part')]
    for path in paths:
        if os.lstat(path).st_mtime > old: continue
        if os.path.isdir(path) and not os.path.islink(path): shutil.rmtree(path, ignore_errors=True)
        else: os.remove(path)


# ---------- inside the sandbox: the tools themselves ----------
def worker(lib, back):
    import io, resource
    for what, most in ((resource.RLIMIT_FSIZE, 512 << 20), (resource.RLIMIT_CORE, 0), (resource.RLIMIT_CPU, 900)): resource.setrlimit(what, (most, most))
    sys.path.insert(0, lib)
    req = json.loads(sys.stdin.buffer.readline())
    threading.Thread(target=lambda: (os.read(0, 1), os._exit(1)), daemon=True).start()   # nothing more is ever sent: this returns when who asked is gone
    res = {'text': '', 'images': [], 'about': [], 'error': False}
    import pymupdf
    pymupdf.TOOLS.mupdf_display_errors(False)
    inp, name = req['input'], req['tool']

    def add_image(im, limit=ZOOM_PX, about=None):
        if len(res['images']) >= 10:
            if not res.get('more'): res['more'] = True; print('[only the first 10 pictures are shown]')
            return
        if im.mode not in ('RGB', 'L'): im = flat(im)
        if max(im.size) > limit: im = im.resize([max(1, round(s * limit / max(im.size))) for s in im.size])
        b = io.BytesIO()
        im.save(b, 'PNG')
        if b.tell() > 3 << 20: b = io.BytesIO(); im.convert('RGB').save(b, 'JPEG', quality=88)   # photographs: a tenth of the size
        res['images'].append(base64.b64encode(b.getvalue()).decode())
        res['about'].append(about or {})

    def flat(im):   # transparency shows as paper white, not black
        from PIL import Image
        if 'A' in im.getbands() or im.mode == 'P':
            im = im.convert('RGBA'); bg = Image.new('RGB', im.size, 'white'); bg.paste(im, mask=im.getchannel('A')); return bg
        return im.convert('RGB')

    try:
        try: doc = pymupdf.open(req['pdf'])
        except Exception: res['damaged'] = True; raise Problem('This paper\'s PDF on the Mac is damaged and can\'t be opened.')
        if doc.needs_pass and not doc.authenticate(''): raise Problem('This PDF is locked with a password.')
        if not doc.is_pdf or not len(doc): res['damaged'] = True; raise Problem('This paper\'s PDF on the Mac is damaged: it has no pages.')
        P = Pdf(doc, pymupdf)
        if name == 'run_python': run_code(inp['code'], req, P, add_image, res)
        elif name == 'view_pages':
            ns, left = P.pages(inp['pages'], 8)
            res['text'] = f'Page{"s" if len(ns) > 1 else ""} {", ".join(map(str, ns))} of {len(doc)}' + (f' (at most 8 at a time: ask again for {left})' if left else '') + ':'
            for n in ns: add_image(P.image(n, None, px=PAGE_PX), PAGE_PX, {'page': n})
        elif name == 'zoom':
            n, box, what, label = P.target(inp)
            res['text'] = f'{what} p.{n}, box {P.frac(n, box)}:'
            add_image(P.image(n, box, px=ZOOM_PX), about={'page': n, 'box': P.box(n, box), 'label': label})
        elif name == 'find_text': res['text'] = P.find(inp['query'])
        elif name == 'page_text':
            ns, left = P.pages(inp['pages'], 20)
            res['text'] = cut('\n\n'.join(P.text(n) for n in ns) + (f'\n\n[at most 20 pages at a time: ask again for {left}]' if left else ''))
        elif name == 'pdf_info': res['text'] = cut(P.info())
    except Problem as e: res.update(text=str(e), error=True)
    except Exception as e: res.update(text=f'{type(e).__name__}: {str(e)[:400]}', error=True)
    sys.stdout.flush(); sys.stderr.flush()
    with os.fdopen(back, 'w') as f: json.dump(res, f)
    os._exit(0)


def cut(s): return s if len(s) <= TEXT_MAX else s[:TEXT_MAX] + '\n[cut here: ask for fewer pages]'


def run_code(code, req, P, add_image, res):
    import ast, traceback
    import numpy as np

    def show(x):
        from PIL import Image
        if isinstance(x, P.mu.Pixmap): x = P.pil(x)
        if isinstance(x, Image.Image): return add_image(x)
        if hasattr(x, 'savefig') or hasattr(x, 'get_figure'):
            fig = x if hasattr(x, 'savefig') else x.get_figure()
            import io, matplotlib.pyplot as plt
            b = io.BytesIO(); fig.savefig(b, dpi=150, bbox_inches='tight'); b.seek(0)
            add_image(Image.open(b)); plt.close(fig); return
        a = np.asarray(x)
        if a.dtype == bool: a = a.astype(np.uint8) * 255
        elif a.dtype != np.uint8: a = np.clip(a * 255 if a.size and np.nanmax(a) <= 1 else a, 0, 255).astype(np.uint8)
        add_image(Image.fromarray(a.squeeze()))

    def page(n): return P.page(n)
    def render(n, box=None, dpi=200): return P.image(n, P.rect(n, box) if box else None, dpi=dpi)
    ns = {'__name__': '__main__', 'doc': P.doc, 'page': page, 'render': render, 'show': show, 'PDF': req['pdf'], 'pymupdf': P.mu, 'fitz': P.mu, 'np': np}
    try:
        tree = ast.parse(code)
        last = ast.Expression(tree.body.pop().value) if tree.body and isinstance(tree.body[-1], ast.Expr) else None
        exec(compile(tree, '<code>', 'exec'), ns)
        if last is not None:
            v = eval(compile(last, '<code>', 'eval'), ns)
            if v is not None: print(repr(v))
        if 'matplotlib.pyplot' in sys.modules:
            plt = sys.modules['matplotlib.pyplot']
            for n in plt.get_fignums(): show(plt.figure(n))
    except SystemExit: pass
    except BaseException:
        res['error'] = True
        kind, e, tb = sys.exc_info()
        while tb and tb.tb_frame.f_code.co_filename != '<code>': tb = tb.tb_next   # from Claude's own code on
        print(''.join(traceback.format_exception(kind, e, tb)))


class Pdf:
    CAPTION = re.compile(r'^\s*(fig(?:ure|\.)?|table|algorithm|alg\.|listing|scheme)\s*((?:[A-Z]\.?)?\d+(?:\.\d+)*[a-z]?|[IVXL]+)\s*(?:[:.|–—•]|$|\s(?=[A-Z(]))', re.I)
    KIND = {'fig': 'figure', 'tab': 'table', 'alg': 'algorithm', 'lis': 'listing', 'sch': 'scheme'}

    def __init__(self, doc, mu): self.doc, self.mu, self._caps, self._pages, self._art, self._lines = doc, mu, None, {}, {}, {}

    def page(self, n):
        n = int(n)
        if not 1 <= n <= len(self.doc): raise Problem(f'The paper has pages 1-{len(self.doc)}.')
        if n not in self._pages:
            pg = self.doc[n - 1]
            if pg.rotation: pg.remove_rotation()   # so places on it mean what they look like
            self._pages[n] = pg
        return self._pages[n]

    def pages(self, spec, most):
        ns = []
        for a, z in re.findall(r'(\d+)(?:\s*(?:-|–|to)\s*(\d+))?', str(spec)):
            a, z = int(a), int(z or a)
            ns += [n for n in range(min(a, z), min(max(a, z), len(self.doc)) + 1) if n >= 1 and n not in ns]
        if not ns: raise Problem(f'The paper has pages 1-{len(self.doc)}.')
        return ns[:most], ', '.join(map(str, ns[most:]))

    # places: a box is fractions of the page; a rect, points in it
    def rect(self, n, box):
        try: x0, y0, x1, y1 = (float(v) for v in box)
        except (TypeError, ValueError): raise Problem('box is [left, top, right, bottom], fractions of the page from 0 to 1.')
        if max(abs(v) for v in (x0, y0, x1, y1)) > 1.5: raise Problem('box is in fractions of the page, from 0 to 1 (not points or pixels).')
        r, (x0, x1), (y0, y1) = self.page(n).rect, sorted((x0, x1)), sorted((y0, y1))
        q = self.mu.Rect(r.x0 + x0 * r.width, r.y0 + y0 * r.height, r.x0 + x1 * r.width, r.y0 + y1 * r.height) & r
        if q.is_empty or q.width < 2 or q.height < 2: raise Problem('That box holds nothing: it is [left, top, right, bottom], fractions of the page from 0 to 1.')
        return q

    def box(self, n, q):
        r = self.page(n).rect
        q = q or r
        return [min(1, max(0, round(v, 4))) for v in ((q.x0 - r.x0) / r.width, (q.y0 - r.y0) / r.height, (q.x1 - r.x0) / r.width, (q.y1 - r.y0) / r.height)]

    def frac(self, n, q): return '[%.3f, %.3f, %.3f, %.3f]' % tuple(self.box(n, q))

    def pil(self, pix):
        from PIL import Image
        if pix.colorspace is None or pix.colorspace.n not in (1, 3): pix = self.mu.Pixmap(self.mu.csRGB, pix)
        if pix.alpha: pix = self.mu.Pixmap(pix, 0)
        return Image.frombytes('L' if pix.n == 1 else 'RGB', (pix.width, pix.height), pix.samples)

    def image(self, n, rect, px=None, dpi=None):
        pg = self.page(n)
        q = rect or pg.rect
        scale = dpi / 72 if dpi else min(px / max(q.width, q.height), 600 / 72)
        scale = min(scale, 8000 / max(q.width, q.height))
        return self.pil(pg.get_pixmap(matrix=self.mu.Matrix(scale, scale), clip=q, alpha=False))

    # figures and tables, by their captions
    def lines(self, n):
        if n in self._lines: return self._lines[n]
        out = self._lines[n] = []
        for b in self.page(n).get_text('dict', flags=self.mu.TEXTFLAGS_TEXT)['blocks']:
            ls = [(''.join(s['text'] for s in l['spans']).strip(), self.mu.Rect(l['bbox'])) for l in b.get('lines') or []]
            joined = []   # what's on one line of the page is one line ("Fig. 1." set apart from its words)
            for t, r in ls:
                last = joined[-1][1] if joined else None
                if not t: continue
                if last and min(last.y1, r.y1) - max(last.y0, r.y0) > 0.6 * min(last.height, r.height) and r.x0 >= last.x1 - 2: joined[-1] = (joined[-1][0] + ' ' + t, last | r)
                else: joined.append((t, r))
            if joined: out.append((self.mu.Rect(b['bbox']), joined, [l for l in ls if l[0]]))
        return out

    def captions(self):
        if self._caps is None:
            self._caps, seen = [], {}
            for n in range(1, len(self.doc) + 1):
                for rect, ls, _ in self.lines(n):
                    for i, (t, r) in enumerate(ls):
                        m = self.CAPTION.match(t)
                        if not m: continue
                        if i and not re.match(r'.*?\d[a-z]?\s*[:.|]', t): continue   # inside a paragraph only a real caption ("Figure 3:") counts
                        bare = not t[m.end():].strip()
                        if bare and (i or m.group(1).lower() not in ('table', 'algorithm')): continue   # "…as in Table 1." ending a paragraph
                        kind, num = self.KIND[m.group(1).lower()[:3]], m.group(2)
                        words = ' '.join(x for x, _ in ls[i:i + 5])
                        if re.match(r'\s*[a-z]', t[m.end(2):].lstrip(' ')[:1] or ' ') and not re.match(r'\s*[:.|–—]', t[m.end(2):]): continue   # "Figure 3 shows…"
                        cap = self.mu.Rect(r)
                        for _, x in ls[i + 1:]: cap |= x
                        self._caps.append({'kind': kind, 'num': num, 'page': n, 'rect': cap, 'text': words})
        return self._caps

    def art(self, n):
        """Where a page has pictures and drawings (drawing commands that touch make one; a plot can have tens of thousands)."""
        if n in self._art: return self._art[n]
        import numpy as np
        from scipy import ndimage
        pg, R, cell = self.page(n), self.mu.Rect, 3
        b = pg.rect
        draws = [r for r in (R(d['rect']) & b for d in pg.get_drawings()) if not (r.width > 0.97 * b.width and r.height > 0.9 * b.height)]
        grid = np.zeros((int(b.height / cell) + 2, int(b.width / cell) + 2), bool)
        for r in draws: grid[int(max(0, r.y0 - b.y0 - 1) / cell):int(max(0, r.y1 - b.y0 + 1) / cell) + 1, int(max(0, r.x0 - b.x0 - 1) / cell):int(max(0, r.x1 - b.x0 + 1) / cell) + 1] = True
        found = ndimage.find_objects(ndimage.label(grid, np.ones((3, 3)))[0])
        out = [R(b.x0 + x.start * cell, b.y0 + y.start * cell, b.x0 + x.stop * cell, b.y0 + y.stop * cell) & b for y, x in found]
        out += [R(i['bbox']) & b for i in pg.get_image_info()]
        self._art[n] = [r for r in out if not r.is_empty and max(r.width, r.height) > 12]
        return self._art[n]

    def region(self, c):
        """The part of the page a caption belongs to: the drawings and pictures next to it, up to the running text.
        None when there's nothing that surely is it (a figure beside its caption, an algorithm without rules): the
        whole page is then what to look at."""
        pg, cap, R = self.page(c['page']), c['rect'], self.mu.Rect
        bounds = pg.rect
        art = self.art(c['page'])
        others = [o['rect'] for o in self.captions() if o['page'] == c['page'] and o is not c]
        overlap = lambda a, b: min(a.x1, b.x1) - max(a.x0, b.x0) > 0.15 * min(a.width, b.width)
        body = []   # running text: wide paragraphs outside the pictures
        for rect, _, ls in self.lines(c['page']):   # (as the pieces they're set in: a table's row is several, a paragraph's line is one)
            if rect.intersects(cap) or any((rect & a).get_area() > 0.5 * max(rect.get_area(), 1) for a in art if a.height > 4): continue
            chars = sum(len(t) for t, _ in ls)
            if len(ls) >= 3 and chars / len(ls) > 28 and rect.width > 0.3 * bounds.width: body.append(rect)

        def grow(up):
            near = [a for a in art if overlap(a, cap) and ((a.y1 <= cap.y0 + 6) if up else (a.y0 >= cap.y1 - 6))]
            stop = [b for b in body + others if overlap(b, cap) and ((b.y1 <= cap.y0 + 3) if up else (b.y0 >= cap.y1 - 3))]
            edge = max((b.y1 for b in stop), default=bounds.y0) if up else min((b.y0 for b in stop), default=bounds.y1)
            near = [a for a in near if ((a.y0 >= edge - 8) if up else (a.y1 <= edge + 8))]
            if not near: return None
            q = R(near[0])
            for a in near[1:]: q |= a
            return q
        order = [True, False] if c['kind'] == 'figure' else [False, True]
        found = [(up, grow(up)) for up in order]
        gap = lambda up, q: (cap.y0 - q.y1) if up else (q.y0 - cap.y1)
        found = [(up, q) for up, q in found if q is not None and gap(up, q) < 90]
        if not found or found[0][1].height < 36: return None
        q = found[0][1] | cap
        for r, *_ in self.lines(c['page']):   # tick labels and legends beside the drawing
            if r.intersects(q) and r.width < 0.5 * bounds.width and not any(r.intersects(b) for b in body): q |= r
        # a margin, up to the text around it: no half-cut line of the paragraph above or below (the user may be shown it)
        ls = [r for *_, lines in self.lines(c['page']) for _, r in lines if overlap(r, q)]
        top = max([q.y0 - 8] + [r.y1 + 1 for r in ls if r.y1 <= q.y0 + 1])
        bottom = min([q.y1 + 8] + [r.y0 - 1 for r in ls if r.y0 >= q.y1 - 1])
        return R(q.x0 - 8, min(top, q.y0), q.x1 + 8, max(bottom, q.y1)) & bounds

    def where(self, c):
        q = self.region(c)
        return 'box ' + self.frac(c['page'], q) if q else 'caption at box ' + self.frac(c['page'], c['rect'])

    def target(self, inp):
        n, fig = inp.get('page'), str(inp.get('figure') or '').strip()
        if inp.get('box'):
            if not n: raise Problem('A box needs its page.')
            return int(n), self.rect(n, inp['box']), '', ''
        if fig:
            m = re.match(r'\s*(fig|tab|alg|lis|sch)\w*\.?\s*((?:[A-Z]\.?)?\d+(?:\.\d+)*|[IVXL]+)', fig, re.I)
            if not m: raise Problem('figure is a label such as "Figure 4", "Table 2" or "Algorithm 1".')
            kind, num = self.KIND[m.group(1).lower()], m.group(2).upper()
            caps = [c for c in self.captions() if c['kind'] == kind and c['num'].rstrip('abcdefgh').upper() == num]
            here = [c for c in caps if n and c['page'] == int(n)] or caps
            if not here:
                have = ', '.join(dict.fromkeys(f'{c["kind"]} {c["num"]} (p.{c["page"]})' for c in self.captions()))
                raise Problem(f'No caption "{fig}" was found in the text' + (f'; there are: {have}.' if have else ' (no captions were).') + ' Look at its page with view_pages, then zoom with page and box.')
            c = here[0]
            also = [f'p.{o["page"]}' for o in here[1:]]
            q = self.region(c)
            return c['page'], q or self.page(c['page']).rect, f'{c["kind"].capitalize()} {c["num"]}' + (f' (also captioned on {", ".join(also)}: give page for that one)' if also else '') + ('' if q else f' is on this page (its caption at box {self.frac(c["page"], c["rect"])}; which part it takes up couldn\'t be told, so this is the whole page: zoom again with page and box)') + ',', f'{c["kind"].capitalize()} {c["num"]}'
        if n: return int(n), self.page(n).rect, '', ''
        raise Problem('Say what to look at: a figure, or a page (with a box).')

    def find(self, query):
        hits, q = [], re.sub(r'\s+', ' ', str(query)).strip()
        flags = self.mu.TEXT_DEHYPHENATE | self.mu.TEXT_MEDIABOX_CLIP
        for n in range(1, len(self.doc) + 1):
            pg = self.page(n)
            quads = pg.search_for(q, flags=flags)
            words = re.sub(r'\s+', ' ', pg.get_text('text', flags=flags))
            at = [m.start() for m in re.finditer(re.escape(q), words, re.I)]
            for i, r in enumerate(quads):
                ctx = words[max(0, at[i] - 90):at[i] + len(q) + 90] if len(at) == len(quads) else pg.get_textbox(r + (-120, -2, 120, 2)).replace('\n', ' ')
                hits.append(f'p.{n}, box {self.frac(n, r)}: …{ctx.strip()}…')
        if not hits: return f'"{q}" isn\'t in the PDF\'s text. (Text inside pictures can\'t be searched: look with view_pages.)'
        return f'{len(hits)} place{"s" if len(hits) > 1 else ""}' + (' (the first 60)' if len(hits) > 60 else '') + ':\n' + '\n'.join(hits[:60])

    def text(self, n):
        pg = self.page(n)
        out = f'[p.{n}]\n' + pg.get_text('text', sort=True).strip()
        try:
            for i, t in enumerate(pg.find_tables().tables):
                if t.row_count > 1 and t.col_count > 1: out += f'\n\nTable at box {self.frac(n, self.mu.Rect(t.bbox))}:\n' + t.to_markdown().strip()
        except Exception: pass
        return out

    def info(self):
        d, out = self.doc, []
        r = self.page(1).rect
        meta = {k: v for k, v in (d.metadata or {}).items() if v and k in ('title', 'author', 'subject', 'creator', 'producer', 'creationDate', 'modDate')}
        out.append(f'{len(d)} pages, {r.width:.0f} x {r.height:.0f} points. ' + '; '.join(f'{k}: {v}' for k, v in meta.items()))
        toc = d.get_toc()
        if toc: out.append('Outline:\n' + '\n'.join('  ' * (l - 1) + f'{t} (p.{p})' for l, t, p in toc[:200]))
        caps = self.captions()
        out.append('Figures, tables and algorithms (by their captions):\n' + '\n'.join(f'{c["kind"].capitalize()} {c["num"]}, p.{c["page"]}, {self.where(c)}: {c["text"][:140]}' for c in caps[:120]) if caps
                   else 'No figure or table captions were found in the text.')
        kinds, links = [], []
        for n in range(1, len(d) + 1):
            pg = self.page(n)
            imgs, draws = pg.get_image_info(), pg.get_drawings()
            if imgs or len(draws) > 20: kinds.append(f'p.{n}: ' + ', '.join(filter(None, [f'{len(imgs)} picture{"s" if len(imgs) > 1 else ""} ({", ".join(str(i["width"]) + "x" + str(i["height"]) for i in imgs[:6])}{", …" if len(imgs) > 6 else ""})' if imgs else '', f'{len(draws)} vector drawing commands' if len(draws) > 20 else ''])))
            links += [(n, l['uri']) for l in pg.get_links() if l.get('uri')]
            notes = [a.info.get('content', '') for a in pg.annots() or [] if a.info.get('content')]
            if notes: out.append(f'Annotations on p.{n}: ' + ' | '.join(x[:200] for x in notes[:10]))
        if kinds: out.append('Pictures and drawings:\n' + '\n'.join(kinds))
        else: out.append('No pictures or drawings' + ('; no text either.' if not any(self.page(n).get_text().strip() for n in range(1, min(len(d), 4) + 1)) else '.'))
        uris = list(dict.fromkeys(u for _, u in links))
        if uris: out.append('Links: ' + ', '.join(uris[:60]))
        if d.embfile_count(): out.append('Attachments: ' + ', '.join(d.embfile_names()))
        return '\n\n'.join(out)


# ---------- the MCP server (Claude Code) ----------
def mcp_config(pid, conv):
    """What Claude Code is started with to have these tools, for the paper being read."""
    return json.dumps({'mcpServers': {'pdf': {'type': 'stdio', 'command': sys.executable, 'args': ['-I', '-B', SELF, '--mcp', pid, conv], 'env': {'SCHOLAR_BRIDGE_HOME': HOME}}}})


def serve(pid, conv):
    lock = threading.Lock()

    def send(obj):
        with lock: sys.stdout.write(json.dumps(obj) + '\n'); sys.stdout.flush()

    def answer(mid, params):
        blocks, failed = call(params.get('name'), params.get('arguments'), pid, conv)
        content = [b if b['type'] == 'text' else {'type': 'image', 'mimeType': b['media_type'], 'data': base64.b64encode(b['data']).decode()} for b in blocks]
        send({'jsonrpc': '2.0', 'id': mid, 'result': {'content': content, 'isError': failed}})

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP): signal.signal(sig, lambda *a: (stop_all(), os._exit(0)))
    for line in sys.stdin:
        try: m = json.loads(line)
        except ValueError: continue
        mid, method, params = m.get('id'), m.get('method'), m.get('params') or {}
        if mid is None: continue   # a notification
        if method == 'initialize':
            v = params.get('protocolVersion')
            send({'jsonrpc': '2.0', 'id': mid, 'result': {'protocolVersion': v if isinstance(v, str) else '2025-06-18', 'capabilities': {'tools': {}}, 'serverInfo': {'name': 'pdf', 'version': '1'}}})
        elif method == 'tools/list':
            send({'jsonrpc': '2.0', 'id': mid, 'result': {'tools': [{'name': t['name'], 'description': t['description'], 'inputSchema': t['input_schema'], '_meta': {'anthropic/alwaysLoad': True}} for t in TOOLS]}})
        elif method == 'tools/call': threading.Thread(target=answer, args=(mid, params), daemon=True).start()
        elif method == 'ping': send({'jsonrpc': '2.0', 'id': mid, 'result': {}})
        else: send({'jsonrpc': '2.0', 'id': mid, 'error': {'code': -32601, 'message': 'no such method'}})
    stop_all()   # Claude Code ended (done, or the user pressed Stop): nothing is left running
    os._exit(0)


if __name__ == '__main__':
    if sys.argv[1:2] == ['--worker']: worker(sys.argv[2], int(sys.argv[3]))
    elif sys.argv[1:2] == ['--mcp']: serve(sys.argv[2], sys.argv[3])
    elif sys.argv[1:2] == ['--install']:
        try: ensure(); print('PDF libraries ready in ' + LIB)
        except Problem as e: sys.exit(str(e))
    else: sys.exit(__doc__)
