#!/usr/bin/env python3
"""Testes do historico_loterias.py com um nacionalloteria.com simulado."""
import os
import random
import shutil
import sys
import tempfile
from datetime import date, timedelta

os.environ.setdefault('QUIET', '1')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import coletor_loterias as C  # noqa: E402
import historico_loterias as H  # noqa: E402
import scraper as S  # noqa: E402

TODAY = date(2026, 12, 20)
DIAS = ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo']
fails = 0


def ok(cond, msg):
    global fails
    print(('OK   ' if cond else 'FALHA') + ' ' + msg)
    fails += 0 if cond else 1


def txt(d, cap=False):
    m = C.MESES[d.month - 1]
    return f'{DIAS[d.weekday()]} {d.day} de {m.capitalize() if cap else m} de {d.year}'


class Nacional:
    """Bogotá semanal desde 2016, com um feriado que muda o dia e páginas antigas sem nº de sorteo."""

    def __init__(self, seed=3, wrong=None, no_prev=()):
        rnd = random.Random(seed)
        self.rows = []
        d, n = date(2016, 1, 7), 2250
        while d <= date(2026, 12, 17):
            dd = d + timedelta(days=1) if d == date(2019, 3, 21) else d   # feriado: sexta
            self.rows.append((n, dd, f'{rnd.randint(0, 9999):04d}', f'{rnd.randint(0, 399):03d}'))
            d += timedelta(days=7)
            n += 1
        self.wrong, self.no_prev = wrong or {}, set(no_prev)
        self.by_date = {r[1]: i for i, r in enumerate(self.rows)}

    def page(self, url):
        assert url.startswith(H.BASE + 'loteria-de-bogota.php?del-dia='), url
        d = date.fromisoformat(url.split('=')[1])
        i = self.by_date.get(d, len(self.rows) - 1)           # data sem sorteo → mostra o último
        n, dd, num, ser = self.rows[i]
        num = self.wrong.get(dd, num)
        nro = str(n) if dd.year >= 2022 else ''
        prev = ''
        if i > 0 and dd not in self.no_prev:
            p = self.rows[i - 1]
            prev = f'<p>El sorteo anterior de la Lotería de Bogotá se celebró el {txt(p[1])} resultando ganador el Nº {p[2]}, serie {p[3]}.</p>'
        return (f'<html><head><meta name="description" content="Resultados de Lotería de Bogotá del {txt(dd, True)}.">'
                f'<title>Lotería de Bogotá</title></head><body><p>Desde esta página podrás revisar si has sido alguno de '
                f'los ganadores del sorteo Nº {nro} de la Lotería de Bogotá</p><h2>Resultado de Lotería de Bogotá</h2>'
                f'<div>Número:{num} Serie:{ser}</div>{prev}<p>Sorteos anteriores: {txt(date(2026, 12, 10))}</p></body></html>')


class Fetch:
    def __init__(self, site, budget=10 ** 6):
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
    C.ESTADO, C.INDICE, C.RECENTES = (os.path.join(C.DATA, f) for f in ('estado_loterias.json', 'indice.json', 'recentes.json'))
    S.DEBUG = os.path.join(tmp, 'debug')
    try:
        fn(tmp)
    finally:
        C.DATA, C.ESTADO, C.INDICE, C.RECENTES, S.DEBUG = saved
        shutil.rmtree(tmp)


def seed_recent(site, k=20):
    rows = [{'drawNumber': n, 'drawDate': d.isoformat(), 'number': num, 'series': ser} for n, d, num, ser in site.rows[-k:]]
    path, _ = C.game_path('BOGOTA')
    S.write_if_changed(path, {'BOGOTA': rows})


C.HIST_DESDE = {'loteria': date(2017, 1, 1), 'chance': date(2025, 1, 1)}
site = Nacional(no_prev={date(2020, 6, 4)})


def t1(tmp):
    seed_recent(site)
    code = H.run({'BOGOTA'}, fetch=Fetch(site), today=TODAY)
    b = C.load_game('BOGOTA')
    exp = [r for r in site.rows if r[1] >= date(2017, 1, 1)]
    ok(code == 0, 'roda sem avisos')
    ok(sorted(b) == [r[1] for r in exp], f'todas as datas desde 2017, com o feriado ({len(b)}/{len(exp)})')
    ok(all(b[r[1]]['number'] == r[2] and b[r[1]]['series'] == r[3] for r in exp), 'números e séries iguais ao site')
    ok(b[date(2023, 1, 5)].get('drawNumber') and 'drawNumber' not in b[date(2018, 1, 4)],
       'nº do sorteo quando o site informa; sem ele nas páginas antigas')
    idx = S.load_json(C.INDICE, {})
    ok(idx['loterias']['BOGOTA']['primeiraData'] == exp[0][1].isoformat(), 'índice atualizado')
    f = Fetch(site)
    H.run({'BOGOTA'}, fetch=f, today=TODAY)
    ok(f.used == 0, f'segunda vez não baixa nada ({f.used})')


with_tmp(t1)


def t2(tmp):
    seed_recent(site)
    f = Fetch(site, budget=150)
    H.run({'BOGOTA'}, fetch=f, today=TODAY)
    first = len(C.load_game('BOGOTA'))
    for _ in range(10):
        H.run({'BOGOTA'}, fetch=Fetch(site, budget=150), today=TODAY)
    b = C.load_game('BOGOTA')
    ok(first < len(b) and min(b) == date(2017, 1, 5), f'continua entre execuções ({first} → {len(b)})')


with_tmp(t2)


def t3(tmp):
    bad = Nacional(no_prev={date(2020, 6, 4)}, wrong={site.rows[-20][1]: '9999'})
    seed_recent(site)
    code = H.run({'BOGOTA'}, fetch=Fetch(bad), today=TODAY)
    ok(code == 1 and len(C.load_game('BOGOTA')) == 20, 'site diverge no ponto de partida → não grava nada')


with_tmp(t3)


def t4(tmp):
    code = H.run({'BOGOTA'}, fetch=Fetch(site), today=TODAY)
    ok(code == 1, 'sem dados do coletor → avisa para rodar o coletor antes')


with_tmp(t4)

def t5(tmp):
    seed_recent(site)
    # o mais antigo do coletor caiu num feriado que este site mostra em outra data
    path, _ = C.game_path('BOGOTA')
    rows = S.load_json(path, {})['BOGOTA']
    rows[0]['drawDate'] = (date.fromisoformat(rows[0]['drawDate']) + timedelta(days=2)).isoformat()
    S.write_if_changed(path, {'BOGOTA': rows})
    code = H.run({'BOGOTA'}, fetch=Fetch(site), today=TODAY)
    ok(min(C.load_game('BOGOTA')) == date(2017, 1, 5), 'parte do 2º mais antigo quando o 1º não confere')


with_tmp(t5)

print('\nTudo certo.' if not fails else f'\n{fails} falha(s).')
sys.exit(1 if fails else 0)
