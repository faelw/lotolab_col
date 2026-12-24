#!/usr/bin/env python3
"""Scraper do LotoLab Colombia — Baloto, Revancha e MiLoto (fonte: baloto.com).

Só biblioteca padrão do Python (nada de pip install).

O que faz a cada execução:
  1. Descobre o último sorteo publicado de cada modalidade (páginas de resultados).
  2. Baixa os sorteos novos (página individual de cada sorteo).
  3. Com o orçamento de requisições que sobrar, completa o histórico para trás
     (backfill) — o histórico inteiro entra ao longo de algumas execuções.
  4. Valida tudo e grava os arquivos que o app lê:
       data/historico_colombia.json   {"BALOTO":[...], "REVANCHA":[...], "MILOTO":[...]}
       data/resumo_tela_principal.json últimos 10 de cada + próximo acumulado
       data/estado.json               até onde o backfill já foi

Respeita o robots.txt do baloto.com: NÃO usa listagens com ?page= nem /api/;
usa só as páginas de cada sorteo, com pausa entre requisições.

Se uma página não puder ser lida, o HTML vai para debug/ (o workflow guarda
como artefato) para ajustar o parser sem adivinhar.

Uso:
  python3 scraper.py                    # normal
  MAX_REQUESTS=600 python3 scraper.py   # mais páginas por execução (backfill)
  python3 scraper.py --offline arquivo.html baloto 2750   # testa o parser numa página salva
"""
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, 'data')
DEBUG = os.path.join(ROOT, 'debug')
HIST = os.path.join(DATA, 'historico_colombia.json')
RESUMO = os.path.join(DATA, 'resumo_tela_principal.json')
ESTADO = os.path.join(DATA, 'estado.json')

BASE = 'https://www.baloto.com'
USER_AGENT = 'LotoLabColombiaBot/1.0 (+https://github.com/faelw/lotolab_col; resultados publicos)'
DELAY = float(os.environ.get('REQUEST_DELAY', '1.5'))
MAX_REQUESTS = int(os.environ.get('MAX_REQUESTS', '400'))
MISSES_TO_STOP = 8   # páginas seguidas sem sorteo válido = chegou ao início do formato atual
RECENT = 10
# Primeiro sorteo do formato atual de cada jogo. Antes disso a matriz era outra
# (Baloto 6/45 até abril/2017) e os números não servem para conferir jogos.
FORMAT_START = {'BALOTO': 1671, 'REVANCHA': 1671, 'MILOTO': 1}

COLOMBIA = timezone(timedelta(hours=-5))

GAMES = {
    # chave: (maior número, tem Superbalota, URL da página do sorteo, dias de sorteo (0=seg))
    'BALOTO': (43, True, BASE + '/resultados-baloto/{n}', {0, 2, 5}),
    'REVANCHA': (43, True, BASE + '/resultados-revancha/{n}', {0, 2, 5}),
    'MILOTO': (39, False, BASE + '/miloto/resultados-miloto/{n}/', {0, 1, 3, 4}),
}
LATEST_PAGES = {
    'BALOTO': BASE + '/resultados',
    'REVANCHA': BASE + '/resultados',
    'MILOTO': BASE + '/miloto/resultados/',
}
LINK_RE = {
    'BALOTO': re.compile(r'/resultados-baloto/(\d+)'),
    'REVANCHA': re.compile(r'/resultados-revancha/(\d+)'),
    'MILOTO': re.compile(r'/miloto/resultados-miloto/(\d+)'),
}

MONTHS = {
    'enero': 1, 'febrero': 2, 'marzo': 3, 'abril': 4, 'mayo': 5, 'junio': 6, 'julio': 7,
    'agosto': 8, 'septiembre': 9, 'setiembre': 9, 'octubre': 10, 'noviembre': 11, 'diciembre': 12,
}
DATE_RE = re.compile(
    r'(?:lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo)?,?\s*(\d{1,2})\s+de\s+'
    r'(enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre)'
    r'\s+(?:de|del)\s+(\d{4})',
    re.I,
)
NUMERIC_DATE_RE = re.compile(r'\b(\d{1,2})/(\d{1,2})/(\d{4})\b')


def today_co():
    return datetime.now(COLOMBIA).date()


