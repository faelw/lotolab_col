#!/usr/bin/env python3
"""Importa resultados antigos de Baloto/Revancha (2017–2021) a partir de um CSV.

O baloto.com só publica páginas por sorteo a partir do 2081 (maio/2021). O formato
atual (5 números de 1 a 43 + Superbalota 1–16) começou no sorteo 1671
(22/04/2017). Este script completa 1671–2080 com um arquivo externo (por exemplo
o dataset "Baloto Colombia" do Kaggle) SEM confiar cegamente nele:

  * Aceita CSV com ou sem cabeçalho, separado por , ; tab ou |, datas em
    AAAA-MM-DD, DD/MM/AAAA ou MM/DD/AAAA, números em colunas ou "01-11-28-31-41".
  * Uma linha pode ter Baloto e Revancha juntos (12 números) ou só um jogo
    (o jogo vem de uma coluna, do nome do arquivo ou de --jogo).
  * Se o arquivo não tiver o número do sorteo, ele é calculado pela data:
    até a pandemia os sorteos eram toda quarta e sábado sem falhar, e a
    numeração é conferida contra datas conhecidas (âncoras).
  * Confere cada sorteo: 5 números distintos de 1 a 43, Superbalota 1–16, data
    em dia de sorteo, dentro do formato atual.
  * Confere contra resultados de referência (jornais/arquivo do próprio site) e
    contra o que já está em data/: QUALQUER divergência cancela a importação
    inteira — nada é gravado.

Uso:
  python3 importar.py baloto.csv                 # só mostra o relatório (não grava)
  python3 importar.py baloto.csv --aplicar       # grava em data/
  python3 importar.py --pasta importar --aplicar # todos os .csv da pasta (workflow);
                                                 # arquivos importados vão para importar/feitos/
  python3 importar.py dados.csv --jogo revancha  # quando o arquivo não diz o jogo
"""
import csv
import io
import json
import os
import re
import shutil
import sys
from datetime import date, datetime, timedelta

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, 'data')
HIST = os.path.join(DATA, 'historico_colombia.json')
ESTADO = os.path.join(DATA, 'estado.json')

FORMAT_START = 1671                      # primeiro sorteo 5/43 + SB 1–16
FORMAT_START_DATE = date(2017, 4, 22)
GAMES = ('BALOTO', 'REVANCHA')           # mesma numeração e mesma data

# Número ↔ data conhecidos. Batem exatamente com o calendário quarta/sábado,
# com uma pausa de 10 sorteos no início da pandemia (entre 1940 e 1983).
ANCHORS = {
    1671: date(2017, 4, 22), 1672: date(2017, 4, 26), 1673: date(2017, 4, 29),
    1674: date(2017, 5, 3), 1678: date(2017, 5, 17), 1679: date(2017, 5, 20),
    1721: date(2017, 10, 14), 1761: date(2018, 3, 3), 1777: date(2018, 4, 28),
    1798: date(2018, 7, 11), 1799: date(2018, 7, 14), 1803: date(2018, 7, 28),
    1841: date(2018, 12, 8), 1859: date(2019, 2, 9), 1868: date(2019, 3, 13),
    1881: date(2019, 4, 27), 1912: date(2019, 8, 14), 1921: date(2019, 9, 14),
    1934: date(2019, 10, 30), 1939: date(2019, 11, 16), 1940: date(2019, 11, 20),
    1983: date(2020, 5, 23), 2000: date(2020, 7, 22), 2081: date(2021, 5, 1),
}
PAUSE = (1940, 1983)   # dentro deste intervalo o calendário não é regular

# Resultados publicados (histórico oficial Baloto/Revancha de 2017) usados
# para conferir o arquivo importado: (bolas, superbalota).
REFERENCE = {
    'BALOTO': {
        1671: ([15, 28, 36, 37, 41], 10), 1672: ([1, 2, 25, 31, 33], 14),
        1673: ([6, 19, 25, 28, 36], 1), 1674: ([5, 6, 7, 12, 37], 6),
        1678: ([15, 21, 26, 28, 36], 3), 1679: ([1, 11, 28, 31, 41], 9),
    },
    'REVANCHA': {
        1671: ([3, 9, 10, 21, 40], 10), 1672: ([9, 12, 16, 28, 38], 1),
        1673: ([8, 21, 22, 37, 38], 4), 1674: ([5, 12, 15, 20, 42], 14),
        1678: ([1, 20, 25, 27, 34], 3), 1679: ([4, 13, 20, 31, 33], 8),
    },
}


