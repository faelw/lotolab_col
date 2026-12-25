#!/usr/bin/env python3
"""Coletor das loterias tradicionais e dos chances da Colômbia — um JSON por jogo.

Fonte: resultadodelaloteria.com (o robots.txt só bloqueia /ws/ e /api/, que não usamos).
Só biblioteca padrão do Python.

Arquivos gerados (o app lê só o que precisa):
  data/loterias/<ID>.json   {"<ID>": [{drawNumber, drawDate, number, series}, ...]}   (do mais antigo ao mais novo)
  data/chances/<ID>.json    {"<ID>": [{drawDate, number, drawNumber?, quinta?, signo?}, ...]}
  data/recentes.json        últimos RECENT_DAYS dias de todos os jogos (o app junta o que falta)
  data/indice.json          por jogo: arquivo, total, primeira/última data, último sorteo
  data/estado_loterias.json até onde o histórico já desceu

Como coleta:
  1. Página do jogo (/colombia/<slug>): lista os ~19 últimos sorteos e links para cada um.
  2. Cada sorteo novo é lido na página dele (fonte da verdade) e CONFERIDO com a linha da
     lista. Se não bater, o parser daquele jogo é considerado quebrado: a página vai para
     debug/ e o jogo não é gravado nem desce o histórico nesta execução.
  3. Com o orçamento que sobra, desce o histórico seguindo os links "resultados anteriores"
     de cada página, revezando entre os jogos, até HIST_DESDE_*.

Uso:
  python3 coletor_loterias.py                         # normal (Actions)
  MAX_REQUESTS=100000 REQUEST_DELAY=1 python3 coletor_loterias.py   # primeira coleta no PC/Termux
  python3 coletor_loterias.py --so BOGOTA,DORADO_NOCHE  # só alguns jogos
  python3 coletor_loterias.py --offline pagina.html BOGOTA   # testa o parser numa página salva
"""
import json
import os
import re
import sys
import time
import urllib.error
from datetime import date, datetime, timedelta, timezone

import scraper as S  # Fetcher, extract, datas, gravação

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, 'data')
ESTADO = os.path.join(DATA, 'estado_loterias.json')
INDICE = os.path.join(DATA, 'indice.json')
RECENTES = os.path.join(DATA, 'recentes.json')

SITE = 'https://resultadodelaloteria.com/colombia/'
MAX_REQUESTS = int(os.environ.get('MAX_REQUESTS', '1200'))
RECENT_DAYS = 45
SAVE_EVERY = 200          # grava data/ a cada N sorteos lidos (não perde nada se cair)
QUIET = os.environ.get('QUIET') == '1'


def log(msg):
    if not QUIET:
        print(msg, flush=True)   # flush: aparece na hora no terminal/Termux
HIST_DESDE = {
    'loteria': date.fromisoformat(os.environ.get('HIST_DESDE_LOTERIAS', '2000-01-01')),
    'chance': date.fromisoformat(os.environ.get('HIST_DESDE_CHANCES', '2025-01-01')),
}

# id: (slug, nome, dia da semana 1=seg … 7=dom)
LOTERIAS = {
    'CUNDINAMARCA': ('loteria-de-cundinamarca', 'Lotería de Cundinamarca', 1),
    'TOLIMA': ('loteria-del-tolima', 'Lotería del Tolima', 1),
    'CRUZROJA': ('loteria-de-la-cruz-roja', 'Lotería de la Cruz Roja', 2),
    'HUILA': ('loteria-del-huila', 'Lotería del Huila', 2),
    'MANIZALES': ('loteria-de-manizales', 'Lotería de Manizales', 3),
    'META': ('loteria-del-meta', 'Lotería del Meta', 3),
    'VALLE': ('loteria-del-valle', 'Lotería del Valle', 3),
    'BOGOTA': ('loteria-de-bogota', 'Lotería de Bogotá', 4),
    'QUINDIO': ('loteria-del-quindio', 'Lotería del Quindío', 4),
    'MEDELLIN': ('loteria-de-medellin', 'Lotería de Medellín', 5),
    'RISARALDA': ('loteria-de-risaralda', 'Lotería de Risaralda', 5),
    'SANTANDER': ('loteria-de-santander', 'Lotería de Santander', 5),
    'BOYACA': ('loteria-de-boyaca', 'Lotería de Boyacá', 6),
    'CAUCA': ('loteria-del-cauca', 'Lotería del Cauca', 6),
}

