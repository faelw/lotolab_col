#!/usr/bin/env python3
"""Testes do coletor_loterias.py com um site simulado (rodam no workflow, sem internet)."""
import json
import os
import random
import shutil
import sys
import tempfile
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault('QUIET', '1')
import coletor_loterias as C  # noqa: E402
import scraper as S  # noqa: E402

MESES = C.MESES
TODAY = date(2026, 12, 20)
fails = 0


def ok(cond, msg):
    global fails
    print(('OK   ' if cond else 'FALHA') + ' ' + msg)
    fails += 0 if cond else 1


def txt(d):
    return f'{d.day} de {MESES[d.month - 1]} de {d.year}'


class FakeSite:
    """Bogotá (semanal, quinta) e Paisita Noche / Astro Luna (diários)."""

    def __init__(self, seed=1, wrong=None):
        rnd = random.Random(seed)
        self.wrong = wrong or set()
        self.bog = []   # (sorteo, data, numero, serie)
        d, n = date(2014, 1, 2), 2250
        while d <= date(2026, 12, 17):
            self.bog.append((n, d, f'{rnd.randint(0, 9999):04d}', f'{rnd.randint(0, 399):03d}'))
            d += timedelta(days=7)
            n += 1
        self.daily = {}
        for slug in ('paisita-noche', 'astro-luna'):
            rows, d, n = [], date(2024, 6, 1), 5000
            while d <= TODAY - timedelta(days=1):
                sg = C.SIGNOS[rnd.randint(0, 11)] if slug == 'astro-luna' else None
                rows.append((n, d, f'{rnd.randint(0, 9999):04d}', sg, rnd.randint(0, 9)))
                d += timedelta(days=1)
                n += 1
            self.daily[slug] = rows

    def url_bog(self, r):
        return f'{C.SITE}loteria-de-bogota-del-{r[1].day:02d}-de-{MESES[r[1].month - 1]}-de-{r[1].year}-sorteo-{r[0]}'

    def url_day(self, slug, r):
        return f'{C.SITE}{slug}-para-el-{r[1].day}-de-{MESES[r[1].month - 1]}-de-{r[1].year}'

    def page(self, url):
        if url == C.SITE + 'loteria-de-bogota':
            last = self.bog[-1]
            rows = ''.join(f'<tr><td>{r[0]}</td><td><a href="{self.url_bog(r)}">{txt(r[1])}</a></td>'
                           f'<td>{r[2]}</td><td>Serie {r[3]}</td></tr>' for r in reversed(self.bog[-20:-1]))
            return (f'<html><title>Lotería de Bogotá</title><body><h1>Resultado sorteo {last[0]}</h1>'
                    f'<a href="{self.url_bog(last)}">ver</a><div>{last[2]}</div><div>Serie {last[3]}</div>'
                    f'<table>{rows}</table></body></html>')
        for i, r in enumerate(self.bog):
            if url == self.url_bog(r):
                num = '9999' if r[0] in self.wrong else r[2]
                prev = ''.join(f'<li><a href="{self.url_bog(p)}">{txt(p[1])}</a></li>'
                               for p in self.bog[max(0, i - 3):i])
                nxt = f'<a href="{self.url_bog(self.bog[i + 1])}">sig</a>' if i + 1 < len(self.bog) else ''
                return (f'<html><title>Lotería de Bogotá {txt(r[1])} sorteo {r[0]}</title><body>'
                        f'<h1>{num}</h1><p>Serie {r[3]}</p><ul><li>4 cifras {num}</li><li>3 cifras {num[1:]}</li></ul>'
                        f'<h3>Resultados anteriores</h3><ul>{nxt}{prev}</ul>'
                        f'<p>Otros: <a href="/colombia/extra-loteria-de-bogota-del-01-de-enero-de-2026-sorteo-1">x</a></p>'
                        f'</body></html>')
        for slug, rows in self.daily.items():
            if url == C.SITE + slug:
                tbl = ''.join(f'<tr><td>{r[0]}</td><td><a href="{self.url_day(slug, r)}">{txt(r[1])}</a></td>'
                              f'<td>{r[2]}</td>{"<td>" + r[3] + "</td>" if r[3] else ""}</tr>'
                              for r in reversed(rows[-19:]))
                return f'<html><body><table>{tbl}</table></body></html>'
            for i, r in enumerate(rows):
                if url == self.url_day(slug, r):
                    prev = ''.join(f'<a href="{self.url_day(slug, p)}">{txt(p[1])}</a>' for p in rows[max(0, i - 3):i])
                    extra = f'<p>Signo: {r[3]}</p>' if r[3] else f'<p>La 5ta: {r[4]}</p>'
                    return (f'<html><head><meta name="description" content="Resultado del {txt(r[1])}: {r[2]}">'
                            f'</head><body><h1>{r[2]}</h1><ul><li>4 cifras {r[2]}</li></ul>{extra}{prev}</body></html>')
        return None


