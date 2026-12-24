#!/usr/bin/env python3
"""Testes do scraper com páginas de exemplo (sem internet). Rodam no workflow
antes do scraper: se o parser quebrar, nada é publicado."""
import json
import os
import shutil
import sys
import tempfile
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scraper  # noqa: E402

TODAY = date(2026, 12, 20)

# Página de sorteo do Baloto: números separados por imagens, Superbalota por
# último, verificador com <select> 1..43, data do próximo sorteo depois.
BALOTO_2750 = """
<html><head><script>var x = [1,2,3,4,5,6];</script></head><body>
<h1>Resultado sorteo #2.750</h1>
<p>Sábado 19 de Diciembre de 2026</p>
<div><img src="baloto.png"> 12 <img src="b.png"> 16 <img src="b.png"> 18
<img src="b.png"> 21 <img src="b.png"> 29 <img src="sb.png"> 14</div>
<h3>ACUMULADO DEL SORTEO</h3><p>$26.400</p><p>MILLONES</p>
<table><tr><th>Aciertos</th><th>Ganadores</th></tr>
<tr><td>5 + SB</td><td>0</td><td>$0</td></tr>
<tr><td>5</td><td>1</td><td>$55.948.250</td></tr></table>
<form><label>NÚMERO SUPERBALOTA</label><select>""" + ''.join(f'<option>{i}</option>' for i in range(1, 44)) + """</select></form>
<p>Próximo sorteo: Lunes 21 de Diciembre de 2026 — $26.800 MILLONES</p>
</body></html>"""

# Variante: os 5 números juntos e a Superbalota com rótulo.
BALOTO_LABEL = """
<div class="sorteo">Sorteo 2749 · miércoles 16 de diciembre de 2026</div>
<ul><li>03</li><li>09</li><li>22</li><li>31</li><li>40</li></ul>
<p>Súper Balota</p><p>07</p>
"""

MILOTO_661 = """
<h2>SORTEO #661</h2><p>Viernes 18 de Diciembre de 2026</p>
<p>14</p><p>15</p><p>27</p><p>30</p><p>36</p>
<table><tr><td>17/12/2026</td><td>03-24-26-33-38</td><td><a href="/miloto/resultados-miloto/660/">ver</a></td></tr></table>
"""

RESULTADOS = """
<h1>Resultado sorteo #2750</h1><p>Sábado 19 de Diciembre de 2026</p>
<img src="baloto.png"> 12 16 18 21 29 14 <img src="revancha.png"> 03 05 14 30 37 11
<p>$26.800</p><p>MILLONES - ACUMULADO</p><p>$5.000</p><p>MILLONES - ACUMULADO</p>
<a href="/resultados-baloto/2750">ver</a><a href="/resultados-revancha/2750">ver</a>
<a href="/resultados-baloto/2749">ver</a>
"""

# Página antiga (formato 6 de 45, ordenado): não pode virar um sorteo válido.
OLD_FORMAT = '<h1>Sorteo 1500</h1><p>Sábado 3 de Junio de 2015</p><p>04 09 18 27 33 44</p>'


def check_parsers():
    d = scraper.parse_draw_page(BALOTO_2750, 'BALOTO', 2750, today=TODAY)
    assert d == {'drawNumber': 2750, 'drawDate': '2026-12-19', 'balls': [12, 16, 18, 21, 29],
                 'bonusBalls': [14], 'prizeValue': 26_400_000_000}, d

    d = scraper.parse_draw_page(BALOTO_LABEL, 'BALOTO', 2749, today=TODAY)
    assert d['balls'] == [3, 9, 22, 31, 40] and d['bonusBalls'] == [7] and d['drawDate'] == '2026-12-16', d

    d = scraper.parse_draw_page(MILOTO_661, 'MILOTO', 661, today=TODAY)
    assert d == {'drawNumber': 661, 'drawDate': '2026-12-18', 'balls': [14, 15, 27, 30, 36]}, d

    # Página de outro sorteo (redirecionamento) não é aceita.
    assert scraper.parse_draw_page(BALOTO_2750, 'BALOTO', 2700, today=TODAY) is None
    assert scraper.parse_draw_page(OLD_FORMAT, 'BALOTO', 1500, today=TODAY) is None

    assert scraper.latest_contest(RESULTADOS, 'BALOTO') == 2750
    assert scraper.latest_contest(MILOTO_661, 'MILOTO') == 661
    assert scraper.next_jackpots(RESULTADOS) == {'BALOTO': 26_800_000_000, 'REVANCHA': 5_000_000_000}
    assert scraper._money('$21.600.000.000') == 21_600_000_000