# id: (slug, nome). Todos de 4 cifras; alguns trazem "quinta" (5.ª cifra) ou signo.
CHANCES = {
    'ANTIOQUENITA_DIA': ('antioquenita-dia', 'Antioqueñita Día'),
    'ANTIOQUENITA_TARDE': ('antioquenita-tarde', 'Antioqueñita Tarde'),
    'ASTRO_SOL': ('astro-sol', 'Súper Astro Sol'),
    'ASTRO_LUNA': ('astro-luna', 'Súper Astro Luna'),
    'CAFETERITO_TARDE': ('cafeterito-tarde', 'Cafeterito Tarde'),
    'CAFETERITO_NOCHE': ('cafeterito-noche', 'Cafeterito Noche'),
    'CARIBENA_DIA': ('caribena-dia', 'Caribeña Día'),
    'CARIBENA_NOCHE': ('caribena-noche', 'Caribeña Noche'),
    'CHONTICO_DIA': ('chontico-dia', 'Chontico Día'),
    'CHONTICO_NOCHE': ('chontico-noche', 'Chontico Noche'),
    'CULONA_DIA': ('culona-dia', 'La Culona Día'),
    'CULONA_NOCHE': ('culona-noche', 'La Culona Noche'),
    'DORADO_MANANA': ('dorado-manana', 'Dorado Mañana'),
    'DORADO_TARDE': ('dorado-tarde', 'Dorado Tarde'),
    'DORADO_NOCHE': ('dorado-noche', 'Dorado Noche'),
    'FANTASTICA_DIA': ('fantastica-dia', 'La Fantástica Día'),
    'FANTASTICA_NOCHE': ('fantastica-noche', 'La Fantástica Noche'),
    'MOTILON_TARDE': ('motilon-tarde', 'Motilón Tarde'),
    'MOTILON_NOCHE': ('motilon-noche', 'Motilón Noche'),
    'PAISITA_DIA': ('paisita-dia', 'Paisita Día'),
    'PAISITA_NOCHE': ('paisita-noche', 'Paisita Noche'),
    'PIJAO_DE_ORO': ('pijao-de-oro', 'Pijao de Oro'),
    'SAMAN': ('saman', 'Samán de la Suerte'),
    'SINUANO_DIA': ('sinuano-dia', 'Sinuano Día'),
    'SINUANO_NOCHE': ('sinuano-noche', 'Sinuano Noche'),
}

SIGNOS = ['Aries', 'Tauro', 'Géminis', 'Cáncer', 'Leo', 'Virgo', 'Libra', 'Escorpio',
          'Sagitario', 'Capricornio', 'Acuario', 'Piscis']
_SIGNO_NORM = {re.sub('[áéíóú]', lambda m: 'aeiou'['áéíóú'.index(m.group())], s.lower()): s for s in SIGNOS}
_SIGNO_NORM['escorpion'] = 'Escorpio'
SIGNO_RE = re.compile(r'\b(' + '|'.join(sorted({*_SIGNO_NORM, *[s.lower() for s in SIGNOS]}, key=len, reverse=True))
                      + r')\b', re.I)

MES = '(enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre)'
TEXT_DATE = r'(\d{1,2})\s+de\s+' + MES + r'\s+(?:de|del)\s+(\d{4})'


def all_games():
    g = {k: ('loteria',) + v for k, v in LOTERIAS.items()}
    g.update({k: ('chance',) + v for k, v in CHANCES.items()})
    return g


GAMES = all_games()


def _d(day, month, year):
    try:
        return date(int(year), S.MONTHS[month.lower()], int(day))
    except (ValueError, KeyError):
        return None


def link_re(slug):
    """Links para páginas de sorteo: /colombia/<slug>-del-10-de-diciembre-de-2026-sorteo-2876
    ou /colombia/<slug>-para-el-18-de-diciembre-de-2026."""
    return re.compile(r'/colombia/' + re.escape(slug) + r'-(?:del|para-el)-(\d{1,2})-de-' + MES +
                      r'-de-(\d{4})(?:-sorteo-(\d+))?/?$', re.I)


def draw_links(links, slug):
    """{data: (url, sorteo|None)} dos links de sorteo do jogo."""
    rx, out = link_re(slug), {}
    for href in links:
        h = href.split('#')[0].split('?')[0]
        m = rx.search(h)
        if not m:
            continue
        d = _d(m.group(1), m.group(2), m.group(3))
        if d:
            url = h if h.startswith('http') else 'https://resultadodelaloteria.com' + (h if h.startswith('/') else '/' + h)
            out[d] = (url, int(m.group(4)) if m.group(4) else None)
    return out


MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto',
         'septiembre', 'octubre', 'noviembre', 'diciembre']


def draw_urls(gid, d, sorteo=None):
    """URLs prováveis da página de um sorteo (com e sem zero à esquerda no dia)."""
    kind, slug = GAMES[gid][0], GAMES[gid][1]
    out = []
    for day in (f'{d.day:02d}', str(d.day)):
        part = f'{day}-de-{MESES[d.month - 1]}-de-{d.year}'
        u = f'{SITE}{slug}-del-{part}-sorteo-{sorteo}' if kind == 'loteria' else f'{SITE}{slug}-para-el-{part}'
        if u not in out:
            out.append(u)
    return out


# --------------------------------------------------------------------------
# Parsers
# --------------------------------------------------------------------------
def _flat(text):
    return re.sub(r'\s+', ' ', text)


def parse_hub(text, kind):
    """Linhas da tabela de últimos sorteos: {data: {number, series?, drawNumber?, signo?}}."""
    t = _flat(text)
    out = {}
    if kind == 'loteria':
        rx = re.compile(r'\b(\d{1,5})\s+' + TEXT_DATE + r'\s+(\d{4})\s+Serie\s*:?\s*(\d{3})\b', re.I)
        for m in rx.finditer(t):
            d = _d(m.group(2), m.group(3), m.group(4))
            if d:
                out[d] = {'drawNumber': int(m.group(1)), 'number': m.group(5), 'series': m.group(6)}
    else:
        rx = re.compile(r'(?:\b(\d{1,6})\s+)?' + TEXT_DATE + r'\s+(\d{4})\b(?!\s+de\s)(?:\s+(?:Signo\s+)?([A-Za-zÁÉÍÓÚáéíóú]+))?', re.I)
        for m in rx.finditer(t):
            d = _d(m.group(2), m.group(3), m.group(4))
            if not d:
                continue
            row = {'number': m.group(5)}
            if m.group(1):
                row['drawNumber'] = int(m.group(1))
            sg = _signo(m.group(6) or '')
            if sg:
                row['signo'] = sg
            out[d] = row
    return out


def _signo(word):
    w = re.sub('[áéíóú]', lambda m: 'aeiou'['áéíóú'.index(m.group())], word.lower())
    return _SIGNO_NORM.get(w)


def _head(page_html):
    """Título + meta description (costumam trazer o resultado em uma frase)."""
    bits = []
    m = re.search(r'<title[^>]*>(.*?)</title>', page_html, re.S | re.I)
    if m:
        bits.append(m.group(1))
    for m in re.finditer(r'<meta[^>]+(?:name|property)=["\'](?:description|og:description|og:title)["\'][^>]*>', page_html, re.I):
        c = re.search(r'content=["\']([^"\']*)["\']', m.group(0), re.I)
        if c:
            bits.append(c.group(1))
    import html as _h
    return _flat(_h.unescape(' . '.join(bits)))


def _join_digits(t):
    """'2 6 8 7' (cifras em caixinhas separadas) → '2687'."""
    return re.sub(r'(?<![\d])(\d)\s(\d)\s(\d)\s(\d)(?![\d])', r'\1\2\3\4', t)


def canonical(page_html):
    m = re.search(r'<link[^>]+rel=["\']canonical["\'][^>]*>', page_html, re.I)
    if not m:
        return None
    h = re.search(r'href=["\']([^"\']+)["\']', m.group(0))
    return h.group(1).rstrip('/') if h else None


