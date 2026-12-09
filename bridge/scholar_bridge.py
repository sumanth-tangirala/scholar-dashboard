#!/usr/bin/env python3
"""Scholar Dashboard <-> Claude Code bridge.

A small local server that lets the dashboard (the GitHub Pages site, or scholar.localhost) chat with Claude
through Claude Code on this laptop: one Claude Code session per paper, streamed back to the page.
Or, once bridge/api_setup.sh has stored an API key, through the Claude API (the chat panel's Code / API switch):
the bridge then keeps each conversation itself and gives Claude the same abilities as tools (web search and
fetch, the PDF, searching your library). A conversation can change engine midway: the other one is shown the
turns it missed. On both, pdf_tools.py is what Claude can do with the PDF: look at its pages and figures, search it,
run Python on it.
Claude can show the user any picture those tools made for it, in its answer ([[image <id>]]; GET /chat/pic).

Safety:
  * listens on 127.0.0.1 only, and answers only the dashboard's own origins;
  * every request except /health and /pair needs a pairing token, issued only after you click Allow in a
    macOS dialog on this laptop;
  * Claude runs with no shell, no connectors or plugins, and may read only files in this bridge's work folder
    (the paper PDFs and figures the dashboard sends); it may search and fetch from the web. PDFs are opened, and the
    Python it writes for them is run, only in a macOS sandbox: no network, no files but that PDF (see pdf_tools.py).
  * Tagging existing papers with a topic you approved (/topic/tag): the same, with add_topic.py.
  * Adding a paper (the dashboard's Add paper box, the browser extension, the MCP server: /paper/add): Claude only
    researches it, read-only, in the bridge's own copy of the repository (~/.scholar-bridge/repo); add_paper.py checks
    what it returns and commits and pushes just that row (and its link-preview page) from that copy. Your working copy
    is never touched. Papers asked for while one is being added wait their turn, one at a time.
  * The API key stays in ~/.scholar-bridge/config.json (readable by you alone); the page never sees it.
  * A copy of each uploaded paper's PDF and video (To review) is kept in ~/.scholar-bridge/uploads (/upload): a browser
    can lose its own (it wipes a site's storage when the disk runs low), and another device fetches it from here.
  * Describing an uploaded paper for its page (/paper/describe): Claude Code gets the paper's text and the interests
    and topics from the page, and has no tools at all (the paper is confidential: nothing is searched for); what it
    writes is kept in ~/.scholar-bridge/described until the page has it, and goes when the paper is removed.

Everything lives in ~/.scholar-bridge:  token, config.json, chats/<paper>.json (what the dashboard shows, the paper's
text, and an API conversation), work/ (Claude Code's working folder: papers/<paper>.pdf, attachments/), py/ (what its
Python saved), pictures/ (those its answers show), pylib/ (the Anthropic SDK), pdflib/ (the PDF libraries). The Claude Code sessions themselves are
ordinary ones: `cd ~/.scholar-bridge/work && claude --resume`.
"""
import base64, hashlib, json, os, re, secrets, shutil, socket, subprocess, sys, threading, time, urllib.request, uuid
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import add_paper, add_topic, pdf_tools
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get('SCHOLAR_BRIDGE_PORT', '7823'))
ORIGINS = {'https://www.sumanthtangirala.com', 'https://sumanthtangirala.com', 'http://scholar.localhost', 'http://localhost'}
EXTENSION = 'chrome-extension://mhfedfofciaejamdeikbedlfapmpfcpm'   # the browser extension (extension/: its manifest's key fixes this id)
ORIGINS |= {EXTENSION}
ORIGINS |= set(filter(None, os.environ.get('SCHOLAR_BRIDGE_ORIGINS', '').split(',')))   # a test copy of the site
HOME = os.path.expanduser(os.environ.get('SCHOLAR_BRIDGE_HOME', '~/.scholar-bridge'))   # override: a separate test copy
WORK = os.path.join(HOME, 'work')
CHATS = os.path.join(HOME, 'chats')
TOKEN_FILE = os.path.join(HOME, 'token')
UPLOADS = os.path.join(HOME, 'uploads')   # uploaded papers' PDFs and videos: <id>.pdf, <id>.video (+ .json: name, type)
DESCRIBED = os.path.join(HOME, 'described')   # what Claude wrote about each uploaded paper (/paper/describe): <id>.json
CONFIG_FILE = os.path.join(HOME, 'config.json')   # the API key (bridge/api_setup.sh) and which engine Chat uses
PYLIB = os.path.join(HOME, 'pylib')   # the Anthropic SDK, installed here by api_setup.sh (not into your Python)
SESSIONS_FILE = os.path.join(HOME, 'sessions.json')
NO_MCP = os.path.join(HOME, 'no-mcp.json')
MODELS = {'opus': 'opus', 'sonnet': 'sonnet', 'haiku': 'haiku'}
API_MODELS = {'opus': 'claude-opus-5-5', 'sonnet': 'claude-sonnet-5-5', 'haiku': 'claude-haiku-5-5'}
EFFORTS = {'low', 'medium', 'high', 'xhigh', 'max'}   # anything else: the default of Claude Code or of the model
VERSION = 14  # 2: /paper/add; 3: /topic/tag; 4: the Claude API engine (/engine); 5: copies of uploaded papers (/upload);
              # 6: papers to add wait in a queue (/paper/add?id=, /paper/adds), for the extension and the MCP server;
              # 7: lists (/lists: papers into or out of a list; /lists/changes; /paper/add takes lists);
              # 8: stars too (/papers/edit, the same as /lists with star; /papers/changes has both)
              # 9: side chats (/chat/side: a quick question about words in an answer, to Haiku, in its own conversation)
              # 10: an answer belongs to its conversation, not its paper: New chat and History while one is being written
              #     leave it writing in its own chat (conv in /chat, /chats, /chat/send and /chat/stop)
              # 11: Claude sees the PDF and works on it (pdf_tools.py), in both engines and in side chats; /chat says
              #     whether the PDF is here (pdf), and the page sends it whenever it isn't
              # 12: answers show pictures the tools made ([[image <id>]]: GET /chat/pic; /chat and done carry pics)
              # 13: a review paper's supplementary PDF (an upload of its own; the page tells Claude about it): a quote
              #     from it (supp) says so in the summaries of earlier turns
              # 14: a review paper's page: Claude describes an uploaded paper (/paper/describe: headline, summary,
              #     abstract, how it fits the interests), from its text alone, with no tools
UPLOAD_KINDS = {'pdf': 'application/pdf', 'video': 'video/mp4'}
UPLOAD_MAX = 4 << 30   # 4 GB

for d in (HOME, WORK, CHATS, os.path.join(WORK, 'papers'), os.path.join(WORK, 'attachments')):
    os.makedirs(d, exist_ok=True)
os.makedirs(UPLOADS, mode=0o700, exist_ok=True)
os.makedirs(DESCRIBED, mode=0o700, exist_ok=True)
if not os.path.exists(NO_MCP):
    with open(NO_MCP, 'w') as f: json.dump({'mcpServers': {}}, f)

_lock = threading.Lock()
_chat_lock = threading.RLock()   # a paper's chat files: which is the current one, and what's written to them
_running = {}   # the answers being written: run_key(paper id, its conversation) -> subprocess.Popen or ApiTurn (side chats: 'side:' + paper id)
_side_tid = {}   # paper id -> the side chat being answered (one at a time per paper)
_adds = {'jobs': [], 'proc': None, 'wake': threading.Event()}   # papers to add, in the order asked (the finished ones too,
# the last ADDS_KEPT); one is added at a time. The asker follows its job: GET /paper/add?id=<job>, or all of them: /paper/adds
ADDS_KEPT, ADDS_WAITING = 40, 25
_list_log = []   # lists and stars changed here lately, newest last: the dashboard applies the ones its copy of the database lacks


def log_lists(listed, source, added=()):
    """Remember a change to lists and stars ({changed: [{id, title, field, before, after}], created} from add_paper;
    papers just added into lists count as going from no list to theirs)."""
    rows = list((listed or {}).get('changed') or []) + [{'id': r['id'], 'title': r.get('title', ''), 'field': 'user_lists', 'before': '', 'after': r['user_lists']} for r in added if r.get('user_lists')]
    if not rows: return
    sets = lambda v: {n for n in v.split('|') if n}
    _list_log.append({'id': uuid.uuid4().hex[:12], 'at': time.time(), 'from': source, 'rows': rows,
                      'lists': sorted({n for r in rows if r.get('field', 'user_lists') == 'user_lists' for n in sets(r['before']) ^ sets(r['after'])}),   # the lists that changed
                      'created': (listed or {}).get('created') or []})
    del _list_log[:-40]


def changes_view(fields=None):
    """The changes, newest first; only those fields' rows (a dashboard from before stars reads every row as lists)."""
    out = []
    for c in reversed(_list_log):
        rows = [r for r in c['rows'] if not fields or r.get('field', 'user_lists') in fields]
        if rows: out.append({**c, 'rows': rows})
    return out
_topic = {'job': None, 'proc': None}   # the topic whose existing papers are being tagged; GET /topic/tag


def start_topic(name):
    job = {'id': uuid.uuid4().hex[:12], 'state': 'running', 'stage': 'Starting…', 'topic': name[:200], 'started': time.time()}
    _topic['job'] = job

    def stage(s): job['stage'] = s
    def run():
        try:
            out = add_topic.tag(name, cb=stage, on_proc=lambda p: _topic.__setitem__('proc', p))
            job.update(state='done', tagged=out['tagged'], group=out['group'])
        except add_paper.Stop as e:
            job.update(state='stopped', message=str(e))
        except Exception as e:
            job.update(state='error', message=(str(e) or 'failed')[-400:])
        finally:
            _topic['proc'] = None; job['ended'] = time.time()
    threading.Thread(target=run, daemon=True).start()
    return job