# --------------------------------------------------------------------------
# HTML → texto (tokens) + links
# --------------------------------------------------------------------------
class _TextExtractor(HTMLParser):
    BLOCK = {'p', 'div', 'li', 'tr', 'td', 'th', 'br', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
             'span', 'section', 'article', 'img', 'table', 'ul', 'ol', 'strong', 'b', 'label'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.links = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'noscript', 'select', 'option', 'svg'):
            # <select>/<option> ficam de fora: o verificador de boletos tem listas 1..43
            self._skip += 1
        if tag == 'a':
            href = dict(attrs).get('href')
            if href:
                self.links.append(href)
        if tag in self.BLOCK:
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'noscript', 'select', 'option', 'svg') and self._skip:
            self._skip -= 1
        if tag in self.BLOCK:
            self.parts.append('\n')

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def extract(page_html):
    p = _TextExtractor()
    p.feed(page_html)
    text = html.unescape(''.join(p.parts))
    text = re.sub(r'[ \t\r\f\v]+', ' ', text)
    text = re.sub(r'\n\s*\n+', '\n', text)
    return text, p.links


# --------------------------------------------------------------------------
# Parser de uma página de sorteo
# --------------------------------------------------------------------------
def _tokens(text):
    """Tokens com a posição no texto. Números unidos por hífen (03-24-26-33-38)
    viram tokens separados."""
    out = []
    for m in re.finditer(r'\S+', text):
        tok = m.group(0).strip('.,;:()[]')
        if re.fullmatch(r'\d{1,2}(?:-\d{1,2}){4,5}', tok):
            pos = m.start()
            for part in tok.split('-'):
                out.append((part, pos))
            continue
        out.append((tok, m.start()))
    return out


def _is_ball(tok):
    return re.fullmatch(r'\d{1,2}', tok) is not None


def find_numbers(text, game):
    """Primeira sequência isolada de números que forma um sorteo válido.
    Devolve (balls ordenados, superbalota|None, posição no texto) ou None."""
    max_n, has_bonus, _, _ = GAMES[game]
    toks = _tokens(text)
    i = 0
    while i < len(toks):
        if not _is_ball(toks[i][0]):
            i += 1
            continue
        j = i
        while j < len(toks) and _is_ball(toks[j][0]):
            j += 1
        run = [int(t[0]) for t in toks[i:j]]
        pos = toks[i][1]
        balls, sb = None, None
        if len(run) == 5:
            balls = run
            if has_bonus:
                # Superbalota logo depois de um rótulo ("+", "Súper Balota"...).
                for k in range(j, min(j + 6, len(toks))):
                    if _is_ball(toks[k][0]):
                        if k + 1 >= len(toks) or not _is_ball(toks[k + 1][0]):
                            sb = int(toks[k][0])
                        break
        elif len(run) == 6 and has_bonus:
            balls, sb = run[:5], run[5]
        if balls is not None and len(set(balls)) == 5 and all(1 <= b <= max_n for b in balls):
            if not has_bonus:
                return sorted(balls), None, pos
            if sb is not None and 1 <= sb <= 16:
                return sorted(balls), sb, pos
        i = j
    return None


def _dates_with_pos(text):
    out = []
    for m in DATE_RE.finditer(text):
        try:
            out.append((date(int(m.group(3)), MONTHS[m.group(2).lower()], int(m.group(1))), m.start()))
        except ValueError:
            pass
    for m in NUMERIC_DATE_RE.finditer(text):
        try:
            out.append((date(int(m.group(3)), int(m.group(2)), int(m.group(1))), m.start()))
        except ValueError:
            pass
    return out


def find_date(text, near_pos, game, today=None):
    """Data do sorteo: entre as datas até hoje, a mais próxima ANTES dos números
    (o título do sorteo vem antes das bolas; tabelas de outros sorteos vêm
    depois). Sem nenhuma antes, a mais próxima depois. Empate → dia de sorteo."""
    today = today or today_co()
    days = GAMES[game][3]
    cands = [(d, p) for d, p in _dates_with_pos(text) if d <= today]
    if not cands:
        return None
    cands.sort(key=lambda c: (0 if c[1] <= near_pos else 1, abs(c[1] - near_pos), 0 if c[0].weekday() in days else 1))
    return cands[0][0]


def _money(s):
    """'$26.400' / '26.400 millones' / '$21.600.000.000' → pesos (int)."""
    m = re.search(r'\$?\s*([\d][\d\.,]*)\s*(mil\s+millones|millones)?', s, re.I)
    if not m:
        return None
    raw = m.group(1).replace('.', '').replace(',', '')
    if not raw.isdigit():
        return None
    v = int(raw)
    unit = re.sub(r'\s+', ' ', (m.group(2) or '').lower())
    if unit == 'mil millones':
        v *= 1_000_000_000
    elif unit or v < 1_000_000:
        # Acumulados aparecem em milhões ("$26.400" + "MILLONES"). Valores
        # menores que 1 milhão sem unidade são tratados como milhões.
        v *= 1_000_000
    return v


