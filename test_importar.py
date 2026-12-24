#!/usr/bin/env python3
"""Testes do importar.py com arquivos sintéticos (rodam no workflow)."""
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import importar as I  # noqa: E402

fails = 0


def ok(cond, msg):
    global fails
    print(('OK   ' if cond else 'FALHA') + ' ' + msg)
    fails += 0 if cond else 1


def fake_history(seed=1):
    """Sorteos 1671–2080 com datas reais do calendário e números aleatórios,
    exceto os de referência, que usam o resultado publicado."""
    rnd = random.Random(seed)
    pause_dates = [d for d in sorted(I.CALENDAR)]  # só para ter datas fora da pausa
    lo, hi = I.ANCHORS[1940], I.ANCHORS[1983]
    # datas da pausa: 42 quartas/sábados quaisquer entre lo e hi (o teste não sabe a pausa real)
    cand, d = [], lo
    from datetime import timedelta
    while d < hi:
        d += timedelta(1)
        if d.weekday() in (2, 5) and d < hi:
            cand.append(d)
    pause = sorted(rnd.sample(cand, 42))
    out = {}
    for n in range(1671, 2081):
        dt = I.expected_date(n) or pause[n - 1941]
        row = {}
        for g in I.GAMES:
            ref = I.REFERENCE[g].get(n)
            row[g] = ref if ref else (sorted(rnd.sample(range(1, 44), 5)), rnd.randint(1, 16))
        out[n] = (dt, row)
    return out


def setup(tmp, existing=True):
    os.makedirs(os.path.join(tmp, 'data'))
    for f in ('importar.py',):
        shutil.copy(os.path.join(HERE, f), tmp)
    if existing:
        hist = {g: [{'drawNumber': 2081, 'drawDate': '2021-05-01', 'balls': [22, 23, 27, 28, 30],
                     'bonusBalls': [3], 'prizeValue': 1}] for g in I.GAMES}
        hist['MILOTO'] = [{'drawNumber': 1, 'drawDate': '2023-10-20', 'balls': [1, 2, 3, 4, 5]}]
        json.dump(hist, open(os.path.join(tmp, 'data', 'historico_colombia.json'), 'w'))
        json.dump({'BALOTO': {'completo': True}}, open(os.path.join(tmp, 'data', 'estado.json'), 'w'))


