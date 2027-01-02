#!/usr/bin/env python3
"""Sends push notifications and DC Sports emails. Run by .github/workflows/notify.yml.
This repository is public, so this script never prints an email address or a key."""
import datetime as dt, html, json, os, re, urllib.error, urllib.parse, urllib.request
import update as U

SITE = 'https://dcsports.live/'
cfg = open('config.js', encoding='utf-8').read()
SB = re.search(r'supabaseUrl:\s*"([^"]*)"', cfg).group(1).rstrip('/')
KEY = os.environ.get('SUPABASE_SERVICE_KEY', '')

def db(path, method='GET', body=None, prefer=None):
    h = {'apikey': KEY, 'Content-Type': 'application/json'}
    if KEY.startswith('ey'): h['Authorization'] = 'Bearer ' + KEY   # old-style service_role key
    if prefer: h['Prefer'] = prefer
    r = urllib.request.Request(SB + path, method=method, headers=h, data=None if body is None else json.dumps(body).encode())
    with urllib.request.urlopen(r, timeout=30) as f:
        t = f.read()
    return json.loads(t) if t else None

def claim(key):
    """True only the first time a key is seen, so nothing is ever sent twice."""
    return bool(db('/rest/v1/sent?on_conflict=key', 'POST', {'key': key}, 'resolution=ignore-duplicates,return=representation'))

def games():
    s = open('app.html', encoding='utf-8').read()
    d = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', s, re.S).group(1))
    try: U.apply_feed(d, U.load_feed())
    except Exception as e: print('feed unavailable:', type(e).__name__)
    U.apply_espn(d)
    U.apply_dc(d, json.load(open('dc.json', encoding='utf-8')))
    return d

ESPN = 'https://site.api.espn.com/apis/site/v2/sports/football/nfl/'
CORE = 'https://sports.core.api.espn.com/v2/sports/football/leagues/nfl/'
SKILL = ('QB', 'RB', 'WR', 'TE', 'K')

def get(url):
    with urllib.request.urlopen(url.replace('http://', 'https://'), timeout=20) as f:
        return json.load(f)

def inactives(g):
    """Official inactives as {team: [(name, position)]}, or None until ESPN has them for both teams."""
    try:
        for ev in get(ESPN + 'scoreboard?dates=' + g['date'].replace('-', ''))['events']:
            side = {c['homeAway']: (U.ABBR.get(c['team']['abbreviation'], c['team']['abbreviation']), c['id']) for c in ev['competitions'][0]['competitors']}
            if (side['away'][0], side['home'][0]) != (g['away'], g['home']): continue
            out = {}
            for code, team in side.values():
                r = get(CORE + 'events/%s/competitions/%s/competitors/%s/roster' % (ev['id'], ev['id'], team))
                dnp = [x for x in r.get('entries', []) if x.get('didNotPlay')]
                if not dnp or len(dnp) > 12: return None
                people = [get(x['athlete']['$ref']) for x in dnp]
                out[code] = [(p['displayName'], p.get('position', {}).get('abbreviation', '')) for p in people]
            return out
    except Exception as e:
        print('inactives not available:', type(e).__name__)
    return None

def key_out(slot, news):
    """One line per team that has a skill player out, quarterbacks first."""
    rows = []
    for g in slot:
        for code, people in (news.get(g['id']) or {}).items():
            out = sorted((p for p in people if p[1] in SKILL), key=lambda p: SKILL.index(p[1]))
            if out: rows.append((SKILL.index(out[0][1]), '%s out: %s' % (code, ', '.join('%s (%s)' % p for p in out[:3]))))
    rows.sort(key=lambda r: r[0])
    return [r[1] for r in rows]

def start_of(g):
    return dt.datetime.strptime(g['date'] + ' ' + g.get('time', '1:00 PM'), '%Y-%m-%d %I:%M %p').replace(tzinfo=U.ET)

