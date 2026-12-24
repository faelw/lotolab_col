#!/usr/bin/env python3
"""Histórico antigo das loterías e chances — fonte: nacionalloteria.com (páginas por data).

O resultadodelaloteria.com (usado pelo coletor diário) só guarda os ~20 últimos sorteos de
cada jogo. Este script completa o passado a partir de outro site, que tem uma página por
data (…/loteria-de-bogota.php?del-dia=2018-01-04) e diz em cada página quando foi o sorteo
anterior. O robots.txt do site libera tudo.

Como garante que os dados estão certos:
  * Começa pelo sorteo mais antigo que já temos (do coletor) e CONFERE: se este site
    disser outro número para a mesma data, o jogo para e nada é gravado.
  * Só aceita uma página se a data dela for a pedida (o site às vezes mostra outro dia).
  * Todo sorteo que já existe nos arquivos é conferido de novo ao passar por ele.

Uso (rode antes o coletor_loterias.py, para existir o ponto de partida):
  python3 historico_loterias.py                       # todas as loterías
  python3 historico_loterias.py --chances             # também os chances
  python3 historico_loterias.py --so BOGOTA,MEDELLIN  # só alguns
  HIST_DESDE_LOTERIAS=2010-01-01 python3 historico_loterias.py
Pode parar com Ctrl+C: salva e continua de onde parou na próxima vez.
"""
import os
import re
import sys
import time
import urllib.error
from datetime import date, timedelta

import coletor_loterias as C
import scraper as S
from coletor_loterias import log

BASE = 'https://www.nacionalloteria.com/colombia/'
MAX_REQUESTS = int(os.environ.get('MAX_REQUESTS', '100000'))
MAX_GAP_DAYS = {'loteria': 70, 'chance': 20}   # maior intervalo aceitável entre dois sorteos

SLUGS = {
    'CUNDINAMARCA': 'loteria-de-cundinamarca', 'TOLIMA': 'loteria-del-tolima',
    'CRUZROJA': 'loteria-de-cruz-roja', 'HUILA': 'loteria-del-huila',
    'MANIZALES': 'loteria-de-manizales', 'META': 'loteria-del-meta', 'VALLE': 'loteria-del-valle',
    'BOGOTA': 'loteria-de-bogota', 'QUINDIO': 'loteria-del-quindio', 'MEDELLIN': 'loteria-de-medellin',
    'RISARALDA': 'loteria-de-risaralda', 'SANTANDER': 'loteria-de-santander',
    'BOYACA': 'loteria-de-boyaca', 'CAUCA': 'loteria-del-cauca',
    'ANTIOQUENITA_DIA': 'chance-antioquenita-dia', 'ANTIOQUENITA_TARDE': 'chance-antioquenita-tarde',
    'ASTRO_SOL': 'chance-astro-sol', 'ASTRO_LUNA': 'chance-astro-luna',
    'CAFETERITO_TARDE': 'chance-cafeterito-tarde', 'CAFETERITO_NOCHE': 'chance-cafeterito-noche',
    'CARIBENA_DIA': 'chance-caribena-dia', 'CARIBENA_NOCHE': 'chance-caribena-noche',
    'CHONTICO_DIA': 'chance-chontico-dia', 'CHONTICO_NOCHE': 'chance-chontico-noche',
    'CULONA_DIA': 'chance-culona-dia', 'CULONA_NOCHE': 'chance-culona-noche',
    'DORADO_MANANA': 'chance-dorado-manana', 'DORADO_TARDE': 'chance-dorado-tarde',
    'DORADO_NOCHE': 'chance-dorado-noche', 'FANTASTICA_DIA': 'chance-fantastica-dia',
    'FANTASTICA_NOCHE': 'chance-fantastica-noche', 'MOTILON_TARDE': 'chance-motilon-tarde',
    'MOTILON_NOCHE': 'chance-motilon-noche', 'PAISITA_DIA': 'chance-paisita-dia',
    'PAISITA_NOCHE': 'chance-paisita-noche', 'PIJAO_DE_ORO': 'chance-pijao-de-oro',
    'SAMAN': 'chance-saman-de-la-suerte', 'SINUANO_DIA': 'chance-sinuano-dia',
    'SINUANO_NOCHE': 'chance-sinuano-noche',
}

DATE_TXT = r'(\d{1,2})\s+de\s+([a-záéíóú]+)\s+(?:de|del)\s+(\d{4})'