# ---------- a paper under review, described for its page (/paper/describe) ----------
# The page sends the paper's text, the confirmed interests (with their levels) and the confirmed topics; Claude Code
# answers with the paper's headline, summary, abstract and how it fits them, from that text alone: no tools at all
# (so no web: the paper is confidential), no session kept on disk. The answer is kept in described/<id>.json until the
# page has it (it saves it in the paper's encrypted record) and goes with the rest of the paper (/paper/forget).
_describe = {}   # upload id -> {'state': 'running' | 'error', 'message', 'proc', 'started'}
DESCRIBE_MD = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'describe_upload.md')
DESCRIBE_TEXT_MAX = 120_000
DESCRIBE_TIMEOUT = 600


def described_path(pid):
    return os.path.join(DESCRIBED, pid + '.json') if re.fullmatch(r'up-[0-9a-f]{12}', pid or '') else None


def clean_description(ans, interests, groups):
    """What Claude returned, checked: text fields as strings, interests and topics only from the lists it was given."""
    one = lambda k, n=4000: re.sub(r'[ \t]+', ' ', str(ans.get(k) or '')).strip()[:n]
    out = {k: one(k) for k in ('title', 'authors', 'venue', 'publishing_date', 'headline', 'notes')}
    out['abstract'], out['summary'] = one('abstract', 6000), one('summary', 3000)
    if not out['headline'] or not out['summary']: raise add_paper.Stop('Claude’s answer had no headline or summary.')
    names = {i['name'] for i in interests}
    mi = list(dict.fromkeys(m.strip() for m in (ans.get('matched_interests') or []) if isinstance(m, str) and m.strip() in names))
    st = ans.get('match_strengths') if isinstance(ans.get('match_strengths'), dict) else {}
    out['matched_interests'] = '|'.join(mi)
    out['match_strengths'] = '|'.join(f"{m}={st[m] if st.get(m) in ('about', 'partly', 'touches') else 'partly'}" for m in mi)
    gs = {g['name'] for g in groups}
    out['theme_groups'] = '|'.join(list(dict.fromkeys(g.strip() for g in (ans.get('theme_groups') or []) if isinstance(g, str) and g.strip() in gs and g.strip().lower() != 'other'))[:3])
    try: out['residual_score'] = str(max(-1, min(1, int(ans.get('residual_score') or 0))))
    except Exception: out['residual_score'] = '0'
    out['relevance_tier'] = ans.get('relevance_tier') if ans.get('relevance_tier') in ('definitely', 'probably', 'mildly') else 'mildly'
    out['anonymous'] = bool(ans.get('anonymous')) and not out['authors']
    out['at'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    return out


def describe_prompt(d, interests, groups):
    lines = ['<interests>'] + [f"- {i['name']} [{i['level']}]" + (f": {i['notes']}" if i.get('notes') else '') for i in interests] + ['</interests>', '', '<topics>']
    lines += [f"- {g['name']}" + (f": {g['description']}" if g.get('description') else '') for g in groups] + ['</topics>', '']
    title = re.sub(r'\s+', ' ', str(d.get('title') or '')).strip()[:300].replace('"', "'")
    lines += [f'<paper title-guess="{title}">', str(d.get('text') or '')[:DESCRIBE_TEXT_MAX], '</paper>', '',
              'Describe this paper as your instructions say, and answer with the JSON block only.']
    return '\n'.join(lines)


def start_describe(pid, d):
    """Claude describes an uploaded paper, in the background. d: {text, title, interests: [{name, level, notes}],
    groups: [{name, description}]} from the page."""
    def items(v, keys):
        out = []
        for x in (v if isinstance(v, list) else [])[:300]:
            if isinstance(x, dict) and str(x.get('name') or '').strip():
                out.append({k: re.sub(r'\s+', ' ', str(x.get(k) or '')).strip()[:600] for k in keys})
        return out
    interests = [i for i in items(d.get('interests'), ('name', 'level', 'notes')) if i['level'] in ('Core', 'Related', 'Peripheral')]
    groups = items(d.get('groups'), ('name', 'description'))
    job = {'state': 'running', 'started': time.time(), 'proc': None}
    _describe[pid] = job

    def run():
        try:
            with open(DESCRIBE_MD) as f: instructions = f.read()
            args = [claude_bin(), '-p', '--output-format', 'json', '--model', 'opus', '--system-prompt', instructions,
                    '--tools', '', '--strict-mcp-config', '--mcp-config', NO_MCP, '--setting-sources', '', '--no-session-persistence']
            env = dict(os.environ); env['PATH'] = os.path.dirname(claude_bin()) + ':' + env.get('PATH', '/usr/bin:/bin')
            proc = job['proc'] = subprocess.Popen(args, cwd=WORK, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, text=True)
            try: out, err = proc.communicate(describe_prompt(d, interests, groups), timeout=DESCRIBE_TIMEOUT)
            except subprocess.TimeoutExpired:
                proc.kill(); proc.communicate()
                raise add_paper.Stop('Claude took too long.')
            if job.get('stopped'): return
            try: result = json.loads(out or '{}').get('result') or ''
            except Exception: result = ''
            if not result: raise add_paper.Stop('Claude Code stopped' + (': ' + err.strip()[-200:] if err.strip() else '.'))
            m = re.search(r'```(?:json)?\s*(\{[\s\S]*\})\s*```', result) or re.search(r'(\{[\s\S]*\})', result)
            try: ans = json.loads(m.group(1)) if m else None
            except Exception: ans = None
            if not isinstance(ans, dict): raise add_paper.Stop('Claude’s answer couldn’t be read.')
            about = clean_description(ans, interests, groups)
            if job.get('stopped'): return
            write_json(described_path(pid), about, private=True)
            if _describe.get(pid) is job: del _describe[pid]
        except add_paper.Stop as e:
            job.update(state='error', message=str(e))
        except Exception as e:
            job.update(state='error', message=(str(e) or 'failed')[-300:])
        finally:
            job['proc'] = None
    threading.Thread(target=run, daemon=True).start()
    return job


def describe_view(pid):
    """Where describing this paper is: running, done (with what Claude wrote), error (with why), or none."""
    j = _describe.get(pid)
    if j and j['state'] == 'running': return {'state': 'running', 'since': j['started']}
    about = read_json(described_path(pid), None) if described_path(pid) else None
    if about: return {'state': 'done', 'about': about}
    if j: return {'state': 'error', 'message': j.get('message') or 'failed'}
    return {'state': 'none'}


def stop_describe(pid):
    j = _describe.pop(pid, None)
    if j:
        j['stopped'] = True
        if j.get('proc'):
            try: j['proc'].kill()
            except Exception: pass


def queue_add(text, star, title='', source='', lists=()):
    """A paper to add, after the ones already waiting (call with _lock held). The same input asked for again while it
    waits or runs (a second click) is the same job. Returns the job, or None when too many are waiting."""
    key = re.sub(r'\s+', ' ', text).strip().lower()
    for j in _adds['jobs']:
        if j['state'] in ('queued', 'running') and j['key'] == key:
            if star: j['star'] = True
            if lists and j['state'] == 'queued': j['lists'] = add_paper.clean_list_names(list(j.get('lists') or []) + list(lists))
            return j
    if sum(j['state'] == 'queued' for j in _adds['jobs']) >= ADDS_WAITING: return None
    job = {'id': uuid.uuid4().hex[:12], 'state': 'queued', 'stage': 'Waiting…', 'input': text, 'title': title[:300],
           'star': bool(star), 'lists': add_paper.clean_list_names(lists), 'from': source[:20], 'key': key, 'queued': time.time()}
    _adds['jobs'].append(job)
    done = [j for j in _adds['jobs'] if j['state'] not in ('queued', 'running')]
    for j in done[:max(0, len(done) - ADDS_KEPT)]: _adds['jobs'].remove(j)
    _adds['wake'].set()
    return job


def add_view(j):
    """A job as the asker sees it, with how many papers are ahead of it while it waits."""
    v = {k: x for k, x in dict(j).items() if k != 'key'}
    if j['state'] == 'queued':
        v['ahead'] = sum(1 for o in _adds['jobs'] if o['state'] in ('queued', 'running') and o['queued'] < j['queued'])
    return v


def add_job(jid): return next((j for j in _adds['jobs'] if j['id'] == jid), None)


def add_worker():
    """Adds the waiting papers one at a time, oldest first (add_paper resets the shared copy of the repository)."""
    while True:
        with _lock:
            job = next((j for j in _adds['jobs'] if j['state'] == 'queued'), None)
            if job: job.update(state='running', stage='Starting…', started=time.time())
        if not job:
            _adds['wake'].wait(); _adds['wake'].clear(); continue
        def stage(s, job=job): job['stage'] = s
        try:
            out = add_paper.add(job['input'], star=job['star'], lists=job.get('lists'), cb=stage, on_proc=lambda p: _adds.__setitem__('proc', p))
            job.update(state='done', added=out['added'], existing=out['existing'], titles=out.get('titles', {}), listed=out.get('listed'))
            log_lists(out.get('listed'), job['from'], out['added'])
        except add_paper.Stop as e:
            job.update(state='stopped', message=str(e))
        except Exception as e:
            if job.get('stopping'): job.update(state='stopped', message='Stopped.')
            else: job.update(state='error', message=(str(e) or 'failed')[-400:])
        finally:
            _adds['proc'] = None; job['ended'] = time.time()


def claude_bin():
    for p in (shutil.which('claude'), os.path.expanduser('~/.local/bin/claude'), '/opt/homebrew/bin/claude', '/usr/local/bin/claude'):
        if p and os.path.exists(p): return p
    return 'claude'


def read_json(path, default):
    try:
        with open(path) as f: return json.load(f)
    except Exception: return default


def write_json(path, obj, private=False):
    tmp = path + '.tmp'
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600 if private else 0o644)
    if private: os.fchmod(fd, 0o600)   # it holds the API key: readable by you alone from the first byte
    with os.fdopen(fd, 'w') as f: json.dump(obj, f)
    os.replace(tmp, path)