def parse_draw(page_html, kind):
    """Resultado principal de uma página de sorteo. A data e o número do sorteo vêm do link."""
    text, links = S.extract(page_html)
    body = _join_digits(_flat(text))
    head = _join_digits(_head(page_html))
    out = {}
    # 1) A página lista as combinações: "4 cifras 1449, 3 cifras 449, ..." — o mais seguro.
    m = re.search(r'\b4\s*cifras\b\D{0,12}?(\d{4})\b', body, re.I)
    if m:
        out['number'] = m.group(1)
    if kind == 'loteria':
        rx = re.compile(r'\b(\d{4})\b[^\d]{0,40}?\bSerie\b\s*(?:N[°º.o]*\s*)?:?\s*(\d{3})\b', re.I)
        m2 = rx.search(head) or rx.search(body)
        if m2:
            if 'number' in out and out['number'] != m2.group(1):
                return None, links  # duas leituras diferentes: não arrisca
            out['number'], out['series'] = m2.group(1), m2.group(2)
        if 'series' not in out:
            m3 = re.search(r'\bSerie\b\s*(?:N[°º.o]*\s*)?:?\s*(\d{3})\b', body, re.I)
            if m3:
                out['series'] = m3.group(1)
        if 'number' not in out or 'series' not in out:
            return None, links
    else:
        if 'number' not in out:
            m5 = re.search(r'\bfue(?:\s+el)?\s*:?\s*(\d{4})\b', body + ' ' + head, re.I)
            if m5:
                out['number'] = m5.group(1)
        if 'number' not in out:
            # "… 18 de diciembre de 2026: 5115" no título/descrição, ou "Resultado 5115" no corpo
            m4 = re.search(TEXT_DATE + r'\D{0,25}?\b(\d{4})\b(?!\s+de\s)', head, re.I) or \
                re.search(r'\b(?:Resultado|N[uú]mero ganador)\b\D{0,20}?\b(\d{4})\b(?!\s+de\s)', body, re.I)
            if m4:
                out['number'] = m4.groups()[-1]
        if 'number' not in out:
            return None, links
        q = re.search(r'(?:\b5\s*ta\b|\bquinta\b|\b5\.?\s*ª)\s*(?:cifra)?\s*:?\s*(\d)\b', body, re.I)
        if q:
            out['quinta'] = q.group(1)
        sg = None
        ms = re.search(r'\bSigno\b\s*:?\s*([A-Za-zÁÉÍÓÚáéíóú]+)', head + ' ' + body, re.I)
        if ms:
            sg = _signo(ms.group(1))
        if sg:
            out['signo'] = sg
    return out, links


def parse_headline(text):
    """(data, número do sorteo|None) do destaque "Último resultado …" / "El sorteo más reciente…"."""
    t = _flat(text)
    m = re.search(r'm[áa]s reciente\s+es\s+el\s+(\d{1,6})\D{0,40}?' + TEXT_DATE, t, re.I)
    if m:
        d = _d(m.group(2), m.group(3), m.group(4))
        return (d, int(m.group(1))) if d else None
    m = re.search(r'(?:[ÚU]ltimo resultado|m[áa]s reciente)\D{0,60}?' + TEXT_DATE + r'(?:\D{0,20}?Sorteo\s*(\d{1,6}))?', t, re.I)
    if not m:
        m = re.search(r'Sorteo\s*(\d{1,6})\D{0,40}?' + TEXT_DATE, t, re.I)
        if not m:
            return None
        d = _d(m.group(2), m.group(3), m.group(4))
        return (d, int(m.group(1))) if d else None
    d = _d(m.group(1), m.group(2), m.group(3))
    return (d, int(m.group(4)) if m.group(4) else None) if d else None


def valid(kind, d, today):
    if not re.fullmatch(r'\d{4}', d.get('number') or ''):
        return False
    if kind == 'loteria' and not re.fullmatch(r'\d{3}', d.get('series') or ''):
        return False
    if d.get('drawNumber') is not None and not isinstance(d['drawNumber'], int):
        return False
    if d.get('quinta') is not None and not re.fullmatch(r'\d', d['quinta']):
        return False
    try:
        dd = date.fromisoformat(d['drawDate'])
    except (KeyError, ValueError):
        return False
    return dd <= today


def same(a, b, kind):
    """Leitura da página do sorteo × linha da lista."""
    if a['number'] != b['number']:
        return False
    if kind == 'loteria' and a.get('series') != b.get('series'):
        return False
    if a.get('signo') and b.get('signo') and a['signo'] != b['signo']:
        return False
    return True


# --------------------------------------------------------------------------
# Arquivos
# --------------------------------------------------------------------------
def game_path(gid):
    folder = 'loterias' if GAMES[gid][0] == 'loteria' else 'chances'
    return os.path.join(DATA, folder, f'{gid}.json'), f'{folder}/{gid}.json'


def load_game(gid):
    path, _ = game_path(gid)
    raw = S.load_json(path, {})
    return {date.fromisoformat(d['drawDate']): d for d in raw.get(gid, []) if d.get('drawDate')}