def run(tmp, *args):
    p = subprocess.run([sys.executable, 'importar.py', *args], cwd=tmp, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def load(tmp):
    return json.load(open(os.path.join(tmp, 'data', 'historico_colombia.json')))


H = fake_history()

# 1) Estilo Kaggle: cabeçalho, coluna de índice, data M/D/AAAA, sem número do sorteo, um arquivo por jogo
with tempfile.TemporaryDirectory() as tmp:
    setup(tmp)
    for g in I.GAMES:
        lines = ['Unnamed: 0,DateTime,Balota 1,Balota 2,Balota 3,Balota 4,Balota 5,Super Balota']
        for i, n in enumerate(sorted(H, reverse=True)):
            dt, row = H[n]
            b, sb = row[g]
            lines.append(f'{i},{dt.month}/{dt.day}/{dt.year},' + ','.join(map(str, b)) + f',{sb}')
        open(os.path.join(tmp, f'{g.lower()}.csv'), 'w').write('\n'.join(lines))
    code, out = run(tmp, 'baloto.csv', 'revancha.csv')
    ok(code == 0 and 'Simulação' in out, 'simulação sem --aplicar não grava')
    ok(len(load(tmp)['BALOTO']) == 1, 'data/ intacto na simulação')
    code, out = run(tmp, 'baloto.csv', 'revancha.csv', '--aplicar')
    h = load(tmp)
    ok(code == 0, 'importa formato Kaggle')
    ok(len(h['BALOTO']) == 411 and len(h['REVANCHA']) == 411, f'1671–2081 completos ({len(h["BALOTO"])})')
    b1679 = next(x for x in h['BALOTO'] if x['drawNumber'] == 1679)
    ok(b1679 == {'drawNumber': 1679, 'drawDate': '2017-05-20', 'balls': [1, 11, 28, 31, 41], 'bonusBalls': [9]},
       'sorteo 1679 com número, data e bolas certos')
    ok(h['BALOTO'][-1]['prizeValue'] == 1 and len(h['MILOTO']) == 1, 'dados oficiais preservados')
    ok('Faltando no formato atual: nada' in out, 'relatório diz que não falta nada')

# 2) Baloto + Revancha na mesma linha, sem cabeçalho, DD/MM/AA, números "01-11-28-31-41", faltando 2020-11 em diante
with tempfile.TemporaryDirectory() as tmp:
    setup(tmp)
    lines = []
    for n in sorted(H):
        dt, row = H[n]
        if n > 2030:
            continue
        (b, sb), (rb, rsb) = row['BALOTO'], row['REVANCHA']
        lines.append(f'{n};' + '-'.join(f'{x:02d}' for x in b) + f';{sb:02d};' +
                     '-'.join(f'{x:02d}' for x in rb) + f';{rsb:02d};{dt.day:02d}/{dt.month:02d}/{dt.year % 100:02d}')
    lines.insert(0, '1670;11-17-18-34-43-45;02-04-14-31-34-40;19/04/17')  # formato antigo
    open(os.path.join(tmp, 'historico.csv'), 'w').write('\n'.join(lines))
    code, out = run(tmp, 'historico.csv', '--aplicar')
    h = load(tmp)
    ok(code == 0 and len(h['REVANCHA']) == 1 + 2030 - 1670, f'formato combinado importa ({len(h["REVANCHA"])})')
    ok('formato antigo' in out or 'formato não reconhecido' in out, 'linha 6/45 ignorada com aviso')
    ok('2031-2080' in out, 'relatório mostra o buraco que sobrou')

# 3) Resultado de referência errado → nada é gravado
with tempfile.TemporaryDirectory() as tmp:
    setup(tmp)
    lines = ['sorteo,fecha,n1,n2,n3,n4,n5,superbalota']
    for n in range(1671, 1700):
        dt, row = H[n]
        b, sb = row['BALOTO']
        if n == 1674:
            b = [5, 6, 7, 12, 38]
        lines.append(f'{n},{dt.isoformat()},' + ','.join(map(str, b)) + f',{sb}')
    open(os.path.join(tmp, 'baloto_2017.csv'), 'w').write('\n'.join(lines))
    code, out = run(tmp, 'baloto_2017.csv', '--aplicar')
    ok(code == 1 and 'resultado publicado' in out, 'divergência com resultado publicado cancela')
    ok(len(load(tmp)['BALOTO']) == 1, 'nada gravado após erro')

# 4) Número do sorteo trocado (data não bate com o calendário) → erro
with tempfile.TemporaryDirectory() as tmp:
    setup(tmp)
    lines = ['sorteo,fecha,n1,n2,n3,n4,n5,superbalota']
    for n in range(1700, 1710):
        dt, row = H[n]
        b, sb = row['BALOTO']
        lines.append(f'{n + 1},{dt.isoformat()},' + ','.join(map(str, b)) + f',{sb}')
    open(os.path.join(tmp, 'baloto_x.csv'), 'w').write('\n'.join(lines))
    code, out = run(tmp, 'baloto_x.csv')
    ok(code == 1 and 'calendário diz' in out, 'numeração deslocada é detectada')

# 5) Pausa da pandemia incompleta → trecho fica de fora, resto entra
with tempfile.TemporaryDirectory() as tmp:
    setup(tmp)
    lines = ['DateTime,Balota 1,Balota 2,Balota 3,Balota 4,Balota 5,Super Balota']
    for n in sorted(H):
        if n == 1960:
            continue
        dt, row = H[n]
        b, sb = row['BALOTO']
        lines.append(f'{dt.isoformat()},' + ','.join(map(str, b)) + f',{sb}')
    open(os.path.join(tmp, 'baloto.csv'), 'w').write('\n'.join(lines))
    code, out = run(tmp, 'baloto.csv', '--aplicar')
    h = load(tmp)
    ok(code == 0 and len(h['BALOTO']) == 411 - 42, f'pausa incompleta fica de fora ({len(h["BALOTO"])})')
    ok('pausa' in out and '1941-1982' in out, 'aviso e buraco 1941-1982 no relatório')

# 6) Modo pasta (workflow): importa e move para importar/feitos
with tempfile.TemporaryDirectory() as tmp:
    setup(tmp)
    os.makedirs(os.path.join(tmp, 'importar'))
    lines = ['fecha,n1,n2,n3,n4,n5,sb'] + [
        f'{H[n][0].isoformat()},' + ','.join(map(str, H[n][1]['REVANCHA'][0])) + f',{H[n][1]["REVANCHA"][1]}'
        for n in range(1671, 1680)]
    open(os.path.join(tmp, 'importar', 'revancha_inicio.csv'), 'w').write('\n'.join(lines))
    code, out = run(tmp, '--pasta', 'importar', '--aplicar')
    ok(code == 0 and os.path.exists(os.path.join(tmp, 'importar', 'feitos', 'revancha_inicio.csv')),
       'modo pasta importa e move o arquivo')
    code, out = run(tmp, '--pasta', 'importar', '--aplicar')
    ok(code == 0 and 'Nada para importar' in out, 'pasta vazia não faz nada')

print('\nTudo certo.' if not fails else f'\n{fails} falha(s).')
sys.exit(1 if fails else 0)