def config(): return read_json(CONFIG_FILE, {})


def engine():
    """What Chat runs on: the Claude API once a key is set up and chosen, else Claude Code."""
    c = config()
    return 'api' if c.get('api_key') and c.get('engine') == 'api' else 'code'


def token():
    try:
        with open(TOKEN_FILE) as f: return f.read().strip()
    except Exception: return ''


def safe_id(pid):
    return re.sub(r'[^A-Za-z0-9._-]', '_', pid or '')[:120]


def chat_file(pid): return os.path.join(CHATS, safe_id(pid) + '.json')


def load_chat(pid):
    return read_json(chat_file(pid), {'paper': pid, 'session': None, 'model': 'opus', 'messages': []})


# Side chats: every conversation's, in one file per paper, each tied to the answer it's about by that answer's
# timestamp (unique), so they come and go with their conversation (New chat, History) with nothing to move
def side_file(pid): return os.path.join(CHATS, safe_id(pid) + '.side.json')
def load_side(pid): return read_json(side_file(pid), {'threads': {}})


def side_view(pid, msgs):
    """This conversation's side chats, for the page (without the engines' own records)"""
    stamps, now, side = {m.get('ts') for m in msgs if m.get('role') == 'assistant'}, time.time(), load_side(pid)
    gone = [k for k, t in side['threads'].items() if t.get('deleted') and now - t['deleted'] > 86400]   # Undo is long past
    if gone:
        for k in gone:
            pdf_tools.prune(pid, side_conv(side['threads'][k]), [])   # (its pictures go with it)
            del side['threads'][k]
        write_json(side_file(pid), side)
    return sorted(({'id': k, 'anchor': t['anchor'], 'messages': t['messages'], 'created': t.get('created', 0)}
                   for k, t in side['threads'].items() if t.get('messages') and not t.get('deleted') and t['anchor'].get('ts') in stamps),
                  key=lambda t: t['created'])


def side_conv(t): return 'side-' + str(t.get('created', 0))   # what the PDF tools know a side chat by


def answer_texts(msgs): return [m.get('text') or '' for m in msgs if m.get('role') == 'assistant']


def side_intro(c, t):
    """What a side chat is given first: the paper, the main conversation up to the answer asked about, the words"""
    msgs = c.get('messages') or []
    at = next((i for i, m in enumerate(msgs) if m.get('ts') == t['anchor']['ts']), len(msgs) - 1)
    lines = []
    for m in msgs[:at + 1]:
        if m.get('role') == 'user':
            if m.get('auto'): continue
            about = ''.join(f'[about {"supp " if q.get("supp") else ""}p.{q["page"]} "{q.get("text", "")}"] ' if q.get('page') else f'[about its words "{q.get("text", "")}"] ' for q in m.get('quotes') or [])
            lines.append('User: ' + about + (m.get('text') or ('(a figure)' if m.get('images') else '')))
        else:
            lines.append('Main chat: ' + (m.get('text') or ''))
    convo = '\n\n'.join(lines)
    if len(convo) > 60000: convo = '[earlier turns left out]\n\n' + convo[-60000:]   # its end holds the answer asked about
    parts = ['<paper>\n' + c['paper_text'] + '\n</paper>'] if c.get('paper_text') else []
    return parts + ['<main-chat>\n' + convo + '\n</main-chat>', '<selected>\n' + t['anchor']['text'] + '\n</selected>']


def code_stream(proc, emit):
    """A Claude Code reply as it's written (stream-json): the text so far goes to the page; returns (text, result)"""
    text, result = '', None
    for line in proc.stdout:
        try: e = json.loads(line)
        except Exception: continue
        t = e.get('type')
        if t == 'stream_event':
            ev = e.get('event') or {}
            if ev.get('type') == 'content_block_delta' and (ev.get('delta') or {}).get('type') == 'text_delta':
                chunk = ev['delta'].get('text', ''); text += chunk; emit({'t': 'text', 'v': chunk})
            elif ev.get('type') == 'content_block_start' and (ev.get('content_block') or {}).get('type') in ('tool_use', 'server_tool_use'):
                emit({'t': 'tool', 'v': str(ev['content_block'].get('name') or '').replace('mcp__pdf__', '')})
            elif ev.get('type') == 'message_start' and text and not text.endswith('\n\n'):
                text += '\n\n'; emit({'t': 'text', 'v': '\n\n'})   # a new assistant message after a tool call
        elif t == 'result':
            result = e
    proc.wait()
    return text, result


# A conversation is known by its id (conv), wherever its file is: current or, after New chat or History, an earlier
# one. The page makes the id up for a new chat, and the first message sent brings it here.
def run_key(pid, conv): return f'{pid}:{conv}'
def is_running(pid, c): return bool(c.get('conv')) and run_key(pid, c['conv']) in _running


def conv_path(pid, conv):
    """The file that holds this conversation (None: there's none, e.g. the paper was removed)."""
    if not conv: return None
    if load_chat(pid).get('conv') == conv: return chat_file(pid)
    base = safe_id(pid)
    for f in os.listdir(CHATS):
        if f.startswith(base + '.') and f.endswith('.json') and f[len(base) + 1:-5].isdigit() and read_json(os.path.join(CHATS, f), {}).get('conv') == conv:
            return os.path.join(CHATS, f)
    return None


def save_conv(pid, c):
    with _chat_lock:
        path = conv_path(pid, c.get('conv'))
        if path: write_json(path, c)
        return bool(path)


def stop_paper(pid):
    for k, p in list(_running.items()):
        if (k == 'side:' + pid or k.startswith(pid + ':')) and p: p.terminate()


def archive_current(pid):
    """Keep the current conversation as an earlier one (a unique name, so nothing is ever overwritten)."""
    ts = int(time.time())
    while os.path.exists(chat_file(pid)[:-5] + f'.{ts}.json'): ts += 1
    os.replace(chat_file(pid), chat_file(pid)[:-5] + f'.{ts}.json')


def chat_list(pid):
    """This paper's conversations: the current one and earlier ones (kept when you start a new chat)."""
    base, out = safe_id(pid), []
    for f in os.listdir(CHATS):
        if f == base + '.json': key = 'current'
        elif f.startswith(base + '.') and f.endswith('.json') and f[len(base) + 1:-5].isdigit(): key = f[len(base) + 1:-5]
        else: continue
        c = read_json(os.path.join(CHATS, f), {})
        msgs = c.get('messages') or []
        if not msgs: continue
        first = next((m.get('text') for m in msgs if m.get('role') == 'user' and m.get('text')), '') or 'Figure or passage'
        out.append({'id': key, 'title': first[:140], 'count': len(msgs), 'updated': msgs[-1].get('ts') or 0, 'conv': c.get('conv') or '', 'running': is_running(pid, c)})
    return sorted(out, key=lambda c: -c['updated'])


def upload_path(pid, kind, meta=False):
    """Where the copy of an uploaded paper's file is kept (None for anything but an uploaded paper's id)."""
    if not re.fullmatch(r'up-[0-9a-f]{12}', pid or '') or kind not in UPLOAD_KINDS: return None
    return os.path.join(UPLOADS, f'{pid}.{kind}' + ('.json' if meta else ''))


def upload_list():
    """What the Mac keeps: {id: {kind: {name, size}}}"""
    out = {}
    for f in os.listdir(UPLOADS):
        m = re.fullmatch(r'(up-[0-9a-f]{12})\.(pdf|video)', f)
        if m:
            meta = read_json(os.path.join(UPLOADS, f + '.json'), {})
            out.setdefault(m.group(1), {})[m.group(2)] = {'name': meta.get('name', ''), 'size': os.path.getsize(os.path.join(UPLOADS, f))}
    return out


def forget_paper(pid):
    """Everything kept for a paper: its chats, the PDF and figure copies, the copies of its uploaded files, and Claude
    Code's own transcripts of them."""
    base = safe_id(pid)
    if not base: return 0
    sessions, gone = set(), 0
    for kind in UPLOAD_KINDS:
        for path in (upload_path(pid, kind), upload_path(pid, kind, meta=True)):
            if path and os.path.exists(path): os.remove(path); gone += 1
    stop_describe(pid)
    if described_path(pid) and os.path.exists(described_path(pid)): os.remove(described_path(pid)); gone += 1
    for t in load_side(pid)['threads'].values():
        if re.fullmatch(r'[0-9a-f-]{36}', t.get('session') or ''): sessions.add(t['session'])
    if os.path.exists(side_file(pid)): os.remove(side_file(pid)); gone += 1
    for f in os.listdir(CHATS):
        if f == base + '.json' or (f.startswith(base + '.') and f.endswith('.json') and f[len(base) + 1:-5].isdigit()):
            s = read_json(os.path.join(CHATS, f), {}).get('session')
            if s and re.fullmatch(r'[0-9a-f-]{36}', s): sessions.add(s)
            os.remove(os.path.join(CHATS, f)); gone += 1
    for path in [os.path.join(WORK, 'papers', base + '.pdf')] + [os.path.join(WORK, 'attachments', f) for f in os.listdir(os.path.join(WORK, 'attachments')) if f.startswith(base + '-')]:
        if os.path.exists(path): os.remove(path); gone += 1
    gone += pdf_tools.forget(pid)
    projects = os.path.expanduser('~/.claude/projects')
    for d in (os.listdir(projects) if os.path.isdir(projects) else []):
        for s in sessions:
            for path in (os.path.join(projects, d, s + '.jsonl'), os.path.join(projects, d, s)):
                if os.path.isfile(path): os.remove(path); gone += 1
                elif os.path.isdir(path): shutil.rmtree(path, ignore_errors=True); gone += 1
    return gone


WHO = {'extension': 'The Scholar Dashboard extension in your browser wants to add papers through Claude Code on this Mac.',
       'mcp': 'Scholar Dashboard\'s MCP server (for Claude Code and Claude Desktop) wants to add papers through Claude Code on this Mac.'}