def url_for(gid, d):
    return f'{BASE}{SLUGS[gid]}.php?del-dia={d.isoformat()}'


def _date(m):
    try:
        return date(int(m.group(3)), S.MONTHS[m.group(2).lower()], int(m.group(1)))
    except (KeyError, ValueError):
        return None


def parse_page(page_html, kind):
    """{'date', 'number', 'series'?, 'drawNumber'?, 'previous'?} ou None."""
    head = C._head(page_html)
    text, _ = S.extract(page_html)
    body = C._join_digits(C._flat(text))
    out = {}
    # Data da página: "Resultados de Lotería de Bogotá del Jueves 17 de Diciembre de 2026"
    m = re.search(r'\bdel?\s+(?:lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo)\s+' + DATE_TXT,
                  head, re.I) or re.search(DATE_TXT, head, re.I)
    if not m or not _date(m):
        return None
    out['date'] = _date(m)
    if kind == 'loteria':
        m = re.search(r'N[úu]mero\s*:?\s*(\d{4})\s*Serie\s*:?\s*(\d{3})\b', body, re.I)
        if not m:
            return None
        out['number'], out['series'] = m.group(1), m.group(2)
    else:
        m = re.search(r'N[úu]mero\s*:?\s*(\d{4})\b', body, re.I) or \
            re.search(r'\bResultado\b[^\d]{0,40}?\b(\d{4})\b(?!\s+de\s)', body, re.I)
        if not m:
            return None
        out['number'] = m.group(1)
        q = re.search(r'(?:\b5\s*ta\b|\bquinta\b)\s*:?\s*(\d)\b', body, re.I)
        if q:
            out['quinta'] = q.group(1)
    m = re.search(r'sorteo\s+N[º°o.]?\s*(\d{2,6})\b', body, re.I)
    if m:
        out['drawNumber'] = int(m.group(1))
    m = re.search(r'sorteo\s+anterior.{0,120}?' + DATE_TXT, body, re.I)
    if m and _date(m) and _date(m) < out['date']:
        out['previous'] = _date(m)
    return out


def same(rec, parsed, kind):
    if rec['number'] != parsed['number']:
        return False
    return kind != 'loteria' or rec.get('series') == parsed.get('series')