def expected_date(n):
    """Data esperada do sorteo n pelo calendário quarta/sábado (None na pausa)."""
    if PAUSE[0] < n < PAUSE[1]:
        return None
    base_n = max(k for k in ANCHORS if k <= n and not (PAUSE[0] < k < PAUSE[1])) \
        if n >= FORMAT_START else None
    if base_n is None:
        return None
    d, k = ANCHORS[base_n], base_n
    while k < n:
        d += timedelta(days=1)
        if d.weekday() in (2, 5):
            k += 1
    return d


# --------------------------------------------------------------------------
# Leitura tolerante do CSV
# --------------------------------------------------------------------------
DATE_PATTERNS = [
    (re.compile(r'^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[ T].*)?$'), 'ymd'),
    (re.compile(r'^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})(?:[ T].*)?$'), 'xy4'),
    (re.compile(r'^(\d{1,2})[-/.](\d{1,2})[-/.](\d{2})(?:[ T].*)?$'), 'xy2'),
]
NUM_GROUP = re.compile(r'^\d{1,2}(?:\s*[-\s]\s*\d{1,2}){2,}$')


def _date_candidates(cell):
    """Todas as leituras possíveis de uma célula de data: [(date, 'dmy'|'mdy'|'ymd')]."""
    s = cell.strip()
    for rx, kind in DATE_PATTERNS:
        m = rx.match(s)
        if not m:
            continue
        a, b, c = (int(x) for x in m.groups())
        out = []
        if kind == 'ymd':
            tries = [((a, b, c), 'ymd')]
        else:
            y = c if kind == 'xy4' else 2000 + c
            tries = [((y, b, a), 'dmy'), ((y, a, b), 'mdy')]
        for (y, mo, d), tag in tries:
            try:
                out.append((date(y, mo, d), tag))
            except ValueError:
                pass
        return out
    return []


def _game_of(text):
    t = text.lower()
    if 'revancha' in t:
        return 'REVANCHA'
    if 'baloto' in t:
        return 'BALOTO'
    return None


HEADER_WORDS = re.compile(r'[a-z]', re.I)
DRAW_HDR = re.compile(r'sorteo|draw|concurso|id\b|^id$|numero_?sorteo|n[uú]mero', re.I)
SB_HDR = re.compile(r'super|^sb$|bonus|adicional', re.I)
DATE_HDR = re.compile(r'fecha|date|data|dia', re.I)
GAME_HDR = re.compile(r'juego|game|tipo|modalidad|jogo', re.I)


def read_rows(path):
    raw = open(path, 'rb').read()
    for enc in ('utf-8-sig', 'latin-1'):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=',;\t|')
        delim = dialect.delimiter
    except csv.Error:
        delim = ','
    rows = [r for r in csv.reader(io.StringIO(text), delimiter=delim) if any(c.strip() for c in r)]
    header = None
    if rows and any(HEADER_WORDS.search(c) and not _date_candidates(c) and not _game_of(c)
                    for c in rows[0]):
        header = [c.strip() for c in rows[0]]
        rows = rows[1:]
    return header, rows