def ask_permission(code, who=''):
    """A native dialog on this laptop: the only way to get a token."""
    what = WHO.get(who, 'Scholar Dashboard wants to chat with Claude through Claude Code on this Mac.')
    shown = {'extension': 'Code shown in your browser', 'mcp': ''}.get(who, 'Code shown in the page')
    script = (f'display dialog "{what}' + (f'\\n\\n{shown}: {code}' if shown and code else '') + '" with title "Scholar Dashboard" buttons {"Don\'t Allow", "Allow"} '
              'default button "Allow" cancel button "Don\'t Allow" with icon note giving up after 60')
    try:
        r = subprocess.run(['osascript', '-e', script], capture_output=True, text=True, timeout=70)
        return r.returncode == 0 and 'Allow' in r.stdout and 'gave up:true' not in r.stdout
    except Exception:
        return False


# What Claude can add to the user's notes on the paper (the app turns these blocks into notes, highlights and comments)
NOTES = """Notes, highlights and comments: you can add them to the user's notes on this paper. Do it when they ask, in any words ("highlight the assumptions", "comment on where the proof is weak", "put this in my notes", "flag what I should check in section 4"), or when what they asked you to do is to mark up the paper. While answering ordinary questions, don't add anything; you may offer to. The app adds them as soon as your answer ends, marked as yours, and the user can undo them. Write each as its own fenced block, exactly like these:
```note
A note, in Markdown (you may cite with [[p.N "..."]]).
```
```highlight p.N color "exact words"```
```comment p.N "exact words"
The comment, in Markdown: a sentence or a few.
```
A comment goes on the user's highlight of those words if they have one, else it underlines them; put a color before its quote (```comment p.N color "exact words"```) to highlight them too. color is one of orange, yellow, green, blue, red, purple; <context> says what each means to this user, so choose by meaning. The quoted words follow the citation rules: verbatim, contiguous, a phrase to a sentence, from that page. Highlight the few passages that matter, not whole paragraphs. Never put a block inside a list or table; outside the blocks, say in a sentence or two what you added. Don't repeat what <context> shows is already there (items marked "added by you" are yours). You can't edit or delete existing notes, highlights or comments; if asked, say so and suggest the change."""

# The PDF itself (pdf_tools.py's tools, the same on both engines)
PDF = """The PDF: you have the paper's PDF itself, not just its text, and can do anything with it. view_pages shows pages as they look; zoom shows a figure, table or any part of a page up close; find_text and page_text search and read it; pdf_info lists its figures, tables, outline and links; run_python runs Python on it, for anything else (a vector plot's exact data, digitizing or measuring a plot, embedded images, computing on a table). <paper> has no figures, and loses table layout and some equations: before saying anything that depends on one, look at it, without being asked and without asking first. Never infer what a figure shows from its caption, and never say you can't see or render the PDF unless a tool has just failed, in which case say what failed. Say when a number is read off a plot (approximate) rather than printed in the paper. All of these also work on another paper's PDF: pass its library id, or its https address, as paper.

Showing pictures: the user sees only your answer, not what the tools show you. To show them a picture a tool gave you, put [[image ID]] on a line of its own where it belongs in your answer, with the ID from the "[picture ID]" just before that picture in the tool's result. The app shows the picture there, labelled with its figure and page, and the user can enlarge it. Show one when seeing it makes your point clearer, and say what to look at in it: the figure or table you're explaining (zoomed to the part that matters, rather than a whole page), or a plot you made with run_python (label its axes; the app marks it as made by you). Don't show every page you looked at, and never write as if a picture were shown without its [[image ID]]. A picture you didn't show in the answer it was made for isn't kept: to show it later, make it again. Pictures can't go into notes, highlights or comments."""

# A side chat: the user selected words in one of the main chat's answers and asks a cheaper model what they mean
SIDE_MODEL = 'haiku'
SIDE_SYSTEM = """You are a quick helper inside the user's paper-reading app. The user is reading a paper (its text is in <paper>, page-marked) and talking about it with another assistant, the main chat (in <main-chat>). They selected words from one of its answers (in <selected>) and opened this side chat to understand what it meant.

Explain what they ask about those words, in the context of that answer and the paper: plainly and briefly (a few sentences or a short list), defining terms and notation, with a small concrete example when it helps. Focus on what they asked; don't redo the whole answer. If the main chat's answer looks wrong or unclear on this point, say so. You may cite the paper as [[p.N "exact words from the paper"]] (verbatim, contiguous, a phrase to a sentence; the app shows it as a small clickable pill, so each sentence must read fine without it). Use Markdown and $math$ / $$math$$. The panel is narrow: no tables wider than three short columns.

If the question is about a figure, plot, table or equation, look at it (zoom, view_pages; run_python for exact numbers) rather than guessing from the text; otherwise just answer, without tools. When seeing part of a figure would help, show it: put [[image ID]] on a line of its own, with the ID from the "[picture ID]" before that picture in the tool's result, and the app shows it to the user.{profile}"""

SYSTEM = """You are a research assistant inside the user's paper-reading app. The user is reading one paper; its full text is given in <paper> in the conversation (page-marked).{images_how}

{pdf}

Each message may start with <context>: the user's current highlights, comments and notes on this paper (they change as they read), their research interests, and sometimes other papers they @-mentioned. Use them; don't repeat them back.

Citing the paper: whenever you point to something in the paper, cite it with its exact words in this form: [[p.N "exact words from the paper"]] (N = page). The quote must be contiguous and verbatim (no ellipses, no paraphrase), a phrase to a sentence long, with symbols as they appear in the text. The app shows each citation only as a small clickable pill (page number and a few words), so the reader cannot read its words: it is a footnote marker, never part of your prose. Every sentence, list item and table cell must say everything on its own, as if the citation were deleted; put the citation right after the claim it supports. Wrong: "Predicates live on [[p.2 "the low-dimensional state space"]]" (reads as "Predicates live on p.2 the low-dime…"). Right: "Predicates are defined over a low-dimensional state space [[p.2 "the low-dimensional state space"]]." A citation never replaces words, and a table cell never consists of only a citation. Tables are where this slips most: wrong "| $\\phi$ | The sensor. It [[p.4 "is the observation function"]]. |", right "| $\\phi$ | The sensor: maps the true state to what the sensors observe [[p.4 "is the observation function"]]. |". Before sending, reread each sentence with its citations removed; if any is incomplete, rewrite it. Use [[p.N "..."]] only for the paper being read (its pills jump within it); cite other papers, including ones the user @-mentions, in plain text by title or author, with a page if useful.

Other papers: {library_how} If more than one could fit, ask them with a short numbered list of titles. Once you know which paper(s) they mean, reply with only one line per paper, ```paper <id>```, and nothing else: the app then sends you that paper's text and the user's own notes on it, and you continue answering their question. Papers they @-mention arrive the same way, in <other-paper>.

{notes}

Be direct and concise; use Markdown and $math$ / $$math$$. The chat is a narrow side panel (often under 400px): keep tables to about three columns of short cells, and put citations in the text after the table rather than inside its cells. Say when something is your inference rather than in the paper.{web}{profile}"""

# How each engine gives Claude the PDF, the user's images and library, and the web
SYSTEM_CODE = {
    'images_how': ' Images the user attaches are saved under ./attachments/ and named in their message (Read them).',
    'library_how': 'the user\'s library is in ./library.tsv (tab-separated, one paper per line: id, title, authors, date, venue, topics, one-line summary, and flags such as starred, read, notes). When they refer to another paper by description ("the Ames backup-CBF paper", "the conformal STL one I read last month"), search that file with Grep (try a few keywords) to identify it.',
    'web': ''}
SYSTEM_API = {
    'images_how': ' Images the user attaches come with their message.',
    'library_how': 'search_library searches the user\'s library (one paper per line: id, title, authors, date, venue, topics, one-line summary, and flags such as starred, read, notes). When they refer to another paper by description ("the Ames backup-CBF paper", "the conformal STL one I read last month"), search it (try a few keywords) to identify it.',
    'web': ' When you use the web, link the pages you relied on inline as Markdown links.'}

LIBRARY_TOOL = {
    'name': 'search_library',
    'description': 'Search the user\'s paper library: every paper in their dashboard, one per line, tab-separated: id, title, authors, date, venue, topics, one-line summary, and flags (starred, read, lists, has my notes, opened <date>, added <date>, uploaded for review). Use it when the user refers to another paper by description, to find its id. It returns the header and up to 15 lines, those matching the most query words first (case-insensitive substring match on the whole line). Try other keywords (an author surname, title words, a topic, a venue or year) if the first search misses.',
    'input_schema': {'type': 'object', 'properties': {'query': {'type': 'string', 'description': 'Keywords, e.g. "ames backup cbf" or "conformal stl 2026"'}}, 'required': ['query'], 'additionalProperties': False},
    'strict': True}

def main_system(engine, profile=''):
    return SYSTEM.format(**(SYSTEM_API if engine == 'api' else SYSTEM_CODE), notes=NOTES, pdf=PDF, profile=profile)


def prompt_update(told, system):
    """A conversation keeps the system prompt it began with (Claude Code and the API both hold it to that), so when the
    prompt here has changed since, it's told once, in a message: (the version to remember, what to say or '')."""
    v = hashlib.sha256(system.encode()).hexdigest()[:12]
    if told == v: return v, ''
    return v, ('<app-update>\nThe app has changed since this conversation began. These are your instructions now; they replace the ones you were given. If you said earlier '
               'that you couldn\'t do something they say you can (such as looking at the PDF), that has been fixed: do it now when it helps.\n\n' + system + '\n</app-update>')


CODE_TOOLS = ['Read', 'Grep', 'Glob', 'WebSearch', 'WebFetch']


