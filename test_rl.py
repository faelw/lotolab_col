#!/usr/bin/env python3
"""Testes offline do coletor_rl.py (resultadosloterias.com.co) com site falso."""
import json
import os
import random
import shutil
import sys
import tempfile
from datetime import date, timedelta

os.environ['QUIET'] = '1'
os.environ['REQUEST_DELAY'] = '0'
import scraper as S  # noqa: E402
import coletor_loterias as C  # noqa: E402
import coletor_rl as R  # noqa: E402

FAIL = []
TODAY = date(2026, 12, 25)
MESES = ['', 'enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto',
         'septiembre', 'octubre', 'noviembre', 'diciembre']


def ok(cond, msg):
    print(('OK    ' if cond else 'FALHA ') + msg)
    if not cond:
        FAIL.append(msg)


class FakeRL:
    """Bogotá (quintas), Dorado Noche (5 cifras), Astro Luna (signo), Paisita Noche (animal), desde 2018."""

    def __init__(self, seed=2):
        rnd = random.Random(seed)
        self.rows = {}
        for gid in ('BOGOTA', 'DORADO_NOCHE', 'ASTRO_LUNA', 'PAISITA_NOCHE'):
            lst, d, n = [], date(2018, 1, 1), 1000
            while d <= TODAY:
                if gid != 'BOGOTA' or d.weekday() == 3:
                    n += 1
                    r = {'date': d, 'drawNumber': n, 'number': f'{rnd.randint(0, 9999):04d}'}
                    if gid == 'BOGOTA':
                        r['extra'] = f'{rnd.randint(0, 450):03d}'
                    elif gid == 'DORADO_NOCHE':
                        r['quinta'] = str(rnd.randint(0, 9))
                    elif gid == 'ASTRO_LUNA':
                        r['extra'] = rnd.choice(['Aries', 'Escorpion', 'Geminis'])
                    else:
                        r['extra'] = rnd.choice(['Cabra', 'Perro', 'Toro'])
                    lst.append(r)
                d += timedelta(days=1)
            self.rows[C.GAMES[gid][1]] = lst[::-1]

    def page(self, url):
        p = url.replace(R.SITE + 'historico/', '').split('/')
        slug = p[0]
        ano = int(p[1]) if len(p) > 1 else TODAY.year
        pag = int(p[2]) if len(p) > 2 else 1
        rows = [r for r in self.rows.get(slug, []) if r['date'].year == ano]
        if not rows:
            return None
        last = (len(rows) + 49) // 50
        part = rows[(pag - 1) * 50: pag * 50]
        if not part:
            return None
        h = '<table><tbody>'
        for r in part:
            d = r['date']
            q = f'<span style="color: var(--color-quinta)">-{r["quinta"]}</span>' if r.get('quinta') else ''
            ex = f'<td class="py-2.5 pr-3 text-ink-400">{r["extra"]}</td>' if r.get('extra') else ''
            h += (f'<tr class="border-b"> <td class="x"> <a href="/{slug}-{d.day}-de-{MESES[d.month]}-{d.year}" class="a"> '
                  f'{d.day} {MESES[d.month].capitalize()} {d.year} </a> </td> <td class="y"> #{r["drawNumber"]} </td> '
                  f'<td class="z"> {r["number"]}{q} </td> {ex} </tr>')
        h += '</tbody></table>'
        h += ''.join(f'<a href="/historico/{slug}/{ano}/{i}">{i}</a>' for i in range(2, last + 1))
        return h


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
        fn()
    finally:
        C.DATA, C.ESTADO, C.INDICE, C.RECENTES, S.DEBUG = saved
        shutil.rmtree(tmp)


def jogo(gid):
    path, _ = C.game_path(gid)
    return json.load(open(path))[gid] if os.path.exists(path) else []


ONLY = {'BOGOTA', 'DORADO_NOCHE', 'ASTRO_LUNA', 'PAISITA_NOCHE'}
site = FakeRL()


def t_tudo():
    R.run(ONLY, FakeFetch(site, 30), TODAY)
    ok(0 < len(jogo('DORADO_NOCHE')) < len(site.rows['dorado-noche']), 'execução curta grava parte do histórico')
    for _ in range(15):
        R.run(ONLY, FakeFetch(site, 80), TODAY)
    for gid in ONLY:
        ok(len(jogo(gid)) == len(site.rows[C.GAMES[gid][1]]), f'{gid} completo desde 2018 ({len(jogo(gid))})')
    b = jogo('BOGOTA')[-1]
    ok(list(b) == ['drawNumber', 'drawDate', 'number', 'series'], 'lotería no formato de sempre')
    d = jogo('DORADO_NOCHE')[-1]
    ok(len(d['number']) == 4 and 'quinta' in d, 'chance com quinta separada')
    ok(jogo('ASTRO_LUNA')[-1].get('signo') in ('Aries', 'Escorpio', 'Géminis'), 'signo normalizado')
    ok('animal' in jogo('PAISITA_NOCHE')[-1], 'Paisita Noche com animal')
    est = json.load(open(C.ESTADO))
    ok(all(est['rl'][g] == 'fim' for g in ONLY), 'histórico marcado como completo')
    f = FakeFetch(site, 100)
    R.run(ONLY, f, TODAY)
    ok(f.used == len(ONLY), f'execução diária: uma página por jogo ({f.used})')
    ind = json.load(open(C.INDICE))
    ok(ind['fontes'][0] == R.FONTE, 'índice cita a fonte nova')


def t_mescla():
    # já existe Bogotá com número diferente e sem número do sorteo
    path, _ = C.game_path('BOGOTA')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    r0 = site.rows['loteria-de-bogota'][0]
    r1 = site.rows['loteria-de-bogota'][1]
    S.write_if_changed(path, {'BOGOTA': [
        {'drawDate': r1['date'].isoformat(), 'number': r1['number'], 'series': r1['extra']},
        {'drawDate': r0['date'].isoformat(), 'number': '0000', 'series': '999'},
    ]})
    R.run({'BOGOTA'}, FakeFetch(site, 1), TODAY)
    m = {x['drawDate']: x for x in jogo('BOGOTA')}
    ok(m[r1['date'].isoformat()].get('drawNumber') == r1['drawNumber'], 'completa o número do sorteo que faltava')
    ok(m[r0['date'].isoformat()]['number'] == '0000', 'divergência: mantém o gravado')


def t_buraco():
    # coletado até 120 dias atrás e histórico já completo: o passo 2 desce só até encostar
    path, _ = C.game_path('DORADO_NOCHE')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    velhos = [r for r in site.rows['dorado-noche'] if r['date'] <= TODAY - timedelta(days=120)][::-1]
    S.write_if_changed(path, {'DORADO_NOCHE': [R.registro('DORADO_NOCHE', r) for r in velhos]})
    S.write_if_changed(C.ESTADO, {'rl': {'DORADO_NOCHE': 'fim'}})
    f = FakeFetch(site, 50)
    R.run({'DORADO_NOCHE'}, f, TODAY)
    ok(len(jogo('DORADO_NOCHE')) == len(site.rows['dorado-noche']), f'buraco de 120 dias preenchido ({f.used} páginas)')
    ok(f.used <= 5, 'sem descer o histórico inteiro de novo')


with_tmp(t_tudo)
with_tmp(t_mescla)
with_tmp(t_buraco)
if FAIL:
    sys.exit(f'\n{len(FAIL)} falha(s).')
print('\nTudo certo.')
