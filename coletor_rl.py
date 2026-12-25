#!/usr/bin/env python3
"""Coletor das loterías e chances da Colômbia — fonte resultadosloterias.com.co.

Substitui o resultadodelaloteria.com, que passou a recusar coletores (403) em
dez/2026. O site novo tem, para cada jogo, um histórico por ano
(/historico/<jogo>/<ano>[/<página>], 50 sorteos por página, desde 2018) com
data, número do sorteo, número, serie (loterías), quinta cifra e signo.

1) Sorteos novos: a primeira página do histórico de cada jogo (os 50 últimos);
   se faltar mais que isso, continua pelas páginas seguintes.
2) Histórico: desce ano a ano até 2018, revezando entre os jogos e
   continuando de onde parou na execução seguinte.

O que já existe nos arquivos é mantido; deste site vêm os sorteos que faltam e
os campos que faltavam (número do sorteo, quinta, signo). Se o número de um
sorteo já gravado for diferente, o gravado fica e sai um aviso.

Uso:
  python3 coletor_rl.py
  python3 coletor_rl.py --so BOGOTA,DORADO_NOCHE
  MAX_REQUESTS=300 python3 coletor_rl.py
"""
import os
import re
import sys
import time
from datetime import date

import scraper as S
import coletor_loterias as C
from coletor_loterias import log

SITE = 'https://www.resultadosloterias.com.co/'
USER_AGENT = 'LotoLabColombiaBot/1.0 (+https://github.com/faelw/lotolab_col; resultados publicos)'
MAX_REQUESTS = int(os.environ.get('MAX_REQUESTS', '1500'))
DESDE = int(os.environ.get('RL_DESDE', '2018'))   # o site começa em 2018
SAVE_EVERY = 60
FONTE = 'resultadosloterias.com.co'

MESES = {m: i + 1 for i, m in enumerate(
    ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto',
     'septiembre', 'octubre', 'noviembre', 'diciembre'])}
MESES['setiembre'] = 9

ROW_RE = re.compile(
    r'<tr[^>]*>\s*<td[^>]*>\s*<a href="/([a-z0-9-]+?)-(\d{1,2})-de-([a-z]+)-(\d{4})"[^>]*>.*?</a>\s*</td>'
    r'\s*<td[^>]*>\s*#?\s*(\d*)\s*</td>'
    r'\s*<td[^>]*>\s*(\d{3,5})\s*(?:<span[^>]*>\s*-\s*(\d)\s*</span>)?\s*</td>'
    r'(?:\s*<td[^>]*>\s*([^<]*?)\s*</td>)?'
    r'\s*</tr>', re.S | re.I)
PAG_RE = re.compile(r'href="/historico/([a-z0-9-]+)/(\d{4})/(\d+)"')


def hist_url(slug, ano=None, pag=1):
    u = f'{SITE}historico/{slug}'
    if ano:
        u += f'/{ano}'
        if pag > 1:
            u += f'/{pag}'
    return u


def parse_hist(page, slug):
    """([linhas], última página do ano). Linha: {date, drawNumber?, number, quinta?, extra?}."""
    rows = []
    for m in ROW_RE.finditer(page or ''):
        if m.group(1) != slug:
            continue
        mes = MESES.get(m.group(3).lower())
        if not mes:
            continue
        try:
            d = date(int(m.group(4)), mes, int(m.group(2)))
        except ValueError:
            continue
        r = {'date': d, 'number': m.group(6)}
        if m.group(5):
            r['drawNumber'] = int(m.group(5))
        if m.group(7):
            r['quinta'] = m.group(7)
        extra = S.html.unescape(m.group(8) or '').strip() if m.group(8) is not None else ''
        if extra:
            r['extra'] = extra
        rows.append(r)
    pags = [int(p) for s, _, p in PAG_RE.findall(page or '') if s == slug]
    return rows, max(pags + [1])