def code_start(pid, conv, model, system, tools, session, fresh, effort=None):
    """Claude Code for one message: these built-in tools (its files: the work folder only) and the PDF ones."""
    args = [claude_bin(), '-p', '--output-format', 'stream-json', '--verbose', '--include-partial-messages',
            '--model', MODELS[model], '--system-prompt', system, *(['--effort', effort] if effort in EFFORTS else []),
            '--tools', *(tools or ['']),
            '--allowedTools', *[t + '(./**)' if t in ('Read', 'Grep', 'Glob') else t for t in tools], 'mcp__pdf',
            '--disallowedTools', 'Read(./papers/**)',   # (it would need a PDF program this Mac may not have: the PDF tools do it)
            '--strict-mcp-config', '--mcp-config', pdf_tools.mcp_config(pid, conv), '--setting-sources', '',
            ('--session-id' if fresh else '--resume'), session]
    env = dict(os.environ, ENABLE_TOOL_SEARCH='false', MAX_MCP_OUTPUT_TOKENS='60000')   # the PDF tools are there from the start, and their pictures come whole
    env['PATH'] = os.path.dirname(claude_bin()) + ':' + env.get('PATH', '/usr/bin:/bin')
    return subprocess.Popen(args, cwd=WORK, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)


def api_tools(model):
    basic = model == 'haiku'   # Haiku takes the web tools without dynamic filtering
    return [{'type': 'web_search_20250305' if basic else 'web_search_20260209', 'name': 'web_search', 'max_uses': 5},
            {'type': 'web_fetch_20250910' if basic else 'web_fetch_20260209', 'name': 'web_fetch', 'max_uses': 5, 'max_content_tokens': 40000},
            LIBRARY_TOOL] + pdf_tools.TOOLS


def earlier_turns(msgs):
    """Turns of this conversation that the other engine answered (the user switched Code / API midway)."""
    out = []
    for i, m in enumerate(msgs):
        if m.get('role') == 'user':
            if i + 1 >= len(msgs) or msgs[i + 1].get('role') != 'assistant': continue   # got no answer (failed or declined)
            about = ''.join(f'[about {"supp " if q.get("supp") else ""}p.{q["page"]} "{q.get("text", "")}"] ' if q.get('page') else f'[about your words "{q.get("text", "")}"] ' for q in m.get('quotes') or [])
            said = '(sent the papers you asked for)' if m.get('auto') else (m.get('text') or ('(a figure)' if m.get('images') else ''))
            out.append('User: ' + about + said)
        else:
            out.append('You: ' + (m.get('text') or ''))
    if not out: return ''
    return ('<earlier>\nEarlier turns of this conversation that ran in another session (the user switched between Claude Code and the Claude API), so you haven\'t seen them; they come before this message:\n\n'
            + '\n\n'.join(out) + '\n</earlier>')


_sdk = {}
def anthropic_sdk():
    """The Anthropic SDK (from ~/.scholar-bridge/pylib) and a client with the stored key, made again if the key changes."""
    key = config().get('api_key', '')
    if _sdk.get('key') != key:
        if PYLIB not in sys.path: sys.path.insert(0, PYLIB)
        import anthropic
        _sdk.update(key=key, mod=anthropic, client=anthropic.Anthropic(api_key=key))
    return _sdk['mod'], _sdk['client']


def api_error(anthropic, e):
    if isinstance(e, anthropic.AuthenticationError): return 'the API key was refused. Set it up again: bash bridge/api_setup.sh'
    if isinstance(e, anthropic.RateLimitError): return 'rate-limited; try again in a minute.'
    if isinstance(e, anthropic.APIStatusError) and e.status_code >= 500: return f'the API is busy ({e.status_code}); try again shortly.'
    if isinstance(e, anthropic.APIStatusError): return e.message
    if isinstance(e, anthropic.APIConnectionError): return 'couldn\'t reach the API (is this Mac online?).'
    return str(e) or type(e).__name__


def hydrate(msgs):
    """The stored conversation as sent: images and PDF pages are kept as files under work/ and stored as '@<path>'."""
    def fix(b):
        if not isinstance(b, dict): return b
        s = b.get('source')
        if isinstance(s, dict) and str(s.get('data', '')).startswith('@'):
            path = os.path.join(WORK, 'attachments', os.path.basename(s['data'][1:]))
            try:
                with open(path, 'rb') as f: return {**b, 'source': {**s, 'data': base64.b64encode(f.read()).decode()}}
            except OSError: return {'type': 'text', 'text': '(an attachment that is no longer kept)'}
        if b.get('type') == 'tool_result' and isinstance(b.get('content'), list):
            return {**b, 'content': [fix(x) for x in b['content']]}
        return b
    return [{**m, 'content': [fix(b) for b in m['content']]} if isinstance(m['content'], list) else m for m in msgs]


def echo(blocks):
    """A reply as it goes back into the conversation. If the model declined midway and the API's fallback model took
    over (a 'fallback' block), the first model's own blocks before that point are left out, as the API requires."""
    out = []
    for b in blocks:
        d = b.to_dict(mode='json')
        d.pop('parsed_output', None)   # the SDK's own field, not the API's
        out.append(d)
    last = max((i for i, b in enumerate(out) if b.get('type') == 'fallback'), default=-1)
    if last < 0: return out
    answered = {b.get('tool_use_id') for b in out[:last] if b.get('type', '').endswith('_tool_result')}
    keep = lambda b: b['type'] == 'text' or b['type'].endswith('_tool_result') or (b['type'] == 'server_tool_use' and b.get('id') in answered)
    return [b for b in out[:last] if keep(b)] + out[last + 1:]


def search_library(query):
    try:
        with open(os.path.join(WORK, 'library.tsv'), encoding='utf-8') as f: lines = f.read().splitlines()
    except OSError:
        return 'The library isn\'t available yet (the page sends it when the chat opens).'
    head, rows = (lines[0], lines[1:]) if lines else ('', [])
    words = [w for w in re.findall(r'\w+', query.lower()) if len(w) > 1]
    scored = sorted(((sum(w in r.lower() for w in words), i) for i, r in enumerate(rows)), key=lambda x: (-x[0], x[1]))
    hits = [rows[i] for n, i in scored[:15] if n]
    return head + '\n' + '\n'.join(hits) if hits else f'No paper matches "{query}". Try other keywords.'


def pdf_tool(name, inp, pid, conv, turn):
    """One of the PDF tools, as an API tool result's content: (blocks, failed). Pictures are kept as files, so the
    conversation can be sent again as it was."""
    blocks, failed = pdf_tools.call(name, inp, pid, conv, stopped=lambda: turn.stopped)
    out = []
    for b in blocks:
        if b['type'] == 'text': out.append(b); continue
        fn = f'{safe_id(pid)}-{uuid.uuid4().hex[:12]}.{b["media_type"].split("/")[1]}'
        with open(os.path.join(WORK, 'attachments', fn), 'wb') as f: f.write(b['data'])
        out.append({'type': 'image', 'source': {'type': 'base64', 'media_type': b['media_type'], 'data': '@' + fn}})
    return out, failed


def run_tool(b, pid, conv, turn):
    """One of the bridge's own tools that Claude called; a failure goes back to Claude as an error it can act on."""
    inp, failed = b.input if isinstance(b.input, dict) else {}, False
    try:
        if b.name == 'search_library' and isinstance(inp.get('query'), str) and inp['query'].strip():
            content = search_library(inp['query'])
        elif b.name in pdf_tools.NAMES:
            content, failed = pdf_tool(b.name, inp, pid, conv, turn)
        else:
            raise ValueError(f'Unknown tool or input: {b.name} {json.dumps(inp)[:200]}')
        return {'type': 'tool_result', 'tool_use_id': b.id, 'content': content, **({'is_error': True} if failed else {})}
    except Exception as e:
        return {'type': 'tool_result', 'tool_use_id': b.id, 'content': str(e)[:500] or type(e).__name__, 'is_error': True}


def run_tools(msg, pid, conv, turn):
    """Every tool a reply called, at once (a few pictures take as long as one), answered in their order."""
    calls = [b for b in msg.content if b.type == 'tool_use']
    out = [None] * len(calls)
    def one(i): out[i] = run_tool(calls[i], pid, conv, turn)
    ts = [threading.Thread(target=one, args=(i,), daemon=True) for i in range(len(calls))]
    for t in ts: t.start()
    for t in ts: t.join()
    return out