class FakeFetch:
    def __init__(self, site, budget):
        self.site, self.budget, self.used = site, budget, 0

    def get(self, url):
        if self.used >= self.budget:
            raise S.BudgetExceeded()
        self.used += 1
        return self.site.page(url)


def with_tmp(fn):
    tmp = tempfile.mkdtemp()
    saved = (C.DATA, C.ESTADO, C.INDICE, C.RECENTES, S.DEBUG)
    C.DATA = os.path.join(tmp, 'data')
    C.ESTADO, C.INDICE, C.RECENTES = (os.path.join(C.DATA, f) for f in
                                      ('estado_loterias.json', 'indice.json', 'recentes.json'))
    S.DEBUG = os.path.join(tmp, 'debug')
    try:
        fn(tmp)
    finally:
        C.DATA, C.ESTADO, C.INDICE, C.RECENTES, S.DEBUG = saved
        shutil.rmtree(tmp)


def load(rel):
    return json.load(open(os.path.join(C.DATA, rel)))


C.HIST_DESDE = {'loteria': date(2015, 1, 1), 'chance': date(2025, 1, 1)}
ONLY = {'BOGOTA', 'PAISITA_NOCHE', 'ASTRO_LUNA'}
site = FakeSite()

# 1) Primeira execução com pouco orçamento, depois completa em outras
def t1(tmp):
    code = C.run(ONLY, FakeFetch(site, 150), TODAY)
    b = load('loterias/BOGOTA.json')['BOGOTA']
    ok(code == 0, 'primeira execução sem erro')
    ok(b[-1]['drawNumber'] == site.bog[-1][0] and b[-1]['number'] == site.bog[-1][2],
       'último sorteo (destaque fora da tabela) entra')
    first_total = len(b)
    for _ in range(40):
        C.run(ONLY, FakeFetch(site, 150), TODAY)
    b = load('loterias/BOGOTA.json')['BOGOTA']
    exp = [r for r in site.bog if r[1] >= date(2015, 1, 1)]
    ok(first_total < len(b), f'histórico continua entre execuções ({first_total} → {len(b)})')
    ok(len(b) == len(exp) and all(x['number'] == r[2] and x['series'] == r[3] and x['drawNumber'] == r[0]
                                  for x, r in zip(b, exp)), f'Bogotá completa desde 2015 e igual ao site ({len(b)})')
    p = load('chances/PAISITA_NOCHE.json')['PAISITA_NOCHE']
    expp = [r for r in site.daily['paisita-noche'] if r[1] >= date(2025, 1, 1)]
    ok(len(p) == len(expp) and all(x['number'] == r[2] and x.get('quinta') == str(r[4]) for x, r in zip(p, expp)),
       f'Paisita Noche completa com quinta ({len(p)})')
    a = load('chances/ASTRO_LUNA.json')['ASTRO_LUNA']
    ok(all(x.get('signo') for x in a) and a[-1]['signo'] == site.daily['astro-luna'][-1][3], 'Astro Luna com signo')
    ok(a[-1].get('drawNumber') == site.daily['astro-luna'][-1][0], 'número do sorteo do chance vem da lista')
    idx = load('indice.json')
    ok(idx['loterias']['BOGOTA']['arquivo'] == 'loterias/BOGOTA.json' and idx['loterias']['BOGOTA']['completo'],
       'índice aponta o arquivo e marca completo')
    rec = load('recentes.json')
    ok(rec['desde'] == (TODAY - timedelta(days=45)).isoformat() and 5 <= len(rec['loterias']['BOGOTA']) <= 7
       and len(rec['chances']['PAISITA_NOCHE']) == 45, 'recentes com os últimos 45 dias')
    before = os.path.getmtime(os.path.join(C.DATA, 'loterias', 'BOGOTA.json'))
    f = FakeFetch(site, 1000)
    C.run(ONLY, f, TODAY)
    ok(f.used == 3, f'execução sem novidade só lê as 3 listas ({f.used} páginas)')
    ok(os.path.getmtime(os.path.join(C.DATA, 'loterias', 'BOGOTA.json')) == before, 'arquivo não regravado sem mudança')