def parse_file(path, forced_game=None):
    """Devolve ([registro], [aviso]). Registro: {game, date_opts, n, balls, sb, linha}."""
    header, rows = read_rows(path)
    warnings = []
    file_game = forced_game or _game_of(os.path.basename(path))
    roles = {}
    if header:
        for i, h in enumerate(header):
            if DATE_HDR.search(h) and 'date' not in roles:
                roles['date'] = i
            elif GAME_HDR.search(h) and 'game' not in roles:
                roles['game'] = i
            elif SB_HDR.search(h):
                roles.setdefault('sb', []).append(i)
            elif DRAW_HDR.search(h) and not re.search(r'balota|ball|bola|n\d', h, re.I) \
                    and 'draw' not in roles:
                roles['draw'] = i
    # Colunas de índice (0,1,2,...) ou dia da semana não são números sorteados.
    ignore = set()
    if len(rows) >= 5:
        for j in range(max(len(r) for r in rows)):
            if j in roles.values() or j in roles.get('sb', []):
                continue
            vals = [int(r[j]) for r in rows if j < len(r) and r[j].strip().isdigit()]
            if len(vals) < 0.9 * len(rows):
                continue
            diffs = {b - a for a, b in zip(vals, vals[1:])}
            if diffs in ({1}, {-1}):
                if min(vals) >= 1000 and 'draw' not in roles:
                    roles['draw'] = j
                else:
                    ignore.add(j)
            elif max(vals) <= 7 and len(set(vals)) <= 3:
                ignore.add(j)
    if header:
        for i, h in enumerate(header):
            if re.search(r'^unnamed|^index$|^idx$|semana|weekday|^dow$', h, re.I):
                ignore.add(i)
    records = []
    for ln, row in enumerate(rows, start=2 if header else 1):
        cells = [c.strip() for c in row]
        date_opts, game, draw = [], None, None
        nums, sb_cells = [], []
        for i, c in enumerate(cells):
            if not c or i in ignore:
                continue
            if i == roles.get('date') or (not date_opts and 'date' not in roles and _date_candidates(c)):
                date_opts = _date_candidates(c)
                continue
            if i == roles.get('game') or (not re.search(r'\d', c) and _game_of(c)):
                game = _game_of(c) or game
                continue
            if i == roles.get('draw'):
                if c.isdigit():
                    draw = int(c)
                continue
            if NUM_GROUP.match(c):
                nums.extend(int(x) for x in re.findall(r'\d+', c))
                continue
            if re.fullmatch(r'\d+(\.0+)?', c):
                v = int(float(c))
                if i in roles.get('sb', []):
                    sb_cells.append(v)
                elif v > 45 and 'draw' not in roles and draw is None and 1000 <= v <= 3000:
                    draw = v
                elif v <= 45:
                    nums.append(v)
        if not date_opts and draw is None:
            if nums:
                warnings.append(f'{os.path.basename(path)}:{ln}: linha sem data nem sorteo — ignorada')
            continue
        groups = []
        if len(nums) == 6 and not sb_cells:
            groups = [(game or file_game, nums[:5], nums[5])]
        elif len(nums) == 5 and len(sb_cells) == 1:
            groups = [(game or file_game, nums, sb_cells[0])]
        elif len(nums) == 12 and not sb_cells and (max(nums[5], nums[11]) > 16 or
                                                    len(set(nums[:6])) == 6 and len(set(nums[6:])) == 6
                                                    and draw is not None and draw < FORMAT_START):
            warnings.append(f'{os.path.basename(path)}:{ln}: formato antigo (6 números de 1 a 45) — ignorada')
            continue
        elif len(nums) == 12 and not sb_cells:
            groups = [('BALOTO', nums[:5], nums[5]), ('REVANCHA', nums[6:11], nums[11])]
        elif len(nums) == 10 and len(sb_cells) == 2:
            groups = [('BALOTO', nums[:5], sb_cells[0]), ('REVANCHA', nums[5:], sb_cells[1])]
        else:
            warnings.append(f'{os.path.basename(path)}:{ln}: {len(nums)} números + {len(sb_cells)} superbalota — '
                            'formato não reconhecido (pode ser do formato antigo 6/45) — ignorada')
            continue
        for g, balls, sb in groups:
            if g is None:
                raise SystemExit(f'{path}: não sei se é Baloto ou Revancha. Use --jogo baloto|revancha '
                                 'ou coloque o nome do jogo no nome do arquivo.')
            records.append({'game': g, 'date_opts': date_opts, 'n': draw,
                            'balls': sorted(balls), 'sb': sb, 'linha': f'{os.path.basename(path)}:{ln}'})
    return records, warnings


def resolve_dates(records):
    """Escolhe DD/MM ou MM/DD para o arquivo todo: a leitura com mais datas em dia de sorteo."""
    score = {}
    for r in records:
        for d, tag in r['date_opts']:
            if d.weekday() in (0, 2, 5):
                score[tag] = score.get(tag, 0) + 1
    best = max(score, key=score.get) if score else None
    for r in records:
        opts = r['date_opts']
        pick = next((d for d, t in opts if t == best), None) or (opts[0][0] if opts else None)
        r['date'] = pick
    return best