def record(kind, d, parsed, sorteo):
    r = {'drawDate': d.isoformat(), 'number': parsed['number']}
    if kind == 'loteria':
        r['series'] = parsed['series']
    n = sorteo or parsed.get('drawNumber')
    if n:
        r['drawNumber'] = n
    for k in ('quinta', 'signo'):
        if parsed.get(k):
            r[k] = parsed[k]
    if kind == 'loteria':
        r = {k: r[k] for k in ('drawNumber', 'drawDate', 'number', 'series') if r.get(k) is not None}
    return r


def clean_rows(gid, rows):
    """Arruma o que vem torto das fontes antigas, sem perder resultados:

    • o mesmo sorteo (número + resultado) em duas datas vizinhas (página do dia
      anterior mostrando o sorteo do feriado): fica só uma, de preferência no
      dia da semana da lotería;
    • número de sorteo fora da sequência (sorteos extraordinários, "sorteo 10"):
      o resultado fica, só o número sai.

    Devolve (linhas, avisos).
    """
    notes = []
    kind = GAMES[gid][0]
    weekday = GAMES[gid][3] if kind == 'loteria' else None
    # 1) duplicados
    by_key = {}
    for r in rows:
        if r.get('drawNumber') is None:
            continue
        by_key.setdefault((r['drawNumber'], r['number'], r.get('series')), []).append(r)
    drop = set()
    for group in by_key.values():
        if len(group) < 2:
            continue
        keep = next((r for r in group if date.fromisoformat(r['drawDate']).isoweekday() == weekday), group[-1])
        for r in group:
            if r is not keep:
                drop.add(id(r))
                notes.append(f'{gid}: sorteo {r["drawNumber"]} repetido em {r["drawDate"]} — ficou {keep["drawDate"]}')
    rows = [r for r in rows if id(r) not in drop]
    # 2) números fora da sequência
    idx = [i for i, r in enumerate(rows) if r.get('drawNumber') is not None]
    bad = set()
    for k, i in enumerate(idx):
        n = rows[i]['drawNumber']
        p = rows[idx[k - 1]]['drawNumber'] if k > 0 else None
        q = rows[idx[k + 1]]['drawNumber'] if k + 1 < len(idx) else None
        if p is not None and q is not None:
            ok = p < n < q if p < q else True
        elif p is not None:
            ok = n > p
        elif q is not None:
            ok = n < q
        else:
            ok = True
        if not ok:
            bad.add(i)
    for i in sorted(bad):
        r = dict(rows[i])
        notes.append(f'{gid}: sorteo {r.pop("drawNumber")} ({r["drawDate"]}) fora de sequência — guardado sem o número')
        rows[i] = r
    # 3) o que ainda sobrar fora de ordem perde o número (nunca bloqueia a gravação)
    last = None
    for i, r in enumerate(rows):
        n = r.get('drawNumber')
        if n is None:
            continue
        if last is not None and n <= last:
            r = dict(r)
            r.pop('drawNumber')
            rows[i] = r
            continue
        last = n
    return rows, notes


def check_order(gid, rows, problems):
    """Número do sorteo tem que crescer com a data."""
    last = None
    for r in rows:
        n = r.get('drawNumber')
        if n is None:
            continue
        if last is not None and n <= last:
            problems.append(f'{gid}: sorteo {n} ({r["drawDate"]}) fora de ordem')
            return False
        last = n
    return True


def write_index(estado, today):
    """Refaz indice.json e recentes.json a partir dos arquivos de cada jogo."""
    indice = S.load_json(INDICE, {'loterias': {}, 'chances': {}})
    recentes = {'loterias': {}, 'chances': {}}
    since = today - timedelta(days=RECENT_DAYS)
    old_rec = S.load_json(RECENTES, {})
    for gid in GAMES:
        kind = GAMES[gid][0]
        group = 'loterias' if kind == 'loteria' else 'chances'
        rows_map = load_game(gid)
        rows = [rows_map[k] for k in sorted(rows_map)]
        if not rows:
            continue
        _, rel = game_path(gid)
        nums = [r['drawNumber'] for r in rows if r.get('drawNumber')]
        floor = HIST_DESDE[kind]
        indice.setdefault(group, {})[gid] = {
            'nome': GAMES[gid][2], 'arquivo': rel, 'total': len(rows),
            'primeiraData': rows[0]['drawDate'], 'ultimaData': rows[-1]['drawDate'],
            'ultimoSorteo': max(nums) if nums else None,
            'completo': rows[0]['drawDate'] <= (floor + timedelta(days=10)).isoformat(),
        }
        recentes[group][gid] = [r for r in rows if r['drawDate'] >= since.isoformat()]
    recentes['desde'] = since.isoformat()
    cmp_old = {k: v for k, v in old_rec.items() if k not in ('updatedAt',)}
    stamp = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    if cmp_old != recentes:
        recentes['updatedAt'] = stamp
        S.write_if_changed(RECENTES, recentes)
        indice['updatedAt'] = stamp
    indice['fontes'] = ['resultadodelaloteria.com', 'nacionalloteria.com']
    indice.pop('fonte', None)
    indice['recentesDesde'] = since.isoformat()
    S.write_if_changed(INDICE, indice)