def check_full_run():
    """Simula o site inteiro: 3 sorteos recentes por modalidade, mais antigos em
    formato antigo (o backfill tem que parar sozinho)."""
    tmp = tempfile.mkdtemp()
    try:
        for name in ('DATA', 'DEBUG'):
            setattr(scraper, name, os.path.join(tmp, name.lower()))
        scraper.HIST = os.path.join(scraper.DATA, 'historico_colombia.json')
        scraper.RESUMO = os.path.join(scraper.DATA, 'resumo_tela_principal.json')
        scraper.ESTADO = os.path.join(scraper.DATA, 'estado.json')
        scraper.DELAY = 0
        scraper.today_co = lambda: TODAY

        def page_for(game, n):
            dt = date(2026, 12, 19) - timedelta(days=(2750 - n) * 2) if game != 'MILOTO' else date(2026, 12, 18) - timedelta(days=661 - n)
            meses = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre']
            fecha = f'{dt.day} de {meses[dt.month - 1]} de {dt.year}'
            if game == 'MILOTO':
                if n < 655:
                    return None
                return f'<h2>SORTEO #{n}</h2><p>{fecha}</p><p>{n % 30 + 1} {n % 30 + 2} 33 34 35</p>'
            if n < 2745:
                return f'<h1>Sorteo {n}</h1><p>{fecha}</p><p>04 09 18 27 33 44</p>'
            sb = 5 if game == 'BALOTO' else 9
            table = ('<table><tr><th>ACIERTOS</th><th>PREMIO TOTAL</th><th>GANADORES</th><th>PREMIO POR GANADOR</th></tr>'
                     '<tr><td>5 + SB</td><td>$0</td><td>0</td><td>$0</td></tr>'
                     '<tr><td>5</td><td>$100.000</td><td>2</td><td>$50.000</td></tr>'
                     '<tr><td>4 + SB</td><td>$30.000</td><td>3</td><td>$10.000</td></tr></table>'
                     '<p>PRÓXIMO SORTEO: Lunes 21 de Diciembre</p>') if game == 'BALOTO' and n == 2750 else ''
            return f'<h1>Sorteo #{n}</h1><p>{fecha}</p><p>{n % 30 + 1} {n % 30 + 2} 40 41 42 {sb}</p>{table}'

        def fake_get(self, url):
            self.used += 1
            if url == scraper.LATEST_PAGES['BALOTO']:
                return RESULTADOS
            if url == scraper.LATEST_PAGES['MILOTO']:
                return '<h2>SORTEO #661</h2><a href="/miloto/resultados-miloto/661/">x</a>'
            for game, (_, _, pattern, _) in scraper.GAMES.items():
                prefix = pattern.split('{n}')[0]
                if url.startswith(prefix):
                    n = int(url[len(prefix):].strip('/'))
                    if n > (661 if game == 'MILOTO' else 2750):
                        return None
                    return page_for(game, n)
            return None

        scraper.Fetcher.get = fake_get
        assert scraper.run() == 0
        hist = json.load(open(scraper.HIST))
        assert [d['drawNumber'] for d in hist['BALOTO']] == list(range(2745, 2751)), hist['BALOTO']
        assert [d['drawNumber'] for d in hist['MILOTO']] == list(range(655, 662))
        assert all('bonusBalls' not in d for d in hist['MILOTO'])
        assert hist['REVANCHA'][-1]['bonusBalls'] == [9]
        estado = json.load(open(scraper.ESTADO))
        assert estado['BALOTO']['completo'] and estado['BALOTO']['inicio'] == 2745, estado
        resumo = json.load(open(scraper.RESUMO))
        assert resumo['BALOTO'][0]['drawNumber'] == 2750 and len(resumo['BALOTO']) == 6
        assert resumo['proximoAcumulado']['BALOTO'] == 26_800_000_000
        nx = resumo['BALOTO'][0]
        assert nx['prizes'][1] == {'label': '5', 'winners': 2, 'amount': 50000, 'total': 100000}, nx.get('prizes')
        assert nx['nextDate'] == '2026-12-21'
        assert nx['nextContest'] == 2751 and nx['nextEstimate'] == 26_800_000_000 and nx['nextDate'] > nx['drawDate'], nx
        assert resumo['proximo']['MILOTO']['sorteo'] == 662 and 'fecha' in resumo['proximo']['MILOTO']
        # Segunda execução: nada novo, nada muda.
        before = open(scraper.HIST).read()
        assert scraper.run() == 0
        assert open(scraper.HIST).read() == before
    finally:
        shutil.rmtree(tmp)