# --------------------------------------------------------------------------
# Numeração e conferência
# --------------------------------------------------------------------------
def _calendar():
    """data -> número para todo sorteo fora da pausa da pandemia (1671–2080)."""
    m = {}
    for n in range(FORMAT_START, 2081):
        d = expected_date(n)
        if d:
            m[d] = n
    return m


CALENDAR = _calendar()


def number_by_date(records, game, errors, warnings, existing=None):
    """Preenche o número do sorteo pela data.

    Fora da pausa da pandemia o calendário quarta/sábado dá o número exato (e
    bate com todas as âncoras). Dentro da pausa (1941–1982) só numero se o
    arquivo tiver os 42 sorteos daquele trecho; senão o trecho fica de fora.
    """
    rows = [r for r in records if r['game'] == game and r['n'] is None and r['date']]
    lo, hi = ANCHORS[PAUSE[0]], ANCHORS[PAUSE[1]]
    inside = sorted({r['date'] for r in rows if lo < r['date'] < hi})
    pause_num = {}
    if inside:
        expected = PAUSE[1] - PAUSE[0] - 1
        if len(inside) == expected:
            pause_num = {d: PAUSE[0] + 1 + i for i, d in enumerate(inside)}
        else:
            warnings.append(f'{game}: trecho da pausa da pandemia ({lo} a {hi}) com {len(inside)} datas, '
                            f'esperado {expected} — não dá para numerar com certeza, ficou de fora')
    official = {date.fromisoformat(x['drawDate']): n for n, x in (existing or {}).items()}
    for r in rows:
        d = r['date']
        if d in official:          # já temos do site: numera para conferir
            r['n'] = official[d]
            continue
        if d >= date(2021, 5, 1) or d < FORMAT_START_DATE:
            continue  # fora do buraco 1671–2080: o site oficial cobre ou é formato antigo
        if lo < d < hi:
            r['n'] = pause_num.get(d)
        elif d in CALENDAR:
            r['n'] = CALENDAR[d]
        else:
            errors.append(f'{r["linha"]}: {game} em {d} ({d.strftime("%a")}) não é dia de sorteo '
                          'nesse período — data errada no arquivo?')


def check(records, existing, errors, warnings):
    out = {g: {} for g in GAMES}
    for r in records:
        g, n, d = r['game'], r['n'], r['date']
        tag = r['linha']
        if n is None:
            continue
        if n < FORMAT_START or (d and d < FORMAT_START_DATE):
            warnings.append(f'{tag}: sorteo {n} é anterior ao formato atual (5/43) — ignorado')
            continue
        b, sb = r['balls'], r['sb']
        if len(set(b)) != 5 or min(b) < 1 or max(b) > 43 or not 1 <= sb <= 16:
            errors.append(f'{tag}: {g} {n} inválido ({b} SB {sb})')
            continue
        if d is None:
            errors.append(f'{tag}: {g} {n} sem data')
            continue
        exp = expected_date(n)
        if exp and exp != d:
            errors.append(f'{tag}: {g} {n} com data {d}, mas o calendário diz {exp}')
            continue
        if not exp and d.weekday() not in (2, 5):
            errors.append(f'{tag}: {g} {n} em {d} ({d.strftime("%A")}), fora de quarta/sábado')
            continue
        ref = REFERENCE[g].get(n)
        if ref and (ref[0] != b or ref[1] != sb):
            errors.append(f'{tag}: {g} {n} = {b} SB {sb}, mas o resultado publicado é {ref[0]} SB {ref[1]}')
            continue
        old = existing[g].get(n)
        if old and (old['balls'] != b or (old.get('bonusBalls') or [None])[0] != sb or old['drawDate'] != d.isoformat()):
            errors.append(f'{tag}: {g} {n} diverge do que já está em data/ '
                          f'({old["drawDate"]} {old["balls"]} SB {old.get("bonusBalls")})')
            continue
        prev = out[g].get(n)
        if prev and (prev['balls'] != b or prev['bonusBalls'][0] != sb):
            errors.append(f'{tag}: {g} {n} aparece duas vezes com números diferentes')
            continue
        out[g][n] = {'drawNumber': n, 'drawDate': d.isoformat(), 'balls': b, 'bonusBalls': [sb]}
    return out