def registro(gid, r):
    """Linha do site → registro no formato dos arquivos (None se não bater com o formato)."""
    kind = C.GAMES[gid][0]
    num = r['number']
    out = {'number': num}
    if kind == 'loteria':
        if not re.fullmatch(r'\d{4}', num) or not re.fullmatch(r'\d{3}', r.get('extra', '')):
            return None
        out['series'] = r['extra']
    else:
        if len(num) == 5:            # Dorado etc.: 5 cifras = 4 + quinta
            num, out['quinta'] = num[:4], num[4]
            out['number'] = num
        if not re.fullmatch(r'\d{4}', num):
            return None
        if r.get('quinta'):
            out['quinta'] = r['quinta']
        ex = r.get('extra')
        if ex:
            sg = C._signo(ex)
            if sg:
                out['signo'] = sg
            else:
                out['animal'] = ex.capitalize()   # Paisita Noche: signo do horóscopo chinês
    if r.get('drawNumber'):
        out['drawNumber'] = r['drawNumber']
    rec = C.record(kind, r['date'], out, out.get('drawNumber'))
    if kind == 'chance' and out.get('animal'):
        rec['animal'] = out['animal']
    return rec


def same_number(a, b, kind):
    return a.get('number') == b.get('number') and (kind != 'loteria' or a.get('series') == b.get('series'))