with_tmp(t1)

# 1b) Depois de completo até 2015, pedir até 2014 reabre e desce o resto
def t1b(tmp):
    for _ in range(12):
        C.run({'BOGOTA'}, FakeFetch(site, 200), TODAY)
    C.HIST_DESDE['loteria'] = date(2014, 1, 1)
    try:
        for _ in range(3):
            C.run({'BOGOTA'}, FakeFetch(site, 200), TODAY)
        b = load('loterias/BOGOTA.json')['BOGOTA']
        ok(b[0]['drawDate'] == '2014-01-02' and len(b) == len(site.bog), f'reabre ao pedir período maior ({len(b)})')
    finally:
        C.HIST_DESDE['loteria'] = date(2015, 1, 1)

with_tmp(t1b)

# 2) Página de sorteo diferente da lista → jogo não gravado, job falha
def t2(tmp):
    bad = FakeSite(wrong={site.bog[-2][0]})
    code = C.run({'BOGOTA'}, FakeFetch(bad, 100), TODAY)
    ok(code == 1, 'divergência faz o job falhar')
    ok(not os.path.exists(os.path.join(C.DATA, 'loterias', 'BOGOTA.json')), 'nada gravado do jogo suspeito')
    ok(any(f.startswith('bogota_') for f in os.listdir(S.DEBUG)), 'página vai para debug/')

with_tmp(t2)

# 2b) Semanas sem rodar: o buraco do meio é preenchido
def t2b(tmp):
    old = FakeSite()
    old.daily['paisita-noche'] = old.daily['paisita-noche'][:-40]   # site "parado" há 40 dias
    for _ in range(12):
        C.run({'PAISITA_NOCHE'}, FakeFetch(old, 200), TODAY - timedelta(days=40))
    C.run({'PAISITA_NOCHE'}, FakeFetch(site, 200), TODAY)
    p = load('chances/PAISITA_NOCHE.json')['PAISITA_NOCHE']
    expp = [r for r in site.daily['paisita-noche'] if r[1] >= date(2025, 1, 1)]
    ok([x['drawDate'] for x in p] == [r[1].isoformat() for r in expp], f'buraco de 40 dias preenchido ({len(p)}/{len(expp)})')

with_tmp(t2b)

# 3) Parsers isolados
h = S.extract('<table><tr><td>2876</td><td>10 de diciembre de 2026</td><td>1449</td><td>Serie 084</td></tr></table>')[0]
ok(C.parse_hub(h, 'loteria') == {date(2026, 12, 10): {'drawNumber': 2876, 'number': '1449', 'series': '084'}},
   'lista de lotería')
h = S.extract('<tr><td>8338</td><td>18 de diciembre de 2026</td><td>5387</td><td>Acuario</td></tr>'
              '<tr><td>17 de diciembre de 2026</td><td>0402</td></tr>')[0]
r = C.parse_hub(h, 'chance')
ok(r[date(2026, 12, 18)] == {'number': '5387', 'drawNumber': 8338, 'signo': 'Acuario'}
   and r[date(2026, 12, 17)] == {'number': '0402'}, 'lista de chance com e sem sorteo/signo')
ok(C.parse_draw('<p>Número ganador 0018 - Serie 001</p>', 'loteria')[0] == {'number': '0018', 'series': '001'},
   'zeros à esquerda preservados')