def gaps(numbers, lo, hi):
    """Faixas faltando em [lo, hi]: ['1990-2040', ...]."""
    have = set(numbers)
    res, start = [], None
    for n in range(lo, hi + 2):
        missing = n <= hi and n not in have
        if missing and start is None:
            start = n
        elif not missing and start is not None:
            res.append(f'{start}' if start == n - 1 else f'{start}-{n - 1}')
            start = None
    return res


def main(argv):
    apply = '--aplicar' in argv
    forced = None
    if '--jogo' in argv:
        forced = argv[argv.index('--jogo') + 1].upper()
        if forced not in GAMES:
            raise SystemExit('--jogo deve ser baloto ou revancha')
    files = []
    if '--pasta' in argv:
        folder = os.path.join(ROOT, argv[argv.index('--pasta') + 1])
        if os.path.isdir(folder):
            files = sorted(os.path.join(folder, f) for f in os.listdir(folder) if f.lower().endswith('.csv'))
        if not files:
            print('Nada para importar.')
            return 0
    files += [a for a in argv if a.lower().endswith('.csv') and os.path.isfile(a)]
    if not files:
        print(__doc__)
        return 2

    hist = json.load(open(HIST, encoding='utf-8')) if os.path.exists(HIST) else {}
    existing = {g: {d['drawNumber']: d for d in hist.get(g, [])} for g in GAMES}

    errors, warnings, records = [], [], []
    for f in files:
        recs, w = parse_file(f, forced)
        records += recs
        warnings += w
    fmt = resolve_dates(records)
    print(f'{len(files)} arquivo(s), {len(records)} resultados lidos; datas lidas como {fmt or "-"}.')
    for g in GAMES:
        number_by_date(records, g, errors, warnings, existing[g])
    imported = check(records, existing, errors, warnings)

    for w in warnings[:30]:
        print('[aviso]', w)
    if len(warnings) > 30:
        print(f'[aviso] ... e mais {len(warnings) - 30}')
    for g in GAMES:
        merged = dict(existing[g])
        merged.update(imported[g])
        seq = [merged[k] for k in sorted(merged)]
        for a, b in zip(seq, seq[1:]):
            if b['drawDate'] <= a['drawDate']:
                errors.append(f'{g}: sorteo {b["drawNumber"]} ({b["drawDate"]}) não vem depois do '
                              f'{a["drawNumber"]} ({a["drawDate"]})')
                break
    if errors:
        for e in errors[:40]:
            print('[ERRO]', e)
        print(f'\n{len(errors)} problema(s). NADA foi gravado.')
        return 1

    new_counts = {}
    for g in GAMES:
        new = {n: d for n, d in imported[g].items() if n not in existing[g]}
        new_counts[g] = len(new)
        merged = dict(existing[g])
        merged.update(new)
        hist[g] = [merged[k] for k in sorted(merged)]
        top = (min(existing[g]) - 1) if existing[g] else (max(merged) if merged else FORMAT_START)
        conf = sum(1 for n in imported[g] if n in existing[g])
        refs = sum(1 for n in imported[g] if n in REFERENCE[g])
        falta = gaps(merged, FORMAT_START, top)
        print(f'{g}: +{len(new)} sorteos novos, {conf} já existentes conferidos, {refs} conferidos com '
              f'resultado publicado. Faltando no formato atual: {", ".join(falta) if falta else "nada"}')

    if not apply:
        print('\nSimulação — nada gravado. Rode de novo com --aplicar para gravar.')
        return 0
    if sum(new_counts.values()):
        os.makedirs(DATA, exist_ok=True)
        with open(HIST, 'w', encoding='utf-8') as fh:
            fh.write(json.dumps(hist, ensure_ascii=False, separators=(',', ':')) + '\n')
        estado = json.load(open(ESTADO, encoding='utf-8')) if os.path.exists(ESTADO) else {}
        for g in GAMES:
            estado.setdefault(g, {})['importado'] = sorted(set(estado.get(g, {}).get('importado', []) +
                                                               [os.path.basename(f) for f in files]))
        with open(ESTADO, 'w', encoding='utf-8') as fh:
            fh.write(json.dumps(estado, ensure_ascii=False, separators=(',', ':')) + '\n')
        print('Gravado em data/.')
    if '--pasta' in argv:
        done = os.path.join(os.path.dirname(files[0]), 'feitos')
        os.makedirs(done, exist_ok=True)
        for f in files:
            shutil.move(f, os.path.join(done, os.path.basename(f)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