def run(only=None, fetch=None, today=None):
    today = today or S.today_co()
    games = {g: C.GAMES[g] for g in C.GAMES if not only or g in only}
    fetch = fetch or S.Fetcher(MAX_REQUESTS)
    estado = S.load_json(C.ESTADO, {})
    rl = estado.setdefault('rl', {})
    have = {g: C.load_game(g) for g in C.GAMES}
    added = {g: 0 for g in C.GAMES}
    filled = {g: 0 for g in C.GAMES}
    conflitos = {g: 0 for g in C.GAMES}
    problems = []
    lidas = [0]

    def warn(msg):
        problems.append(msg)
        log(f'  [aviso] {msg}')

    def save():
        for gid in C.GAMES:
            m = have[gid]
            rows = [m[k] for k in sorted(m)]
            if not rows:
                continue
            rows, notes = C.clean_rows(gid, rows)
            for n in notes[:3]:
                warn(n)
            have[gid] = {date.fromisoformat(r['drawDate']): r for r in rows}
            path, _ = C.game_path(gid)
            S.write_if_changed(path, {gid: rows})
        S.write_if_changed(C.ESTADO, estado)
        C.write_index(estado, today)
        indice = S.load_json(C.INDICE, {})
        if indice.get('fontes') != [FONTE, 'nacionalloteria.com', 'resultadodelaloteria.com']:
            indice['fontes'] = [FONTE, 'nacionalloteria.com', 'resultadodelaloteria.com']
            S.write_if_changed(C.INDICE, indice)

    def merge(gid, linhas):
        """Mescla linhas do site; devolve quantas eram novas."""
        kind = C.GAMES[gid][0]
        novas = 0
        for r in linhas:
            if r['date'] > today:
                continue
            rec = registro(gid, r)
            if rec is None:
                warn(f'{gid} {r["date"]}: {r["number"]} {r.get("extra", "")} fora do formato — ignorado')
                continue
            old = have[gid].get(r['date'])
            if old is None:
                have[gid][r['date']] = rec
                added[gid] += 1
                novas += 1
            elif same_number(old, rec, kind):
                faltava = {k: v for k, v in rec.items() if k not in old}
                if faltava:
                    merged = dict(old)
                    merged.update(faltava)
                    have[gid][r['date']] = C.record(kind, r['date'], merged, merged.get('drawNumber')) \
                        if kind == 'loteria' else merged
                    filled[gid] += 1
            else:
                conflitos[gid] += 1
                if conflitos[gid] <= 3:
                    warn(f'{gid} {r["date"]}: gravado {old["number"]}{"-" + old["series"] if old.get("series") else ""}'
                         f', o site diz {rec["number"]}{"-" + rec["series"] if rec.get("series") else ""} — mantido o gravado')
        return novas

    def ler(gid, ano=None, pag=1):
        page = fetch.get(hist_url(C.GAMES[gid][1], ano, pag))
        lidas[0] += 1
        if lidas[0] % SAVE_EVERY == 0:
            save()
            log(f'--- {fetch.used} páginas — salvo em data/ ---')
        if page is None:
            return None, 0, 1
        linhas, ult = parse_hist(page, C.GAMES[gid][1])
        return linhas, merge(gid, linhas), ult

    t0 = time.time()
    try:
        log(f'Colômbia ({FONTE}): {len(games)} jogos, até {fetch.budget} páginas, pausa de {S.DELAY:g} s.')
        log('1/2 Sorteos novos')
        for gid in games:
            ultimo = max(have[gid]) if have[gid] else None
            linhas, novas, _ = ler(gid)
            if not linhas:
                warn(f'{gid}: não li nenhum sorteo na página do histórico (o site mudou?)')
                continue
            if ultimo and min(x['date'] for x in linhas) > ultimo:
                # ficou mais de uma página sem coletar: o passo 2 desce até encostar no que já existe
                st = rl.get(gid)
                if st == 'fim' or not st:
                    rl[gid] = {'ano': today.year, 'pag': 2, 'ate': ultimo.isoformat()}
            if added[gid]:
                log(f'  {gid}: +{added[gid]}')

        log(f'2/2 Histórico até {DESDE} (continua de onde parou)')
        pend = {}
        for gid in games:
            st = rl.get(gid)
            if st == 'fim':
                continue
            pend[gid] = st if isinstance(st, dict) else {'ano': today.year, 'pag': 2, 'ate': None}
        while pend:
            for gid in list(pend):
                st = pend[gid]
                if st['ano'] < DESDE:
                    rl[gid] = 'fim'
                    del pend[gid]
                    continue
                linhas, novas, ult = ler(gid, st['ano'], st['pag'])
                log(f'  {gid} {st["ano"]} p{st["pag"]}: {len(linhas or [])} sorteo(s), {novas} novo(s)')
                if not linhas or st['pag'] >= ult:
                    st = {'ano': st['ano'] - 1, 'pag': 1, 'ate': st['ate']}
                else:
                    st = {'ano': st['ano'], 'pag': st['pag'] + 1, 'ate': st['ate']}
                encostou = st['ate'] and linhas and min(x['date'] for x in linhas).isoformat() <= st['ate']
                if st['ano'] < DESDE or encostou:
                    rl[gid] = 'fim'
                    del pend[gid]
                else:
                    rl[gid] = pend[gid] = st
    except S.BudgetExceeded:
        log(f'Limite de {fetch.budget} páginas; o histórico continua na próxima execução.')
    except KeyboardInterrupt:
        log('\nInterrompido — salvando o que já foi lido.')
    except Exception as e:   # bloqueio (403/429) ou rede: salva o que já foi lido
        if '403' in str(e) or '429' in str(e):
            save()
            log(f'\n{FONTE} recusou o acesso ({e}).')
            return C.BLOQUEADO
        save()
        raise
    save()
    log(f'\nResumo — páginas: {fetch.used}, tempo: {(time.time() - t0) / 60:.0f} min.')
    for gid in games:
        m = have[gid]
        if added[gid] or filled[gid] or conflitos[gid]:
            log(f'{gid}: +{added[gid]} novos, {filled[gid]} completados, {conflitos[gid]} divergentes '
                f'(total {len(m)}, {min(m)} a {max(m)})')
    for p in problems[:40]:
        log(f'[aviso] {p}')
    return 1 if any(not have[g] for g in games) else 0


if __name__ == '__main__':
    args = sys.argv[1:]
    only = None
    if '--so' in args:
        only = {x.strip().upper() for x in args[args.index('--so') + 1].split(',')}
        bad = only - set(C.GAMES)
        if bad:
            sys.exit(f'Jogos desconhecidos: {", ".join(sorted(bad))}. Disponíveis: {", ".join(C.GAMES)}')
    sys.exit(run(only))