def find_jackpot(text):
    """Acumulado em jogo no sorteo (opcional)."""
    m = re.search(r'acumulado\s+del\s+sorteo[^\n]*\n?([^\n]{0,60})', text, re.I)
    if m:
        v = _money(m.group(0))
        if v:
            return v
    return None


# --------------------------------------------------------------------------
# Rateio (premios por categoría) e próximo sorteo
# --------------------------------------------------------------------------
_AMOUNT = r'\$\s*\d{1,3}(?:\.\d{3})*'
_COUNT = r'(?<![\d.$])\d{1,3}(?:\.\d{3})*(?![\d])'
_LABEL = r'(?<![\d$.])([0-5])(?:\s*aciertos?)?(\s*\+\s*SB)?(?=\s)'


def _pesos(s):
    """'$55.948.250' → 55948250 (valor exato, sem a regra de 'millones')."""
    raw = re.sub(r'[^\d]', '', s)
    return int(raw) if raw else None


def parse_prizes(text, game):
    """Tabela de premios: [{label, winners, amount (por ganador), total}] ou [].

    A ordem das colunas pode variar (Baloto: ACIERTOS, PREMIO TOTAL, GANADORES, PREMIO POR
    GANADOR). Em cada linha há dois valores em $ e um número de ganadores; o total é o que
    bate com ganadores × premio por ganador.
    """
    t = re.sub(r'\s+', ' ', text)
    start = re.search(r'\bACIERTOS\b', t, re.I)
    if not start:
        return []
    zone = t[start.end():start.end() + 3000]
    row = re.compile(_LABEL + r'\s+((?:(?:' + _AMOUNT + r')|(?:' + _COUNT + r'))(?:\s+(?:(?:' + _AMOUNT +
                     r')|(?:' + _COUNT + r'))){2})')
    out, seen = [], set()
    has_bonus = GAMES[game][1]
    for m in row.finditer(zone):
        label = m.group(1) + (' + SB' if m.group(2) else '')
        if label in seen:
            break
        cells = re.findall(_AMOUNT + '|' + _COUNT, m.group(3))
        money = [_pesos(c) for c in cells if c.startswith('$')]
        counts = [_pesos(c) for c in cells if not c.startswith('$')]
        if len(money) != 2 or len(counts) != 1:
            continue
        w = counts[0]
        a, b = money
        if w and a == b * w:
            total, each = a, b
        elif w and b == a * w:
            total, each = b, a
        elif not w and a == b == 0:
            total, each = 0, 0
        elif w and abs(a - b * w) <= w and abs(b - a * w) > w:   # arredondamento
            total, each = a, b
        elif w and abs(b - a * w) <= w:
            total, each = b, a
        else:
            continue
        if not has_bonus and '+ SB' in label:
            continue
        seen.add(label)
        out.append({'label': label, 'winners': w, 'amount': each, 'total': total})
        if len(out) >= 10:
            break
    return out if len(out) >= 3 else []


def parse_next(text, game, today=None):
    """Próximo sorteo citado na página: {'date': 'AAAA-MM-DD'?, 'estimate': pesos?}."""
    today = today or today_co()
    t = re.sub(r'\s+', ' ', text)
    out = {}
    m = re.search(r'PR[ÓO]XIMO\s+SORTEO\s*:?\s*(?:(?:lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo)\s*,?\s*)?'
                  r'(\d{1,2})\s+de\s+([a-záéíóú]+)(?:\s+(?:de|del)\s+(\d{4}))?', t, re.I)
    if m and m.group(2).lower() in MONTHS:
        mon, day = MONTHS[m.group(2).lower()], int(m.group(1))
        year = int(m.group(3)) if m.group(3) else today.year
        try:
            d = date(year, mon, day)
            if not m.group(3) and d < today - timedelta(days=7):
                d = date(year + 1, mon, day)
            out['date'] = d.isoformat()
        except ValueError:
            pass
    if game == 'MILOTO':
        m = re.search(r'acumulado\s+nuevo\D{0,30}(\$\s*[\d\.]+\s*(?:mil\s+millones|millones)?)', t, re.I)
        if m:
            out['estimate'] = _money(m.group(1))
    return out