def run(only=None, with_chances=False, fetch=None, today=None):
    today = today or S.today_co()
    games = [g for g in SLUGS if (not only or g in only) and (with_chances or C.GAMES[g][0] == 'loteria' or only)]
    estado = S.load_json(C.ESTADO, {})
    fetch = fetch or S.Fetcher(MAX_REQUESTS)
    t0, reads, problems = time.time(), [0], []
    have = {g: C.load_game(g) for g in games}
    dirty = set()

    def save():
        for g in dirty:
            rows, notes = C.clean_rows(g, [have[g][k] for k in sorted(have[g])])
            for n in notes[:5]:
                log(f'  [aviso] {n}')
            have[g] = {date.fromisoformat(r['drawDate']): r for r in rows}
            path, _ = C.game_path(g)
            S.write_if_changed(path, {g: rows})
        dirty.clear()
        S.write_if_changed(C.ESTADO, estado)
        C.write_index(estado, today)

    def get(gid, d):
        """(resultado, html). resultado None se não houve sorteo nesta data ou não deu para ler."""
        page = fetch.get(url_for(gid, d))
        if not page:
            return None, None
        p = parse_page(page, C.GAMES[gid][0])
        if p is None or p['date'] != d:
            return None, page      # mostrou outro dia (ou nada): não houve sorteo nesta data
        return p, page

    log(f'Histórico em nacionalloteria.com: {len(games)} jogos (pausa de {S.DELAY:g} s).')
    try:
        for gid in games:
            kind = C.GAMES[gid][0]
            floor = C.HIST_DESDE[kind]
            st = estado.setdefault(gid, {}).setdefault('historico', {})
            if st.get('fim') and st.get('ate', '9999') <= floor.isoformat():
                continue
            if not have[gid]:
                problems.append(f'{gid}: sem nenhum sorteo para conferir — rode antes o coletor_loterias.py')
                log(f'  [aviso] {problems[-1]}')
                continue
            # Ponto de partida: o mais antigo que já temos, conferido neste site.
            # Ponto de partida: o mais antigo que já temos e que este site confirme
            # (o mais antigo pode ser de um feriado que aqui aparece em outra data).
            d0 = p = None
            page = None
            for cand in sorted(have[gid])[:6]:
                p, page = get(gid, cand)
                if p:
                    d0 = cand
                    break
            if not p:
                S.save_debug(f'nacional_{gid.lower()}_{min(have[gid])}.html', page or '')
                problems.append(f'{gid}: não consegui ler as páginas dos sorteos mais antigos em nacionalloteria.com (ver debug/)')
                log(f'  [aviso] {problems[-1]}')
                continue
            if not same(have[gid][d0], p, kind):
                S.save_debug(f'nacional_{gid.lower()}_{d0}.html', page)
                problems.append(f'{gid}: {d0} aqui é {p["number"]}, no outro site {have[gid][d0]["number"]} — parei este jogo')
                log(f'  [aviso] {problems[-1]}')
                continue
            log(f'{gid}: conferido em {d0} ({p["number"]}); descendo…')
            d, prev = d0, p.get('previous')
            stop = False
            while not stop:
                # Data do sorteo anterior: a que a página cita; se não citar, procura dia a dia.
                cands = ([prev] if prev else []) + [d - timedelta(days=k) for k in range(1, MAX_GAP_DAYS[kind] + 1)]
                found, below = None, False
                for c in dict.fromkeys(cands):
                    if c < floor:
                        below = True
                        break
                    p2, page2 = get(gid, c)
                    if c in have[gid]:
                        if p2 and not same(have[gid][c], p2, kind):
                            S.save_debug(f'nacional_{gid.lower()}_{c}.html', page2)
                            problems.append(f'{gid}: {c} diverge entre os sites — parei este jogo')
                            log(f'  [aviso] {problems[-1]}')
                            stop = True
                        found = (c, p2 or {})
                        break
                    if p2:
                        found = (c, p2)
                        break
                if stop:
                    break
                if not found:
                    st['fim'] = True
                    # chegou ao limite pedido (HIST_DESDE) ou ao começo do que o site tem
                    st['ate'] = floor.isoformat() if below else '0001-01-01'
                    log(f'{gid}: {"chegou a " + floor.isoformat() if below else "fim do histórico do site"} ({d})')
                    break
                c, p = found
                if c not in have[gid]:
                    rec = {'drawNumber': p.get('drawNumber'), 'drawDate': c.isoformat(), 'number': p['number'],
                           'series': p.get('series'), 'quinta': p.get('quinta')}
                    keys = ('drawNumber', 'drawDate', 'number', 'series') if kind == 'loteria' else \
                        ('drawNumber', 'drawDate', 'number', 'quinta')
                    have[gid][c] = {k: rec[k] for k in keys if rec.get(k) is not None}
                    dirty.add(gid)
                    reads[0] += 1
                    log(f'  {gid:<18} {c}  {p["number"]}{"-" + p["series"] if p.get("series") else ""}'
                        f'   (total {len(have[gid])})')
                    if reads[0] % C.SAVE_EVERY == 0:
                        save()
                        log(f'--- {reads[0]} sorteos, {fetch.used} páginas em {(time.time() - t0) / 60:.0f} min — salvo ---')
                st['ate'] = c.isoformat()
                d, prev = c, p.get('previous')
                if d <= floor:
                    st['fim'] = True
                    break
    except S.BudgetExceeded:
        log(f'Limite de {fetch.budget} páginas; continua na próxima execução.')
    except KeyboardInterrupt:
        log('\nInterrompido — salvando. Rode de novo para continuar.')
    except urllib.error.HTTPError as e:
        if e.code not in (403, 429):
            raise
        problems.append(f'nacionalloteria.com recusou o acesso (HTTP {e.code}). '
                        'O site bloqueia servidores como o do GitHub Actions: rode este script no seu PC.')
    save()
    log(f'\nResumo — {reads[0]} sorteos novos, {fetch.used} páginas, {(time.time() - t0) / 60:.0f} min.')
    for g in games:
        if have[g]:
            log(f'{g}: {len(have[g])} sorteos, desde {min(have[g])}')
    for p in problems:
        log(f'[aviso] {p}')
    return 1 if problems else 0


if __name__ == '__main__':
    args = sys.argv[1:]
    only = None
    if '--so' in args:
        only = {x.strip().upper() for x in args[args.index('--so') + 1].split(',')}
        bad = only - set(SLUGS)
        if bad:
            sys.exit(f'Jogos desconhecidos: {", ".join(sorted(bad))}')
    sys.exit(run(only, '--chances' in args))