def check_prizes():
    baloto = """<table><tr><th>ACIERTOS</th><th>PREMIO TOTAL</th><th>GANADORES</th><th>PREMIO POR GANADOR</th></tr>
    <tr><td>5 + SB</td><td>$0</td><td>0</td><td>$0</td></tr>
    <tr><td>5</td><td>$55.948.250</td><td>1</td><td>$55.948.250</td></tr>
    <tr><td>4 + SB</td><td>$11.213.000</td><td>5</td><td>$2.242.600</td></tr>
    <tr><td>4</td><td>$12.261.200</td><td>151</td><td>$81.200</td></tr>
    <tr><td>3 + SB</td><td>$10.626.950</td><td>257</td><td>$41.350</td></tr>
    <tr><td>3</td><td>$34.733.550</td><td>4.369</td><td>$7.950</td></tr>
    <tr><td>2 + SB</td><td>$27.764.900</td><td>2.749</td><td>$10.100</td></tr>
    <tr><td>0 + SB</td><td>$143.868.000</td><td>23.978</td><td>$6.000</td></tr></table>
    <p>PRÓXIMO SORTEO: Lunes 21 de Diciembre</p>"""
    text, _ = scraper.extract(baloto)
    p = scraper.parse_prizes(text, 'BALOTO')
    assert [x['label'] for x in p] == ['5 + SB', '5', '4 + SB', '4', '3 + SB', '3', '2 + SB', '0 + SB'], p
    assert p[3] == {'label': '4', 'winners': 151, 'amount': 81200, 'total': 12261200}, p[3]
    assert p[7]['winners'] == 23978 and p[7]['amount'] == 6000
    from datetime import date as _d
    assert scraper.parse_next(text, 'BALOTO', today=_d(2026, 12, 20)) == {'date': '2026-12-21'}
    # Outra ordem de colunas e rótulo "aciertos" (MiLoto)
    miloto = """<div>Aciertos Ganadores Premio por ganador Premio total</div>
    <div>5 aciertos 0 $0 $0</div><div>4 aciertos 26 $1.087.650 $28.278.900</div>
    <div>3 aciertos 899 $55.450 $49.849.550</div><div>2 aciertos 11.116 $4.000 $44.464.000</div>
    <div>Acumulado nuevo $400 millones</div>"""
    text, _ = scraper.extract(miloto)
    p = scraper.parse_prizes(text, 'MILOTO')
    assert [(x['label'], x['winners'], x['amount']) for x in p] == [
        ('5', 0, 0), ('4', 26, 1087650), ('3', 899, 55450), ('2', 11116, 4000)], p
    assert scraper.parse_next(text, 'MILOTO')['estimate'] == 400_000_000
    assert scraper.next_draw_date('MILOTO', '2026-12-18') == '2026-12-21'   # sex → seg
    assert scraper.next_draw_date('BALOTO', '2026-12-19') == '2026-12-21'   # sáb → seg
    assert scraper.parse_prizes('sem tabela aqui', 'BALOTO') == []


if __name__ == '__main__':
    check_prizes()
    check_parsers()
    check_full_run()
    print('ok')