def events(d, now):
    """Returns (keys, build). Each key is sent once; build(new_keys) writes one message for all of them."""
    games = [g for g in d['games'] if g['wk'] >= 17 and g.get('date')]
    name = lambda c: d['T'][c]['name']
    score = lambda g, s: '%s %d, %s %d' % (name(g['away']), s[0], name(g['home']), s[1])
    out, slots, finals, picks = [], {}, {}, {}
    for g in games:
        mins = (start_of(g) - now).total_seconds() / 60
        if g.get('final'):
            if -600 < mins < 0: finals['final-' + g['id']] = g
        elif 0 < mins <= 95: slots.setdefault((g['date'], g.get('time', '1:00 PM')), []).append(g)
        elif g.get('dcs') and 95 < mins <= 1440: picks['dc-' + g['id']] = g
    for (day, time), slot in sorted(slots.items()):
        mins = (start_of(slot[0]) - now).total_seconds() / 60
        news = {g['id']: inactives(g) for g in slot}
        if mins > 45 and not all(news.values()): continue          # wait for the inactives if there is time
        what = '%s at %s' % (name(slot[0]['away']), name(slot[0]['home'])) if len(slot) == 1 else '%d games' % len(slot)
        lines = key_out(slot, news)
        body = lines[:3] + (['+%d more teams in the app' % (len(lines) - 3)] if len(lines) > 3 else [])
        if not body: body = ['No key skill players ruled out.' if all(news.values()) else 'Check the app for injury news.']
        msg = ('Kickoff %s ET · %s' % (time, what), '\n'.join(body + ['Lock your picks.']))
        out.append((['kick-%s-%s' % (day, time.replace(' ', ''))], lambda new, msg=msg: msg))
    def grouped(group, one, many):
        def build(new):
            lines = [score(group[k], group[k][one[1]]) for k in new]
            title = one[0] if len(new) == 1 else many % len(new)
            return title, '\n'.join(lines[:4] + (['+%d more in the app' % (len(lines) - 4)] if len(lines) > 4 else []))
        if group: out.append((list(group), build))
    grouped(finals, ('Final score', 'final'), '%d games are final')
    grouped(picks, ('DC Sports pick is in', 'dcs'), '%d DC Sports picks are in')
    if os.path.exists('announce.json'):
        x = json.load(open('announce.json', encoding='utf-8'))
        if x.get('id') and x.get('title'):
            msg = (x['title'], x.get('body', ''))
            out.append((['news-' + str(x['id'])], lambda new, msg=msg: msg))
    return out

def push(d):
    private = os.environ.get('VAPID_PRIVATE_KEY')
    if not private: return print('push: no VAPID_PRIVATE_KEY, skipped')
    from pywebpush import webpush, WebPushException
    subs = db('/rest/v1/push_subs?select=endpoint,p256dh,auth&limit=1000')
    if not subs: return print('push: nobody subscribed yet')
    for keys, build in events(d, dt.datetime.now(U.ET)):
        new = [k for k in keys if claim(k)]
        if not new: continue
        (title, body), key, ok = build(new), new[0], 0
        for s in subs:
            try:
                webpush({'endpoint': s['endpoint'], 'keys': {'p256dh': s['p256dh'], 'auth': s['auth']}},
                        json.dumps({'title': title, 'body': body, 'tag': key}), vapid_private_key=private,
                        vapid_claims={'sub': SITE.rstrip('/')}, ttl=3600, timeout=15)
                ok += 1
            except WebPushException as e:
                code = getattr(e.response, 'status_code', None)
                if code in (404, 410): db('/rest/v1/push_subs?endpoint=eq.' + urllib.parse.quote(s['endpoint'], safe=''), 'DELETE')
                else: print('push failed with status', code)
            except Exception as e: print('push failed:', type(e).__name__)
        print('push', key, 'delivered to', ok)