def next_draw_date(game, last_iso):
    """Próximo dia de sorteo depois do último (pelo calendário; feriados podem mudar)."""
    d = date.fromisoformat(last_iso)
    days = GAMES[game][3]
    for _ in range(8):
        d += timedelta(days=1)
        if d.weekday() in days:
            return d.isoformat()
    return None


def contest_mentioned(text, n):
    """A página fala deste sorteo? (evita aceitar um redirecionamento para o último)."""
    with_dot = f'{n:,}'.replace(',', '.')
    return re.search(rf'(?<![\d.]){re.escape(str(n))}(?![\d])|(?<![\d.]){re.escape(with_dot)}(?![\d])', text) is not None


def parse_draw_page(page_html, game, n, today=None):
    """Página de UM sorteo → dict no formato do app, ou None se não deu para ler."""
    text, _ = extract(page_html)
    if not contest_mentioned(text, n):
        return None
    found = find_numbers(text, game)
    if not found:
        return None
    balls, sb, pos = found
    out = {'drawNumber': n, 'drawDate': None, 'balls': balls}
    d = find_date(text, pos, game, today=today)
    if d:
        out['drawDate'] = d.isoformat()
    if sb is not None:
        out['bonusBalls'] = [sb]
    jp = find_jackpot(text)
    if jp:
        out['prizeValue'] = jp
    prizes = parse_prizes(text, game)
    if prizes:
        out['prizes'] = prizes
    return out


def latest_contest(page_html, game):
    """Maior número de sorteo citado na página de resultados (links ou 'sorteo #N')."""
    text, links = extract(page_html)
    nums = [int(m.group(1)) for href in links for m in [LINK_RE[game].search(href)] if m]
    for m in re.finditer(r'sorteo\s*(?:#|n[°º.o]*)?\s*(\d{1,2}\.?\d{3}|\d{2,4})', text, re.I):
        nums.append(int(m.group(1).replace('.', '')))
    return max(nums) if nums else None


def next_jackpots(page_html):
    """Próximos acumulados da página /resultados: 'BALOTO' e 'REVANCHA' (opcional)."""
    text, _ = extract(page_html)
    vals = [_money(m.group(0)) for m in re.finditer(r'\$\s*[\d\.]+\s*\n?\s*millones', text, re.I)]
    vals = [v for v in vals if v]
    out = {}
    if len(vals) >= 1:
        out['BALOTO'] = vals[0]
    if len(vals) >= 2:
        out['REVANCHA'] = vals[1]
    return out


# --------------------------------------------------------------------------
# Rede
# --------------------------------------------------------------------------
class Fetcher:
    def __init__(self, budget):
        self.budget = budget
        self.used = 0
        self._last = 0.0

    def get(self, url):
        """HTML da URL; None em 404; levanta exceção em outros erros persistentes."""
        if self.used >= self.budget:
            raise BudgetExceeded()
        wait = DELAY - (time.time() - self._last)
        if wait > 0:
            time.sleep(wait)
        self.used += 1
        req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT, 'Accept-Language': 'es-CO,es;q=0.9'})
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    self._last = time.time()
                    return r.read().decode(r.headers.get_content_charset() or 'utf-8', errors='replace')
            except urllib.error.HTTPError as e:
                self._last = time.time()
                if e.code in (404, 410):
                    return None
                if e.code in (429, 500, 502, 503, 504) and attempt < 2:
                    time.sleep(10 * (attempt + 1))
                    continue
                raise
            except (urllib.error.URLError, TimeoutError):
                self._last = time.time()
                if attempt < 2:
                    time.sleep(10 * (attempt + 1))
                    continue
                raise
        return None


class BudgetExceeded(Exception):
    pass


def save_debug(name, page_html):
    os.makedirs(DEBUG, exist_ok=True)
    with open(os.path.join(DEBUG, name), 'w', encoding='utf-8') as f:
        f.write(page_html or '')


# --------------------------------------------------------------------------
# Arquivos
# --------------------------------------------------------------------------
def load_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def write_if_changed(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    text = json.dumps(obj, ensure_ascii=False, separators=(',', ':')) + '\n'
    old = open(path, encoding='utf-8').read() if os.path.exists(path) else None
    if old == text:
        return False
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)
    return True


def valid(game, d, today=None):
    max_n, has_bonus, _, _ = GAMES[game]
    b = d.get('balls') or []
    if len(b) != 5 or len(set(b)) != 5 or min(b) < 1 or max(b) > max_n:
        return False
    sb = d.get('bonusBalls')
    if has_bonus and (not sb or not 1 <= sb[0] <= 16):
        return False
    if not has_bonus and sb:
        return False
    if d.get('drawDate') and d['drawDate'] > (today or today_co()).isoformat():
        return False
    return True


