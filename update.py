#!/usr/bin/env python3
"""Builds the site: app.html + free nflverse scores/lines + your dc.json -> _site/"""
import csv, io, json, os, re, shutil, sys, urllib.request, datetime as dt
from zoneinfo import ZoneInfo

FEED = os.environ.get('FEED', 'https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv')
SEASON = '2026'
ET = ZoneInfo('America/New_York')
NEED = {'season', 'week', 'gameday', 'gametime', 'away_team', 'home_team', 'away_score', 'home_score'}

def num(v):
    try: return float(v)
    except (TypeError, ValueError): return None

def clean(x): return int(x) if x == int(x) else x

def load_feed():
    if os.path.exists(FEED): text = open(FEED, encoding='utf-8').read()
    else: text = urllib.request.urlopen(FEED, timeout=60).read().decode('utf-8')
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows or NEED - set(rows[0]): raise ValueError('feed columns changed: %s' % (NEED - set(rows[0] if rows else [])))
    return [r for r in rows if r['season'] == SEASON and int(r['week']) >= 16]

def record(T, team, opp, pf, pa, wk):
    t = T[team]; k = 'w' if pf > pa else 'l' if pf < pa else 't'
    t[k] += 1; t['gp'] += 1; t['pf'] += pf; t['pa'] += pa
    for pre, same in (('c', t['conf'] == T[opp]['conf']), ('d', t['div'] == T[opp]['div'])):
        if same: t[pre + k] += 1
    s = t.get('streak', ''); K = k.upper()
    t['streak'] = K + str(int(s[1:]) + 1 if s.startswith(K) else 1)
    t['form'].append([wk, opp, pf, pa])

def book(d, a, h, sa, sh, wk):
    record(d['T'], a, h, sa, sh, wk); record(d['T'], h, a, sh, sa, wk)
    d['res'].append([wk, a, sa, h, sh])

ESPN = 'https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard?dates='
ABBR = {'LAR': 'LA', 'WSH': 'WAS'}

def apply_espn(d):
    """Fast finals from ESPN's public, unofficial scoreboard. Any failure just leaves the nflverse feed to do it."""
    now = dt.datetime.now(ET); finals = 0; days = {}
    for g in d['games']:
        if g.get('final') or not g.get('date'): continue
        start = dt.datetime.strptime(g['date'] + ' ' + g.get('time', '1:00 PM'), '%Y-%m-%d %I:%M %p').replace(tzinfo=ET)
        if now - dt.timedelta(days=8) < start < now: days.setdefault(g['date'].replace('-', ''), []).append(g)
    for day, games in days.items():
        try:
            events = json.load(urllib.request.urlopen(ESPN + day, timeout=30)).get('events', [])
            for ev in events:
                if not (ev['status']['type']['completed'] and ev['status']['type']['state'] == 'post'): continue
                side = {c['homeAway']: (ABBR.get(c['team']['abbreviation'], c['team']['abbreviation']), int(c['score'])) for c in ev['competitions'][0]['competitors']}
                (a, sa), (h, sh) = side['away'], side['home']
                for g in games:
                    if (g['away'], g['home']) == (a, h) and not g.get('final'):
                        g['final'] = [sa, sh]; finals += 1
                        if g['wk'] <= 18: book(d, a, h, sa, sh, g['wk'])
        except Exception as e:
            print('ESPN check skipped:', type(e).__name__)
    return finals