def send_mail(to, subject, message, token):
    link = SITE + '?unsub=' + token
    addr = os.environ['MAIL_ADDRESS']
    page = ('<div style="font-family:Arial,sans-serif;background:#081022;color:#eef2fb;padding:28px;border-radius:14px;max-width:520px">'
            '<h1 style="margin:0 0 14px">DC <span style="color:#6c9bff">Sports</span></h1><p style="line-height:1.6">%s</p>'
            '<p><a href="%s" style="background:#2f6be6;color:#fff;padding:12px 20px;border-radius:99px;text-decoration:none;font-weight:bold">Open Playoff HQ</a></p>'
            '<p style="font-size:12px;color:#93a0c0">%s<br><a style="color:#93a0c0" href="%s">Unsubscribe</a></p></div>'
            % (html.escape(message).replace('\n', '<br>'), SITE, html.escape(addr), link))
    body = {'from': 'DC Sports <%s>' % os.environ['MAIL_FROM'], 'to': [to], 'subject': subject, 'html': page,
            'text': '%s\n\n%s\n\n%s\nUnsubscribe: %s' % (message, SITE, addr, link),
            'headers': {'List-Unsubscribe': '<%s>' % link}}
    r = urllib.request.Request('https://api.resend.com/emails', method='POST', data=json.dumps(body).encode(),
                               headers={'Authorization': 'Bearer ' + os.environ['RESEND_API_KEY'], 'Content-Type': 'application/json',
                                        'User-Agent': 'dcsports-sender/1.0'})
    urllib.request.urlopen(r, timeout=30).read()

WELCOME = ('Thanks for joining DC Sports Playoff HQ.\n\nRead the game breakdowns, call your scores before kickoff, '
           'and see if you can beat DC Sports on the road to the Super Bowl.\n\nFollow along on Instagram: @dc_sports_insights')

def mail():
    if not all(os.environ.get(k) for k in ('RESEND_API_KEY', 'MAIL_FROM', 'MAIL_ADDRESS')):
        return print('email: marketing mail is off (needs RESEND_API_KEY, MAIL_FROM and MAIL_ADDRESS)')
    users, page = [], 1
    while True:
        batch = db('/auth/v1/admin/users?page=%d&per_page=200' % page)['users']
        users += batch; page += 1
        if len(batch) < 200: break
    db('/rest/v1/mail_prefs?on_conflict=user_id', 'POST', [{'user_id': u['id']} for u in users], 'resolution=ignore-duplicates') if users else None
    prefs, off = {}, 0
    while True:
        batch = db('/rest/v1/mail_prefs?select=user_id,token,unsubscribed&order=user_id&limit=1000&offset=%d' % off)
        prefs.update({p['user_id']: p for p in batch}); off += 1000
        if len(batch) < 1000: break
    promo = json.load(open('promo.json', encoding='utf-8')) if os.path.exists('promo.json') else {}
    done = {r['key'] for r in db('/rest/v1/sent?select=key&key=like.mail-*&limit=10000')}
    budget = 25                                   # per run, under Resend's free limit of 100 a day
    for u in users:
        p = prefs.get(u['id'])
        if not p or p['unsubscribed'] or not u.get('email'): continue
        jobs = [('mail-welcome-' + u['id'], 'Welcome to DC Sports', WELCOME)]
        if promo.get('id') and promo.get('message') and (u.get('user_metadata') or {}).get('news') is True:
            jobs.append(('mail-%s-%s' % (promo['id'], u['id']), promo.get('subject', 'News from DC Sports'), promo['message']))
        for key, subject, message in jobs:
            if budget <= 0: return
            if key in done or not claim(key): continue
            try: send_mail(u['email'], subject, message, p['token']); budget -= 1; print('email sent')
            except urllib.error.HTTPError as e:
                db('/rest/v1/sent?key=eq.' + key, 'DELETE'); print('email failed with status', e.code); return

def main():
    if not SB or not KEY: return print('Add the SUPABASE_SERVICE_KEY secret first.')
    d = games()
    failed = False
    for job in (lambda: push(d), mail):
        try: job()
        except urllib.error.HTTPError as e: print('request failed with status', e.code); failed = True
        except Exception as e: print('failed:', type(e).__name__); failed = True
    if failed: raise SystemExit(1)

if __name__ == '__main__': main()