ok(C.parse_draw('<p>4 cifras 1449</p><p>1500 Serie 084</p>', 'loteria')[0] is None, 'leituras conflitantes → recusa')
ok(C.draw_urls('BOGOTA', date(2026, 12, 3), 2875)[0].endswith('loteria-de-bogota-del-03-de-diciembre-de-2026-sorteo-2875'),
   'URL reconstruída do sorteo')
ok(len(C.draw_links(['/colombia/chontico-noche-jueves-para-el-17-de-diciembre-de-2026'], 'chontico-noche')) == 0,
   'não confunde Chontico Noche com Chontico Noche Jueves')

ok(C.parse_draw('<div>4 cifras</div><div>5 1 1 5</div>', 'chance')[0] == {'number': '5115'}, 'cifras separadas por espaço')
ok(C.parse_draw('<p>El resultado de Paisita Noche del 18 de diciembre de 2026 fue el <b>2687</b>.</p>', 'chance')[0]
   == {'number': '2687'}, 'frase "fue el NNNN"')
ok(C.canonical('<link rel="canonical" href="https://resultadodelaloteria.com/colombia/loteria-de-bogota">')
   == C.SITE + 'loteria-de-bogota', 'lê o canonical (detecta página de reserva)')

h = S.extract('<p>2 6 8 7</p><p>Último resultado 19 de diciembre de 2026 Sorteo 6522</p>')[0]
ok(C.parse_headline(h) == (date(2026, 12, 19), 6522), 'destaque do chance (data + sorteo)')
h = S.extract('<p>El sorteo más reciente es el 4834, del lunes 21 de diciembre de 2026</p>')[0]
ok(C.parse_headline(h) == (date(2026, 12, 21), 4834), 'destaque da lotería (sorteo antes da data)')
rows = [
    {'drawNumber': 4177, 'drawDate': '2026-07-06', 'number': '2318', 'series': '031'},
    {'drawNumber': 4178, 'drawDate': '2026-07-13', 'number': '9575', 'series': '273'},
    {'drawNumber': 4178, 'drawDate': '2026-07-14', 'number': '9575', 'series': '273'},
    {'drawNumber': 10, 'drawDate': '2026-07-18', 'number': '1446', 'series': '135'},
    {'drawNumber': 4179, 'drawDate': '2026-07-21', 'number': '3805', 'series': '025'},
]
clean, notes = C.clean_rows('TOLIMA', rows)
ok([r['drawDate'] for r in clean] == ['2026-07-06', '2026-07-13', '2026-07-18', '2026-07-21'], 'duplicado sai (fica a segunda-feira)')
ok('drawNumber' not in clean[2] and clean[2]['number'] == '1446', 'sorteo fora de sequência fica sem o número')
ok(C.check_order('TOLIMA', clean, []), 'depois de limpar, ordem ok')

# destaque sem link na tabela: o coletor monta o endereço e lê
class HeadlineSite(FakeSite):
    def page(self, url):
        p = super().page(url)
        if url == C.SITE + 'loteria-de-bogota' and p:
            last = self.bog[-1]
            p = p.replace(f'<a href="{self.url_bog(last)}">ver</a>', '')
            p = p.replace('<h1>Resultado sorteo', f'<p>El sorteo más reciente es el {last[0]}, del jueves {txt(last[1])}</p><h1>x')
        return p

def t_head(tmp):
    hs = HeadlineSite()
    C.run({'BOGOTA'}, FakeFetch(hs, 40), TODAY)          # 1ª vez: só a tabela
    hs.bog.append((hs.bog[-1][0] + 1, hs.bog[-1][1] + timedelta(days=7), '4321', '123'))
    C.run({'BOGOTA'}, FakeFetch(hs, 40), TODAY + timedelta(days=7))
    b = load('loterias/BOGOTA.json')['BOGOTA']
    ok(b[-1]['number'] == '4321' and b[-1]['drawNumber'] == hs.bog[-1][0], 'sorteo novo só no destaque entra')

with_tmp(t_head)

print('\nTudo certo.' if not fails else f'\n{fails} falha(s).')
sys.exit(1 if fails else 0)