def apply_feed(d, rows):
    T, G = d['T'], d['games']
    by = {(g['wk'], g['away'], g['home']): g for g in G}
    finals = 0
    for r in sorted(rows, key=lambda r: (int(r['week']), r['gameday'], r['gametime'])):
        wk, a, h = int(r['week']), r['away_team'], r['home_team']
        if a not in T or h not in T: continue
        g = by.get((wk, a, h))
        if g is None:
            if wk < 19: continue          # regular-season games are already in the app
            g = {'id': '%d-%s-%s' % (wk, a, h), 'wk': wk, 'away': a, 'home': h, 'spread': None, 'total': None, 'tv': 'TV TBD', 'src': ''}
            G.append(g); by[(wk, a, h)] = g
        sa, sh = num(r['away_score']), num(r['home_score'])
        if g.get('final'): continue
        if r['gameday']:
            g['date'] = r['gameday']
            if r['gametime']:
                hh, mm = map(int, r['gametime'].split(':')[:2])
                g['time'] = '%d:%02d %s' % ((hh - 1) % 12 + 1, mm, 'PM' if hh >= 12 else 'AM')
        g.setdefault('time', '1:00 PM'); g.setdefault('tv', 'TV TBD'); g.setdefault('date', '2027-01-09')
        if sa is not None and sh is not None:
            g['final'] = [int(sa), int(sh)]; g.pop('live', None); finals += 1
            if wk <= 18: book(d, a, h, int(sa), int(sh), wk)
            continue
        start = dt.datetime.strptime(g['date'] + ' ' + g['time'], '%Y-%m-%d %I:%M %p').replace(tzinfo=ET)
        if start <= dt.datetime.now(ET): continue   # never move a line after kickoff
        sp, tot = num(r.get('spread_line')), num(r.get('total_line'))
        am, hm = num(r.get('away_moneyline')), num(r.get('home_moneyline'))
        aso, hso = num(r.get('away_spread_odds')), num(r.get('home_spread_odds'))
        ov, un = num(r.get('over_odds')), num(r.get('under_odds'))
        if sp is not None: g['spread'] = clean(-sp)
        if tot is not None: g['total'] = clean(tot)
        if None not in (sp, tot, am, hm):
            d.setdefault('lines', {})[g['id']] = {'ml': [int(am), int(hm)], 'sp': [clean(sp), int(aso or -110), int(hso or -110)],
                                                  'tot': [clean(tot), int(ov or -110), int(un or -110)]}
            g['src'] = 'Lines from nflverse'
    return finals

def apply_dc(d, dc):
    ids = {g['id']: g for g in d['games']}
    for gid, sc in dc.get('picks', {}).items():
        ok = gid in ids and isinstance(sc, list) and len(sc) == 2 and all(isinstance(n, int) and 0 <= n <= 99 for n in sc)
        if not ok: print('WARNING: skipped pick in dc.json:', gid, sc); continue
        ids[gid]['dcs'] = sc
    posters = {}
    for gid in dc.get('posters', []):
        if gid in ids and re.fullmatch(r'[0-9A-Z-]+', gid) and os.path.exists('poster-%s.jpg' % gid): posters[gid] = 'poster-%s.jpg' % gid
        else: print('WARNING: poster not found for', gid)
    return posters

def main():
    html = open('app.html', encoding='utf-8').read()
    m = re.search(r'(<script id="data" type="application/json">)(.*?)(</script>)', html, re.S)
    d = json.loads(m.group(2))
    stamp = ''
    try:
        rows = load_feed()
        print('feed rows:', len(rows), '| new finals:', apply_feed(d, rows))
        stamp = dt.datetime.now(ET).strftime('%b %-d, %-I:%M %p ET')
    except Exception as e:
        print('::warning::Score feed failed, site built without new scores:', e)
    print('ESPN new finals:', apply_espn(d))
    try: dc = json.load(open('dc.json', encoding='utf-8'))
    except Exception as e: sys.exit('dc.json has a typo (check commas and brackets): %s' % e)
    posters = apply_dc(d, dc)
    d['updated'] = stamp
    blob = json.dumps(d, separators=(',', ':')).replace('</', '<\\/')
    html = html[:m.start(2)] + blob + html[m.end(2):]
    extra = ''.join("POSTERS[%s]=%s;" % (json.dumps(k), json.dumps(v)) for k, v in posters.items())
    html = html.replace('/*DC_POSTERS*/', extra, 1)
    shutil.rmtree('_site', ignore_errors=True); os.makedirs('_site')
    open('_site/index.html', 'w', encoding='utf-8').write(html)
    for f in os.listdir('.'):
        if f in ('config.js', 'manifest.webmanifest', 'privacy.html', 'terms.html', 'CNAME', 'sw.js', 'keys.html') or f.endswith(('.png', '.jpg')): shutil.copy(f, '_site/' + f)

if __name__ == '__main__': main()