class ApiTurn:
    """A reply being written through the API: stoppable like a Claude Code process (Stop, or the paper forgotten)."""
    def __init__(self): self.stopped, self.stream = False, None

    def terminate(self):
        self.stopped = True
        s = self.stream
        if s:   # wake the thread waiting for the next bytes (closing the response from here doesn't); it then closes it
            try: socket.socket.shutdown(s.response.extensions['network_stream'].get_extra_info('socket'), socket.SHUT_RDWR)
            except Exception: pass


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, fmt, *args):
        pass

    # ---- plumbing ----
    def origin_ok(self):
        # The dashboard's own pages; or a request with no Origin that no web page made: the browser extension's GETs
        # (Chrome sends no Origin there, and Sec-Fetch-Site: none). A web page's requests always say where they're from:
        # Origin on its fetches, Sec-Fetch-Site: cross-site on its images and links (which can't carry the token anyway).
        o = self.headers.get('Origin')
        return o in ORIGINS if o is not None else self.headers.get('Sec-Fetch-Site', 'none') == 'none'

    def cors(self):
        o = self.headers.get('Origin', '')
        if o in ORIGINS:
            self.send_header('Access-Control-Allow-Origin', o)
            self.send_header('Access-Control-Allow-Headers', 'content-type, authorization, x-file-type')
            self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
            self.send_header('Access-Control-Allow-Private-Network', 'true')
            self.send_header('Vary', 'Origin')

    def reply(self, status, obj):
        body = json.dumps(obj).encode()
        self.send_response(status); self.cors()
        self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(body)))
        self.end_headers(); self.wfile.write(body)

    def body(self):
        n = int(self.headers.get('Content-Length') or 0)
        return json.loads(self.rfile.read(n) or b'{}') if n else {}

    def authed(self):
        t = token()
        return bool(t) and secrets.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + t)

    def do_OPTIONS(self):
        self.send_response(204 if self.origin_ok() else 403); self.cors()
        self.send_header('Content-Length', '0'); self.end_headers()

    def do_GET(self):
        if not self.origin_ok(): return self.reply(403, {'error': 'origin'})
        path, _, q = self.path.partition('?')
        params = dict(p.split('=', 1) for p in q.split('&') if '=' in p)
        if path == '/health':
            if not self.authed(): return self.reply(200, {'ok': True, 'version': VERSION, 'paired': False})
            return self.reply(200, {'ok': True, 'version': VERSION, 'paired': True, 'engine': engine(), 'api': bool(config().get('api_key'))})
        if not self.authed(): return self.reply(401, {'error': 'not paired'})
        if path == '/chats':
            return self.reply(200, {'chats': chat_list(urllib.request.unquote(params.get('paper', '')))})
        if path == '/paper/add':   # one paper you asked for (?id=); without an id, the one being added, else the last asked for
            with _lock:
                j = add_job(params.get('id', '')) if params.get('id') else (next((x for x in _adds['jobs'] if x['state'] == 'running'), None) or (_adds['jobs'][-1] if _adds['jobs'] else None))
                return self.reply(200 if j or not params.get('id') else 404, {'job': j and add_view(j)})
        if path == '/paper/adds':   # every paper asked for lately, newest first (waiting, being added, and finished)
            with _lock: return self.reply(200, {'jobs': [add_view(j) for j in reversed(_adds['jobs'])]})
        if path == '/uploads':   # which uploaded papers' files the Mac keeps
            return self.reply(200, {'uploads': upload_list()})
        if path == '/upload':   # one of them, back to a browser that lost its own (or never had it)
            pid, kind = urllib.request.unquote(params.get('paper', '')), params.get('kind', '')
            f = upload_path(pid, kind)
            if not f or not os.path.exists(f): return self.reply(404, {'error': 'not kept'})
            meta = read_json(upload_path(pid, kind, meta=True), {})
            self.send_response(200); self.cors()
            self.send_header('Content-Type', meta.get('type') or UPLOAD_KINDS[kind]); self.send_header('Content-Length', str(os.path.getsize(f)))
            self.send_header('X-File-Name', urllib.request.quote(meta.get('name', ''))); self.send_header('Access-Control-Expose-Headers', 'X-File-Name')
            self.send_header('Cache-Control', 'no-store'); self.end_headers()
            with open(f, 'rb') as fh:
                try: shutil.copyfileobj(fh, self.wfile, 1 << 20)
                except (BrokenPipeError, ConnectionResetError): pass
            return
        if path == '/paper/describe':   # an uploaded paper being described (or done): ?paper=<id>
            pid = urllib.request.unquote(params.get('paper', ''))
            if not described_path(pid): return self.reply(400, {'error': 'only uploaded papers'})
            return self.reply(200, describe_view(pid))
        if path == '/topic/tag':
            return self.reply(200, {'job': _topic['job']})
        if path == '/lists/changes':   # lists changed here lately, newest first
            return self.reply(200, {'changes': changes_view({'user_lists'})})
        if path == '/papers/changes':   # lists and stars
            return self.reply(200, {'changes': changes_view()})
        if path == '/chat/pic':   # a picture an answer shows (made by the PDF tools for this paper)
            got = pdf_tools.picture(urllib.request.unquote(params.get('paper', '')), params.get('id', ''))
            if not got: return self.reply(404, {'error': 'not kept'})
            meta, f = got
            with open(f, 'rb') as fh: data = fh.read()
            self.send_response(200); self.cors()
            self.send_header('Content-Type', 'image/png' if meta.get('type') == 'image/png' else 'image/jpeg'); self.send_header('Content-Length', str(len(data)))
            self.send_header('X-Content-Type-Options', 'nosniff'); self.send_header('Cache-Control', 'private, max-age=86400')
            self.send_header('X-Pic', json.dumps({k: v for k, v in meta.items() if k in ('kind', 'page', 'box', 'label', 'src', 'w', 'h')}))
            self.send_header('Access-Control-Expose-Headers', 'X-Pic'); self.end_headers()
            try: self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError): pass
            return
        if path == '/chat':
            pid = urllib.request.unquote(params.get('paper', ''))
            c = load_chat(pid)
            side = side_view(pid, c['messages'])
            # fresh: the bridge doesn't have this conversation's paper yet (the page then sends its text and PDF)
            return self.reply(200, {'messages': c['messages'], 'model': c.get('model', 'opus'), 'conv': c.get('conv') or '', 'running': is_running(pid, c), 'fresh': not c.get('paper_text'), 'pdf': pdf_tools.has(pid),
                                    'engine': engine(), 'api': bool(config().get('api_key')),
                                    'side': side, 'side_running': _side_tid.get(pid) if ('side:' + pid) in _running else None,
                                    'pics': pdf_tools.pictures(pid, answer_texts(c['messages']) + [x for t in side for x in answer_texts(t['messages'])])})
        return self.reply(404, {'error': 'not found'})

    def do_POST(self):
        if not self.origin_ok(): return self.reply(403, {'error': 'origin'})
        path = self.path.partition('?')[0]
        if path == '/pair':
            d = self.body()
            code = re.sub(r'\D', '', str(d.get('code', '')))[:6]   # digits only: it goes into the dialog's script
            if not ask_permission(code, str(d.get('who', ''))): return self.reply(403, {'error': 'declined'})
            t = token() or secrets.token_urlsafe(32)
            with open(TOKEN_FILE, 'w') as f: f.write(t)
            os.chmod(TOKEN_FILE, 0o600)
            return self.reply(200, {'token': t})
        if not self.authed(): return self.reply(401, {'error': 'not paired'})
        if path == '/upload':   # keep a copy of an uploaded paper's PDF or video (the body is the file itself)
            return self.receive_upload()
        data = self.body()
        if path == '/upload/delete':   # the video was removed from the paper
            f = upload_path(data.get('paper', ''), data.get('kind', ''))
            if not f: return self.reply(400, {'error': 'paper'})
            for x in (f, f + '.json'):
                if os.path.exists(x): os.remove(x)
            return self.reply(200, {'ok': True})
        if path == '/chat/new':
            pid = data.get('paper', '')
            with _chat_lock:
                c = load_chat(pid)
                if c['messages'] or is_running(pid, c): archive_current(pid)   # keep the old conversation (an answer being written goes on in it), start a fresh one
                write_json(chat_file(pid), {'paper': pid, 'session': None, 'model': c.get('model', 'opus'), 'messages': []})
            return self.reply(200, {'ok': True})
        if path == '/chat/switch':   # go back to an earlier conversation; the current one is kept
            pid, key = data.get('paper', ''), str(data.get('id', ''))
            target = chat_file(pid)[:-5] + f'.{key}.json'
            with _chat_lock:
                if not key.isdigit() or not os.path.exists(target): return self.reply(404, {'error': 'no such chat'})
                c = load_chat(pid)
                if c['messages'] or is_running(pid, c): archive_current(pid)
                os.replace(target, chat_file(pid))
            return self.reply(200, {'ok': True})
        if path == '/paper/pdf':   # fetch the PDF of the paper being read, if it isn't here: whether it is now (if not, the page sends its own copy)
            pid = str(data.get('paper', ''))
            if not safe_id(pid): return self.reply(400, {'error': 'paper'})
            pdf_tools.keep(pid, str(data.get('url') or ''))
            return self.reply(200, {'pdf': pdf_tools.has(pid)})
        if path == '/chat/stop':
            pid = data.get('paper', '')
            p = _running.get('side:' + pid if data.get('side') else run_key(pid, data.get('conv') or load_chat(pid).get('conv') or ''))
            if p: p.terminate()
            return self.reply(200, {'ok': True})
        if path == '/chat/send':
            return self.send_chat(data)
        if path == '/chat/side':   # a side chat's question (bridge v9)
            return self.side_chat(data)
        if path == '/chat/side/delete':   # deleted from the page (kept a day, for Undo: undo=true)
            pid, tid = data.get('paper', ''), str(data.get('thread', ''))
            with _lock:
                side = load_side(pid)
                t = side['threads'].get(tid)
                if not t: return self.reply(404, {'error': 'no such side chat'})
                if data.get('undo'): t.pop('deleted', None)
                else: t['deleted'] = time.time()
                write_json(side_file(pid), side)
            return self.reply(200, {'ok': True})
        if path == '/engine':   # the chat panel's Code / API switch: one setting for every chat and device
            e = data.get('engine')
            cfg = config()
            if e not in ('code', 'api') or (e == 'api' and not cfg.get('api_key')): return self.reply(400, {'error': 'engine'})
            cfg['engine'] = e
            write_json(CONFIG_FILE, cfg, private=True)
            return self.reply(200, {'engine': engine()})
        if path == '/paper/forget':   # an uploaded paper was removed: keep nothing of it
            pid = data.get('paper', '')
            if not re.fullmatch(r'up-[0-9a-f]{12}', pid): return self.reply(400, {'error': 'only uploaded papers'})
            stop_paper(pid)
            with _chat_lock: return self.reply(200, {'ok': True, 'removed': forget_paper(pid)})
        if path == '/paper/describe':   # describe an uploaded paper for its page; what's already written, unless again
            pid = str(data.get('paper', ''))
            if not described_path(pid): return self.reply(400, {'error': 'only uploaded papers'})
            if not str(data.get('text') or '').strip(): return self.reply(400, {'error': 'text'})
            with _lock:
                v = describe_view(pid)
                if v['state'] == 'running' or (v['state'] == 'done' and not data.get('again')): return self.reply(200, v)
                if os.path.exists(described_path(pid)): os.remove(described_path(pid))
                if sum(j['state'] == 'running' for j in _describe.values()) >= 3: return self.reply(429, {'error': 'Claude is describing other papers; try again in a minute.'})
                start_describe(pid, data)
                return self.reply(200, describe_view(pid))
        if path == '/paper/add':   # add a paper you chose: research (Claude, read-only), then publish (add_paper.py); it waits its turn
            text = str(data.get('input', '')).strip()[:2000]
            if not text: return self.reply(400, {'error': 'input'})
            with _lock:
                lists = data.get('lists') if isinstance(data.get('lists'), list) else []
                j = queue_add(text, bool(data.get('star')), str(data.get('title') or ''), str(data.get('from') or 'dashboard'), lists)
                if not j: return self.reply(429, {'error': 'Too many papers are waiting to be added; try again once some are in.'})
                return self.reply(200, {'job': add_view(j)})
        if path == '/topic/tag':   # a topic was approved: put it on the existing papers that belong in it
            name = str(data.get('topic', '')).strip()[:200]
            if not name: return self.reply(400, {'error': 'topic'})
            with _lock:
                j = _topic['job']
                if j and j['state'] == 'running': return self.reply(409, {'error': 'busy', 'job': j})
                return self.reply(200, {'job': start_topic(name)})
        if path in ('/lists', '/papers/edit'):   # papers into a list (made if it's new) or out of one, starred or not:
            # {papers: [ids, links or titles], add: [names], remove: [names], star: true | false (left alone if absent)}
            papers = [str(x)[:300] for x in (data.get('papers') or []) if str(x).strip()][:50] if isinstance(data.get('papers'), list) else []
            add = data.get('add') if isinstance(data.get('add'), list) else []
            remove = data.get('remove') if isinstance(data.get('remove'), list) else []
            star = data.get('star') if isinstance(data.get('star'), bool) else None
            if not papers: return self.reply(400, {'error': 'Name the papers.'})
            try:
                out = add_paper.edit_papers(papers, add, remove, star)
            except add_paper.Stop as e:
                return self.reply(400, {'error': str(e)})
            except Exception as e:
                return self.reply(500, {'error': (str(e) or 'failed')[-300:]})
            log_lists(out, str(data.get('from') or 'dashboard')[:20])
            return self.reply(200, out)
        if path == '/paper/add/stop':   # one paper (id), or the one being added: a waiting one is just taken off the queue
            with _lock:
                j = add_job(str(data.get('id', ''))) if data.get('id') else next((x for x in _adds['jobs'] if x['state'] == 'running'), None)
                if j and j['state'] == 'queued': j.update(state='stopped', message='Stopped before it started.', ended=time.time())
                elif j and j['state'] == 'running':
                    j['stopping'] = True
                    if _adds['proc']: _adds['proc'].terminate()
            return self.reply(200, {'ok': True, 'job': j and add_view(j)})
        if path == '/library':   # the user's paper list, for finding papers they describe (no notes in it)
            with open(os.path.join(WORK, 'library.tsv'), 'w') as f: f.write(str(data.get('tsv', ''))[:3_000_000])
            return self.reply(200, {'ok': True})
        return self.reply(404, {'error': 'not found'})

    # ---- one turn: Claude Code (this paper's session) or the API (the conversation kept here), streamed back ----
    def send_chat(self, d):
        pid, conv = d.get('paper', ''), str(d.get('conv') or '')
        if not pid: return self.reply(400, {'error': 'paper'})
        if not re.fullmatch(r'[A-Za-z0-9_-]{4,40}', conv): conv = ''
        with _chat_lock:
            path = conv_path(pid, conv)   # the conversation it's for; one the page has just begun is the current file, still without an id
            c = read_json(path, None) if path else load_chat(pid)
            if not c.get('conv'): c['conv'] = conv or uuid.uuid4().hex[:12]; write_json(chat_file(pid), c)
            key = run_key(pid, c['conv'])
            if key in _running: return self.reply(409, {'error': 'busy'})
            _running[key] = None
        try:
            model = d.get('model') if d.get('model') in MODELS else c.get('model', 'opus')
            eng = engine()
            pdf_tools.keep(pid, d.get('pdfUrl'), d.get('pdfBase64'), fresh=not c.get('paper_text'))
            if d.get('paperText'): c['paper_text'] = d['paperText']   # kept, so either engine can be given it
            names = []
            for i, img in enumerate(d.get('images') or []):   # figure crops: saved where Claude can see them
                m = re.match(r'data:image/(png|jpeg);base64,(.+)', img or '')
                if not m: continue
                name = f'{safe_id(pid)}-{uuid.uuid4().hex[:12]}-{i}.{m.group(1)}'
                with open(os.path.join(WORK, 'attachments', name), 'wb') as f: f.write(base64.b64decode(m.group(2)))
                names.append(name)
            # the turns this engine hasn't seen (answered by the other one)
            if c.get('session') and 'code_seen' not in c: c['code_seen'] = len(c['messages'])   # a chat from before the API engine
            seen_key = eng + '_seen'
            missed = c['messages'][c.get(seen_key, 0):]

            now, at = time.time(), len(c['messages'])
            c['messages'].append({'role': 'user', 'text': d.get('display', d.get('message', '')), 'quotes': d.get('quotes') or [], 'images': len(names), 'mentions': d.get('mentions') or [], 'auto': bool(d.get('auto')), 'ts': now})   # what you typed, not the wrapped prompt
            c['model'] = model
            save_conv(pid, c)

            self.send_response(200); self.cors()
            self.send_header('Content-Type', 'application/x-ndjson'); self.send_header('Cache-Control', 'no-store')
            self.send_header('Transfer-Encoding', 'chunked'); self.end_headers()

            def emit(obj):
                b = (json.dumps(obj) + '\n').encode()
                try:
                    self.wfile.write(f'{len(b):x}\r\n'.encode() + b + b'\r\n'); self.wfile.flush()
                except Exception:
                    pass

            profile = ('\n\nAbout the user: ' + d['profile']) if d.get('profile') else ''
            try:
                run = self.api_turn if eng == 'api' else self.code_turn
                text, err, state = run(c, d, pid, model, names, missed, profile, emit)
            except Exception as e:
                text, err, state = '', str(e) or type(e).__name__, {}
            with _chat_lock:
                path, ats = conv_path(pid, c['conv']), time.time()   # wherever it is now (a New chat meanwhile makes it an earlier one)
                c = read_json(path, {}) if path else {}
                msgs = c.get('messages') or []
                if len(msgs) > at and msgs[at].get('ts') == now:
                    if text: msgs.append({'role': 'assistant', 'text': text, 'ts': ats, 'model': model, 'engine': eng})
                    c.update(state)
                    if text: c[seen_key] = len(msgs)   # (a question that got no answer is never passed on: see earlier_turns)
                    write_json(path, c)
                    pdf_tools.prune(pid, c['conv'], answer_texts(msgs))
            _running.pop(key, None)   # (before the page hears it's done: it may send the next message at once)
            emit({'t': 'done', 'engine': eng, 'error': err if not text else '', 'ts': ats if text else None, 'uts': now, 'pdf': pdf_tools.has(pid), 'pics': pdf_tools.pictures(pid, [text])})   # (ts: the answer's, which side chats are tied to)
            try: self.wfile.write(b'0\r\n\r\n'); self.wfile.flush()
            except Exception: pass
        finally:
            _running.pop(key, None)

    def side_chat(self, d):
        """A side chat: a quick question about words in one of the main chat's answers, to a cheaper model, in its own
        conversation (one per selection), given the paper and the main conversation so far. The main chat never sees it."""
        pid, tid, anchor = d.get('paper', ''), str(d.get('thread', '')), d.get('anchor') or {}
        if not pid or not re.fullmatch(r'[A-Za-z0-9_-]{4,40}', tid): return self.reply(400, {'error': 'thread'})
        key = 'side:' + pid
        with _lock:
            if key in _running: return self.reply(409, {'error': 'busy'})
            _running[key] = None
            _side_tid[pid] = tid
        try:
            c, now = load_chat(pid), time.time()
            with _lock:
                side = load_side(pid)
                t = side['threads'].get(tid)
                if not t:
                    if not any(m.get('ts') == anchor.get('ts') and m.get('role') == 'assistant' for m in c['messages']): return self.reply(404, {'error': 'no such answer'})
                    t = side['threads'][tid] = {'anchor': {'ts': anchor['ts'], 'text': str(anchor.get('text', ''))[:4000], 'key': str(anchor.get('key', ''))[:4000]}, 'messages': [], 'created': now}
                t.pop('deleted', None)
                t['messages'].append({'role': 'user', 'text': str(d.get('message') or 'What does this mean?')[:8000], 'ts': now})
                write_json(side_file(pid), side)

            self.send_response(200); self.cors()
            self.send_header('Content-Type', 'application/x-ndjson'); self.send_header('Cache-Control', 'no-store')
            self.send_header('Transfer-Encoding', 'chunked'); self.end_headers()
            def emit(obj):
                b = (json.dumps(obj) + '\n').encode()
                try: self.wfile.write(f'{len(b):x}\r\n'.encode() + b + b'\r\n'); self.wfile.flush()
                except Exception: pass

            eng, profile = engine(), ('\n\nAbout the user: ' + d['profile']) if d.get('profile') else ''
            try:
                text, err, state = (self.side_api_turn if eng == 'api' else self.side_code_turn)(c, t, pid, profile, emit)
            except Exception as e:
                text, err, state = '', str(e) or type(e).__name__, {}
            ats = time.time()
            with _lock:
                side = load_side(pid)
                t = side['threads'].get(tid)
                if t and t['messages'] and t['messages'][-1].get('ts') == now:
                    if text: t['messages'].append({'role': 'assistant', 'text': text, 'ts': ats, 'model': SIDE_MODEL, 'engine': eng})
                    else: t['messages'].pop()   # no answer: the question isn't kept (the page offers it again)
                    t.update(state)
                    if not t['messages'] and not t.get('session') and not t.get('api'): del side['threads'][tid]
                    write_json(side_file(pid), side)
                    pdf_tools.prune(pid, side_conv(t), answer_texts(t['messages']))
            emit({'t': 'done', 'engine': eng, 'error': err if not text else '', 'ts': ats if text else None, 'uts': now, 'pics': pdf_tools.pictures(pid, [text])})
            try: self.wfile.write(b'0\r\n\r\n'); self.wfile.flush()
            except Exception: pass
        finally:
            _running.pop(key, None)
            _side_tid.pop(pid, None)

    def side_code_turn(self, c, t, pid, profile, emit):
        fresh = not t.get('session')
        session = t.get('session') or str(uuid.uuid4())
        sys_v, update = prompt_update(t.get('sys'), SIDE_SYSTEM.format(profile=''))
        parts = (side_intro(c, t) if fresh else [update] if update else []) + [t['messages'][-1]['text']]
        proc = code_start(pid, side_conv(t), SIDE_MODEL, SIDE_SYSTEM.format(profile=profile), [], session, fresh)   # the PDF tools only: it has the rest of what it needs, and answers fast
        _running['side:' + pid] = proc
        proc.stdin.write('\n\n'.join(parts).encode()); proc.stdin.close()
        text, result = code_stream(proc, emit)
        err = '' if result else (proc.stderr.read().decode(errors='replace')[-600:] or 'stopped')
        if result and result.get('result') and not text: text = result['result']
        return text, err, ({'session': session, 'sys': sys_v} if text else {})   # a session that never started: the next question starts one

    def side_api_turn(self, c, t, pid, profile, emit):
        turn = ApiTurn()
        _running['side:' + pid] = turn
        try: anthropic, client = anthropic_sdk()
        except ImportError: return '', 'the Anthropic SDK isn\'t installed for the bridge: run bash bridge/api_setup.sh', {}
        hist = t.get('api') or []
        system = (hist and t.get('api_system')) or SIDE_SYSTEM.format(profile=profile)
        new = [{'role': 'user', 'content': [{'type': 'text', 'text': '\n\n'.join(([] if hist else side_intro(c, t)) + [t['messages'][-1]['text']])}]}]
        text, err, done = self.api_rounds(anthropic, client, turn, hist, new, pid, side_conv(t), emit, model=API_MODELS[SIDE_MODEL], max_tokens=16000, system=system,
                                          **({'tools': pdf_tools.TOOLS} if not hist or t.get('api_system') else {}),   # (one begun before it had them goes on without)
                                          cache_control={'type': 'ephemeral', 'ttl': '1h'})   # the paper, between follow-ups
        if not text.strip(): return text, err, {}
        return text, err, {'api': hist + (new if done else [new[0], {'role': 'assistant', 'content': [{'type': 'text', 'text': text.strip()}]}]), **({'api_system': system} if not hist else {})}

    def api_rounds(self, anthropic, client, turn, hist, new, pid, conv, emit, **params):
        """A reply through the API, with the tools it calls on the way, written as it comes: (text, what went wrong, whether
        it's complete). This turn's messages are added to new."""
        text, err, kind, done = '', '', None, False
        try:
            for _ in range(24):   # rounds of tool calls
                if turn.stopped: break
                with client.beta.messages.stream(messages=hydrate(hist + new), **params) as s:
                    turn.stream = s
                    for ev in s:
                        if turn.stopped: break
                        if ev.type == 'content_block_start':
                            t = ev.content_block.type
                            if t in ('tool_use', 'server_tool_use'): emit({'t': 'tool', 'v': ev.content_block.name})
                            elif t == 'text' and text and kind != 'text' and not text.endswith('\n\n'):
                                text += '\n\n'; emit({'t': 'text', 'v': '\n\n'})   # new text after a tool call
                            kind = t
                        elif ev.type == 'content_block_delta' and ev.delta.type == 'text_delta':
                            text += ev.delta.text; emit({'t': 'text', 'v': ev.delta.text})
                    if turn.stopped: break
                    msg = s.get_final_message()
                new.append({'role': 'assistant', 'content': echo(msg.content)})
                if msg.stop_reason == 'tool_use':
                    new.append({'role': 'user', 'content': run_tools(msg, pid, conv, turn)})
                elif msg.stop_reason != 'pause_turn':   # pause_turn: a long web search, carried on by sending it back
                    if msg.stop_reason == 'refusal': err = 'declined to answer this.'
                    elif msg.stop_reason == 'max_tokens': err = 'the answer reached its length limit.'
                    elif msg.stop_reason in ('end_turn', 'stop_sequence') and text: done = True
                    else: err = 'the answer came back empty or cut off.'
                    break
            else:
                err = 'stopped after too many tool calls.'
        except Exception as e:
            err = 'stopped' if turn.stopped else api_error(anthropic, e)
        finally:
            turn.stream = None
        if turn.stopped and not err: err = 'stopped'
        return text, err, done

    def code_turn(self, c, d, pid, model, names, missed, profile, emit):
        fresh = not c.get('session')
        session = c.get('session') or str(uuid.uuid4())
        sys_v, update = prompt_update(c.get('code_sys'), main_system('code'))
        parts = []
        if fresh and c.get('paper_text'): parts.append('<paper>\n' + c['paper_text'] + '\n</paper>')
        if update and not fresh: parts.append(update)
        if earlier_turns(missed): parts.append(earlier_turns(missed))
        if d.get('context'): parts.append('<context>\n' + d['context'] + '\n</context>')
        if names: parts.append('Attached images (Read them): ' + ', '.join('./attachments/' + n for n in names))
        parts.append(d.get('message', ''))
        proc = code_start(pid, c['conv'], model, main_system('code', profile), CODE_TOOLS, session, fresh, d.get('effort'))
        _running[run_key(pid, c['conv'])] = proc
        proc.stdin.write('\n\n'.join(parts).encode()); proc.stdin.close()
        c['session'] = session
        save_conv(pid, c)

        text, result = code_stream(proc, emit)
        err = '' if result else (proc.stderr.read().decode(errors='replace')[-600:] or 'stopped')
        if result and result.get('result') and not text: text = result['result']
        return text, err, ({'code_sys': sys_v} if text else {'session': None} if fresh else {})   # a session that never started: the next message starts it again

    def api_turn(self, c, d, pid, model, names, missed, profile, emit):
        turn = ApiTurn()
        _running[run_key(pid, c['conv'])] = turn
        try: anthropic, client = anthropic_sdk()
        except ImportError: return '', 'the Anthropic SDK isn\'t installed for the bridge: run bash bridge/api_setup.sh', {}
        hist = c.get('api') or []
        # the system prompt stays as the conversation began: changing it would make the API drop Claude's earlier thinking
        system = (hist and c.get('api_system')) or main_system('api', profile)
        sys_v, update = prompt_update(c.get('api_sys'), main_system('api'))
        head = []
        if not hist and c.get('paper_text'): head.append('<paper>\n' + c['paper_text'] + '\n</paper>')
        if update and hist: head.append(update)
        if earlier_turns(missed): head.append(earlier_turns(missed))
        if d.get('context'): head.append('<context>\n' + d['context'] + '\n</context>')
        content = [{'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/' + n.rsplit('.', 1)[1], 'data': '@' + n}} for n in names]
        content.append({'type': 'text', 'text': '\n\n'.join(head + [d.get('message', '') or 'Explain this.'])})
        new = [{'role': 'user', 'content': content}]   # this turn's messages, kept once it's complete
        params = dict(model=API_MODELS[model], max_tokens=64000, system=system, tools=api_tools(model),
                      cache_control={'type': 'ephemeral', 'ttl': '1h'},   # the paper and the conversation so far, between questions
                      betas=['server-side-fallback-2026-07-01'], fallbacks='default')   # a model that declines hands over to another
        if d.get('effort') in EFFORTS: params['output_config'] = {'effort': d['effort']}

        text, err, done = self.api_rounds(anthropic, client, turn, hist, new, pid, c['conv'], emit, **params)
        if done and text: return text, err, {'api': hist + new, 'api_system': system, 'api_sys': sys_v}
        if text.strip():   # stopped or failed partway: what was shown is kept, as a plain answer
            return text, err, {'api': hist + [new[0], {'role': 'assistant', 'content': [{'type': 'text', 'text': text.strip()}]}], 'api_system': system, 'api_sys': sys_v}
        return text, err, {}   # nothing to keep: the next message is sent as if this one never was

    def receive_upload(self):
        params = dict(p.split('=', 1) for p in self.path.partition('?')[2].split('&') if '=' in p)
        pid, kind = urllib.request.unquote(params.get('paper', '')), params.get('kind', '')
        f, n = upload_path(pid, kind), int(self.headers.get('Content-Length') or 0)
        if not f or not n: return self.reply(400, {'error': 'paper'})
        if n > UPLOAD_MAX: return self.reply(413, {'error': 'too large'})
        tmp = f + '.part'
        try:
            with open(tmp, 'wb') as out:
                left = n
                while left:
                    chunk = self.rfile.read(min(left, 1 << 20))
                    if not chunk: raise ConnectionError('the upload stopped')
                    out.write(chunk); left -= len(chunk)
            os.replace(tmp, f)
        except Exception as e:
            try: os.remove(tmp)
            except OSError: pass
            return self.reply(500, {'error': str(e)[:200]})
        name = urllib.request.unquote(params.get('name', ''))[:300]
        write_json(upload_path(pid, kind, meta=True), {'name': name, 'type': (self.headers.get('X-File-Type') or '')[:100], 'size': n, 'at': time.time()})
        return self.reply(200, {'ok': True, 'size': n})


def pdf_start():
    pdf_tools.tidy()
    try: pdf_tools.ensure()   # the PDF libraries, if they aren't installed yet (or Python is a new one)
    except Exception as e: print('[bridge] PDF libraries:', e, flush=True)


if __name__ == '__main__':
    print(f'Scholar bridge on http://127.0.0.1:{PORT} (claude: {claude_bin()})', flush=True)
    threading.Thread(target=add_worker, daemon=True).start()
    threading.Thread(target=pdf_start, daemon=True).start()
    ThreadingHTTPServer(('127.0.0.1', PORT), Handler).serve_forever()