# --------------------------------------------------------------------------
# Execução
# --------------------------------------------------------------------------
BLOQUEADO = 3   # código de saída: o site recusou o acesso (não é erro do coletor)


def run(only=None, fetch=None, today=None):
    today = today or S.today_co()
    games = {g: GAMES[g] for g in GAMES if not only or g in only}
    estado = S.load_json(ESTADO, {})
    fetch = fetch or S.Fetcher(MAX_REQUESTS)
    problems, broken = [], set()

    def warn(msg):
        problems.append(msg)
        log(f'  [aviso] {msg}')
    have = {g: load_game(g) for g in games}
    frontier = {g: {} for g in games}      # data -> (url, sorteo) ainda não lidas
    for g in games:                         # links guardados da execução anterior
        for k, v in estado.get(g, {}).get('proximos', {}).items():
            frontier[g][date.fromisoformat(k)] = (v[0], v[1])
    trusted = {g: False for g in games}     # parser conferido com a lista nesta execução
    for g in games:                         # pediu para descer mais (HIST_DESDE menor): reabre
        st = estado.get(g, {})
        floor = HIST_DESDE[games[g][0]].isoformat()
        # 'ate' = até onde já foi completado (versões antigas não gravavam: reabre por segurança)
        if st.get('completo') and st.get('ate', '9999-12-31') > floor:
            st['completo'] = False
    added = {g: 0 for g in games}

    def save():
        """Grava tudo que já foi lido (chamado de tempos em tempos e no fim)."""
        for gid in games:
            if gid in broken or not have[gid]:
                continue          # jogos com parser suspeito ficam como estavam
            rows, notes = clean_rows(gid, [have[gid][k] for k in sorted(have[gid])])
            for n in notes[:5]:
                warn(n)
            have[gid] = {date.fromisoformat(r['drawDate']): r for r in rows}
            path, _ = game_path(gid)
            S.write_if_changed(path, {gid: rows})
        for gid in games:
            if not have[gid]:
                continue
            older = sorted((d for d in frontier[gid] if d not in have[gid]), reverse=True)[:20]
            st = estado.setdefault(gid, {})
            st['proximos'] = {d.isoformat(): list(frontier[gid][d]) for d in older}
            st['desde'] = min(have[gid]).isoformat()
        S.write_if_changed(ESTADO, estado)
        write_index(estado, today)

    t0 = time.time()
    reads = [0]

    def progress(gid, rec):
        reads[0] += 1
        extra = f'-{rec["series"]}' if rec.get('series') else ''
        extra += f' quinta {rec["quinta"]}' if rec.get('quinta') else ''
        extra += f' {rec["signo"]}' if rec.get('signo') else ''
        log(f'  {gid:<18} {rec["drawDate"]}  {rec["number"]}{extra}   (total {len(have[gid])})')
        if reads[0] % SAVE_EVERY == 0:
            save()
            mins = (time.time() - t0) / 60
            log(f'--- {reads[0]} sorteos lidos, {fetch.used} páginas em {mins:.0f} min — salvo em data/ ---')

    def read(gid, d, url, sorteo, hub_row=None):
        kind, slug = games[gid][0], games[gid][1]
        page = fetch.get(url)
        if page is None:
            return 'nao_existe'
        can = canonical(page)
        if can and can == (SITE + slug).rstrip('/'):
            return 'nao_existe'   # o site devolve a página do jogo quando o sorteo não existe mais
        parsed, links = parse_draw(page, kind)
        for dd, v in draw_links(links, slug).items():
            if dd not in have[gid]:
                frontier[gid].setdefault(dd, v)
        if parsed is None:
            S.save_debug(f'{gid.lower()}_{d.isoformat()}.html', page)
            return 'nao_lido'
        rec = record(kind, d, parsed, sorteo)
        if not valid(kind, rec, today):
            S.save_debug(f'{gid.lower()}_{d.isoformat()}.html', page)
            return 'nao_lido'
        if hub_row is not None:
            if not same(parsed, hub_row, kind):
                S.save_debug(f'{gid.lower()}_{d.isoformat()}.html', page)
                warn(f'{gid} {d}: página do sorteo leu {parsed["number"]} mas a lista diz '
                                f'{hub_row["number"]} — parser suspeito, jogo não gravado')
                broken.add(gid)
                return 'divergente'
            trusted[gid] = True
            if hub_row.get('drawNumber') and not rec.get('drawNumber'):
                rec['drawNumber'] = hub_row['drawNumber']
        elif not trusted[gid]:
            return 'sem_conferencia'
        have[gid][d] = rec
        added[gid] += 1
        progress(gid, rec)
        return 'ok'

    blocked = None
    try:
        # 1) Novos: página do jogo + página de cada sorteo que ainda não temos
        log(f'Coletando {len(games)} jogos (até {fetch.budget} páginas, pausa de {S.DELAY:g} s entre páginas).')
        log('1/2 Sorteos novos')
        for gid, (kind, slug, name, *_) in games.items():
            log(f'{gid}: lendo a lista…')
            page = fetch.get(SITE + slug)
            if not page:
                warn(f'{gid}: página do jogo indisponível')
                broken.add(gid)
                continue
            text, links = S.extract(page)
            hub = parse_hub(text, kind)
            found = draw_links(links, slug)
            if not hub or not found:
                S.save_debug(f'{gid.lower()}_lista.html', page)
                warn(f'{gid}: não consegui ler a lista de sorteos (ver debug)')
                broken.add(gid)
                continue
            # Confere o parser pelo sorteo mais recente da lista que já temos ou, se for novo, lendo-o.
            # O sorteo mais recente aparece em destaque, fora da tabela e às vezes sem link:
            # monta o endereço dele pela data (e número, nas loterías) e confere depois.
            head = parse_headline(text)
            if head is None and found:
                # sem frase reconhecível: a data mais nova citada na página (até hoje)
                dates = [_d(*m.groups()) for m in re.finditer(TEXT_DATE, _flat(text), re.I)]
                newest = max([x for x in dates if x and x <= today] or [None], key=lambda x: x or date.min)
                if newest and newest > max(found):
                    head = (newest, None)
            if head and head[0] not in found and head[0] not in have[gid]:
                hd, hn = head
                if kind == 'loteria' and hn is None:
                    nums = [v[1] for v in found.values() if v[1]] + [r.get('drawNumber') for r in have[gid].values() if r.get('drawNumber')]
                    hn = (max(nums) + 1) if nums else None
                if kind == 'chance' or hn is not None:
                    found[hd] = (draw_urls(gid, hd, hn)[0], hn if kind == 'loteria' else None)
            pending = sorted((d for d in found if d not in have[gid]), reverse=True)
            for d in sorted(found, reverse=True):
                if d in have[gid] and d in hub:
                    if same(have[gid][d], hub[d], kind):
                        trusted[gid] = True
                    else:
                        warn(f'{gid} {d}: o que está salvo diverge da lista do site')
                    break
            deferred = []
            for d in pending:
                url, sorteo = found[d]
                st = read(gid, d, url, sorteo, hub.get(d))
                if gid in broken:
                    break
                if st == 'sem_conferencia':
                    # sorteo sem linha na lista (ex.: o destaque do dia): lê depois de conferir o parser
                    deferred.append(d)
            if trusted[gid] and gid not in broken:
                for d in deferred:
                    url, sorteo = found[d]
                    if read(gid, d, url, sorteo) == 'nao_existe':
                        # dia sem zero à esquerda, se o primeiro endereço não abriu
                        for alt in draw_urls(gid, d, sorteo)[1:]:
                            if read(gid, d, alt, sorteo) != 'nao_existe':
                                break
            if not have[gid] and not trusted[gid]:
                warn(f'{gid}: não consegui ler nenhum sorteo (páginas em debug/) — nada gravado')
                broken.add(gid)

        # 2) Histórico para trás, revezando entre os jogos
        log('2/2 Histórico (desce revezando entre os jogos; pode parar com Ctrl+C e continuar depois)')
        active = [g for g in games if g not in broken and trusted[g] and have[g]
                  and (not estado.get(g, {}).get('completo')
                       or any(d not in have[g] and d >= HIST_DESDE[games[g][0]] for d in frontier[g]))]
        rediscovered = set()
        while active:
            for gid in list(active):
                floor = HIST_DESDE[games[gid][0]]
                oldest = min(have[gid])
                st = estado.setdefault(gid, {})
                gap = any(d >= floor and d not in have[gid] for d in frontier[gid])
                if oldest <= floor and not gap:
                    st['completo'] = True
                    st['ate'] = floor.isoformat()
                    active.remove(gid)
                    continue
                # inclui buracos no meio (ex.: semanas sem rodar), não só o que é mais antigo
                cands = [d for d in frontier[gid] if d >= floor and d not in have[gid]]
                if not cands:
                    if gid in rediscovered:
                        # nem a página do mais antigo aponta para trás: o site não tem mais
                        st['completo'] = True
                        st['ate'] = '0001-01-01'   # início do site: não adianta pedir mais
                        active.remove(gid)
                        continue
                    rediscovered.add(gid)
                    for u in draw_urls(gid, oldest, have[gid][oldest].get('drawNumber')):
                        page = fetch.get(u)
                        if page:
                            for dd, v in draw_links(S.extract(page)[1], games[gid][1]).items():
                                if dd not in have[gid]:
                                    frontier[gid].setdefault(dd, v)
                            break
                    continue
                d = max(cands)
                url, sorteo = frontier[gid][d]
                status = read(gid, d, url, sorteo)   # se o orçamento acabar aqui, o link continua guardado
                frontier[gid].pop(d, None)
                if status == 'ok':
                    st['falhas'] = 0
                    rediscovered.discard(gid)
                elif status in ('nao_lido', 'divergente'):
                    warn(f'{gid} {d}: não consegui ler (histórico) — ver debug')
                    st['falhas'] = st.get('falhas', 0) + 1
                    if st['falhas'] >= 5:
                        active.remove(gid)
    except S.BudgetExceeded:
        log(f'Orçamento de {fetch.budget} páginas usado; o histórico continua na próxima execução.')
    except KeyboardInterrupt:
        log('\nInterrompido — salvando o que já foi lido. Rode de novo para continuar.')
    except urllib.error.HTTPError as e:
        if e.code not in (403, 429):
            raise
        blocked = e.code

    save()
    if blocked:
        log(f'\nresultadodelaloteria.com recusou o acesso (HTTP {blocked}) depois de {fetch.used} páginas. '
            'O site bloqueia servidores como o do GitHub Actions; rode em casa: ./rodar_em_casa.sh '
            '(ou rodar_em_casa.bat no Windows).')
        return BLOQUEADO

    log(f'\nResumo — páginas: {fetch.used}, tempo: {(time.time() - t0) / 60:.0f} min.')
    for gid in games:
        if added[gid] or gid in broken:
            n = len(have[gid])
            log(f'{gid}: +{added[gid]} (total {n}{", desde " + min(have[gid]).isoformat() if n else ""})'
                  f'{" — PARSER SUSPEITO" if gid in broken else ""}')
    for p in problems:
        log(f'[aviso] {p}')
    # Falha o job (o GitHub avisa) se algum jogo ficou sem conseguir ler sorteos novos.
    return 1 if broken else 0


def offline(path, gid):
    with open(path, encoding='utf-8') as f:
        page = f.read()
    kind, slug = GAMES[gid][0], GAMES[gid][1]
    text, links = S.extract(page)
    print('Como página de sorteo:', parse_draw(page, kind)[0])
    hub = parse_hub(text, kind)
    print('Como lista:', len(hub), 'linhas', dict(list(sorted(hub.items(), reverse=True))[:3]))
    print('Links de sorteo:', len(draw_links(links, slug)))


if __name__ == '__main__':
    args = sys.argv[1:]
    if args and args[0] == '--offline':
        offline(args[1], args[2].upper())
        sys.exit(0)
    only = None
    if '--so' in args:
        only = {x.strip().upper() for x in args[args.index('--so') + 1].split(',')}
        unknown = only - set(GAMES)
        if unknown:
            sys.exit(f'Jogos desconhecidos: {", ".join(sorted(unknown))}. Disponíveis: {", ".join(GAMES)}')
    sys.exit(run(only))