def missing_ranges(numbers, lo, hi):
    """Faixas que faltam em [lo, hi], ex.: ['1671-2080', '2300']."""
    have, res, start = set(numbers), [], None
    for n in range(lo, hi + 2):
        miss = n <= hi and n not in have
        if miss and start is None:
            start = n
        elif not miss and start is not None:
            res.append(str(start) if start == n - 1 else f'{start}-{n - 1}')
            start = None
    return res


# --------------------------------------------------------------------------
# Execução
# --------------------------------------------------------------------------
def run():
    hist = load_json(HIST, {g: [] for g in GAMES})
    estado = load_json(ESTADO, {})
    by_game = {g: {d['drawNumber']: d for d in hist.get(g, []) if valid(g, d)} for g in GAMES}
    fetch = Fetcher(MAX_REQUESTS)
    problems = []
    unread_new = []  # sorteos NOVOS que não consegui ler → o job falha para avisar
    jackpots = {}
    latest_page_cache = {}
    next_info = {g: {} for g in GAMES}   # próximo sorteo (data / acumulado) lido nas páginas
    next_from = {g: 0 for g in GAMES}

    def scrape(game, n):
        url = GAMES[game][2].format(n=n)
        page = fetch.get(url)
        if page is None:
            return None, 'nao_existe'
        d = parse_draw_page(page, game, n)
        if d is None or not valid(game, d):
            save_debug(f'{game.lower()}_{n}.html', page)
            return None, 'nao_lido'
        if n >= next_from[game]:
            nx = parse_next(extract(page)[0], game)
            if nx:
                next_info[game] = nx
                next_from[game] = n
        return d, 'ok'

    try:
        # 1) Últimos sorteos
        for game in GAMES:
            url = LATEST_PAGES[game]
            if url not in latest_page_cache:
                latest_page_cache[url] = fetch.get(url) or ''
            page = latest_page_cache[url]
            latest = latest_contest(page, game) if page else None
            if game in ('BALOTO', 'REVANCHA') and page and not jackpots:
                jackpots = next_jackpots(page)
            known = max(by_game[game]) if by_game[game] else None
            if latest is None:
                if page:
                    save_debug(f'{game.lower()}_ultimos.html', page)
                problems.append(f'{game}: não achei o último sorteo na página de resultados')
                if known is None:
                    continue
                latest = known + 1  # tenta o próximo mesmo assim
            start = (known + 1) if known else latest
            for n in range(start, latest + 1):
                d, status = scrape(game, n)
                if d:
                    by_game[game][n] = d
                elif status == 'nao_lido':
                    unread_new.append(f'{game} {n}')
                    problems.append(f'{game} {n}: página baixada mas não consegui ler (ver o artefato debug)')
            print(f'{game}: último publicado {latest}, na base {max(by_game[game]) if by_game[game] else "-"}')

        for game in GAMES:
            page = latest_page_cache.get(LATEST_PAGES[game])
            if page and not next_info[game]:
                next_info[game] = parse_next(extract(page)[0], game)

        # 1b) Rateio dos últimos sorteos que ainda não têm (uma vez só por sorteo)
        for game in GAMES:
            misses_p = 0
            for n in sorted(by_game[game])[-RECENT:]:
                old = by_game[game][n]
                if old.get('prizes') or misses_p >= 2:
                    continue
                d, status = scrape(game, n)
                if d and d.get('prizes') and d['balls'] == old['balls']:
                    old['prizes'] = d['prizes']
                elif d or status == 'nao_lido':
                    misses_p += 1
                    if misses_p == 2:
                        url = GAMES[game][2].format(n=n)
                        problems.append(f'{game}: não achei a tabela de premios (rateio) em {url}')

        # 2) Backfill para trás, com o que sobrou do orçamento. Revezando uma
        #    página de cada modalidade por vez, para nenhuma ficar sem histórico
        #    enquanto outra usa todo o orçamento.
        cursors, misses, got = {}, {}, {}
        for game in GAMES:
            st = estado.setdefault(game, {'completo': False, 'falhas': 0})
            if st.get('completo') or not by_game[game]:
                continue
            # Começa do topo e desce pulando o que já existe: assim também
            # preenche buracos no meio, não só abaixo do mais antigo.
            cursors[game] = max(by_game[game]) - 1
            misses[game] = st.get('falhas', 0)
            got[game] = 0
        try:
            while cursors:
                for game in list(cursors):
                    n = cursors[game]
                    while n >= 1 and n in by_game[game]:
                        n -= 1
                    if n < FORMAT_START[game] or misses[game] >= MISSES_TO_STOP:
                        del cursors[game]
                        continue
                    d, _ = scrape(game, n)
                    if d:
                        by_game[game][n] = d
                        misses[game] = 0
                        got[game] += 1
                    else:
                        misses[game] += 1
                    cursors[game] = n - 1
        finally:
            for game in got:
                st = estado[game]
                st['falhas'] = misses[game]
                if misses[game] >= MISSES_TO_STOP or min(by_game[game]) <= FORMAT_START[game]:
                    st['completo'] = True
                    st['inicio'] = min(by_game[game])
                print(f'{game}: backfill +{got[game]} (desde {min(by_game[game])}){" — completo" if st["completo"] else ""}')
    except BudgetExceeded:
        print(f'Orçamento de {MAX_REQUESTS} requisições usado; o backfill continua na próxima execução.')

    # 3) Gravar
    result = {g: [by_game[g][k] for k in sorted(by_game[g])] for g in GAMES}
    for g in GAMES:
        dated = [d for d in result[g] if d.get('drawDate')]
        for a, b in zip(dated, dated[1:]):
            if b['drawDate'] < a['drawDate']:
                problems.append(f'{g}: sorteo {b["drawNumber"]} com data anterior ao {a["drawNumber"]}')
    # Cobertura: o app pode dizer "conferido em todo o histórico" só quando não falta nada.
    for g in GAMES:
        st = estado.setdefault(g, {})
        nums = [d['drawNumber'] for d in result[g]]
        st['formatoDesde'] = FORMAT_START[g]
        st['sorteos'] = len(nums)
        st['lacunas'] = missing_ranges(nums, FORMAT_START[g], max(nums)) if nums else []
        st['historicoCompleto'] = bool(nums) and not st['lacunas']
        if st['lacunas']:
            print(f'{g}: faltando {", ".join(st["lacunas"])}')
    changed = write_if_changed(HIST, result)
    resumo = {'fonte': 'baloto.com'}
    proximo = {}
    for g in GAMES:
        resumo[g] = [dict(d) for d in reversed(result[g][-RECENT:])]
        if not resumo[g]:
            continue
        last = resumo[g][0]
        nx = {'sorteo': last['drawNumber'] + 1}
        nd = next_info[g].get('date')
        if not nd or (last.get('drawDate') and nd <= last['drawDate']):
            nd = next_draw_date(g, last['drawDate']) if last.get('drawDate') else None
        if nd:
            nx['fecha'] = nd
        est = jackpots.get(g) if g in ('BALOTO', 'REVANCHA') else next_info[g].get('estimate')
        if est:
            nx['acumulado'] = est
        proximo[g] = nx
        # Campos que o app já lê no sorteo mais recente (card "Próximo sorteo")
        last['nextContest'] = nx['sorteo']
        if nd:
            last['nextDate'] = nd
        if est:
            last['nextEstimate'] = est
    resumo['proximo'] = proximo
    if jackpots:
        resumo['proximoAcumulado'] = jackpots
    old = load_json(RESUMO, {})
    old_cmp = {k: v for k, v in old.items() if k != 'updatedAt'}
    if old_cmp != resumo or changed:
        resumo['updatedAt'] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        write_if_changed(RESUMO, resumo)
    write_if_changed(ESTADO, estado)

    print(f'Requisições: {fetch.used}. ' + ', '.join(f'{g}={len(result[g])}' for g in GAMES))
    for p in problems:
        print('[aviso]', p)
    # Falha o job (o GitHub avisa por e-mail) se um sorteo novo não pôde ser lido
    # ou se não há dado nenhum. Falhas do backfill antigo não derrubam o job.
    if unread_new or not any(result.values()):
        return 1
    return 0


def offline(path, game, n):
    with open(path, encoding='utf-8') as f:
        page = f.read()
    print(json.dumps(parse_draw_page(page, game.upper(), int(n)), ensure_ascii=False, indent=2))
    print('último sorteo citado:', latest_contest(page, game.upper()))


if __name__ == '__main__':
    if len(sys.argv) >= 2 and sys.argv[1] == '--offline':
        offline(sys.argv[2], sys.argv[3], sys.argv[4])
        sys.exit(0)
    sys.exit(run())
