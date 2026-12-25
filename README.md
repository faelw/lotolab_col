# lotolab_col — resultados para o LotoLab Colombia

Scraper em Python (só biblioteca padrão) + GitHub Actions que publica os resultados de
**Baloto, Revancha e MiLoto** em JSON para o app.

| Arquivo | O que é |
|---|---|
| `scraper.py` | Busca em baloto.com, valida e grava `data/` |
| `test_scraper.py` | Testes do parser (rodam antes de publicar) |
| `importar.py` | Importa o histórico antigo (2017–2021) de um CSV, com conferência |
| `test_importar.py` | Testes do importador |
| `importar/` | Coloque aqui o .csv a importar — o workflow roda sozinho |
| `coletor_loterias.py` | Loterías tradicionais (14) e chances (25) — um JSON por jogo |
| `test_coletor.py` | Testes do coletor com um site simulado |
| `historico_loterias.py` | Histórico antigo das loterías/chances (nacionalloteria.com), conferido |
| `test_historico.py` | Testes do histórico |
| `.github/workflows/update_loterias.yml` | Roda 4× por dia (chances saem manhã, tarde e noite) |
| `.github/workflows/update_data.yml` | Roda 2× por dia e no botão *Run workflow* |
| `data/historico_colombia.json` | Histórico completo — **gerado sozinho** |
| `data/resumo_tela_principal.json` | Últimos 10 de cada + próximo acumulado — **gerado sozinho** |
| `data/estado.json` | Até onde o histórico já foi baixado — **gerado sozinho** |

A pasta `data/` não precisa ser enviada: o workflow cria.

## Como funciona
1. Lê `baloto.com/resultados` e `baloto.com/miloto/resultados/` para saber o último sorteo.
2. Baixa os sorteos novos, um por página (`/resultados-baloto/N`, `/resultados-revancha/N`,
   `/miloto/resultados-miloto/N/`).
3. Com o que sobra do limite de páginas, completa o histórico para trás. Para sozinho quando
   chega ao início do formato atual (5 números + Superbalota).
4. Valida (5 números distintos no volante, Superbalota 1–16, datas em ordem) e grava.

Respeita o `robots.txt` do site: não usa as listagens com `?page=` nem a `/api/`, e espera
1,5 s entre páginas.

## Primeira vez (baixar o histórico)
Actions › Atualizar resultados › Run workflow › `max_requests` = `1500`. Repita até o log mostrar
"completo" para as três modalidades (ou deixe as execuções diárias terminarem sozinhas).

## Se o site mudar
O job falha quando um sorteo novo não pode ser lido, e o GitHub avisa por e-mail. A página fica em
*Artifacts › debug-html* da execução. Mande esse arquivo para ajustar o parser. Para testar no
computador: `python3 scraper.py --offline pagina.html baloto 2750`.

## Histórico completo (desde 2017)
O formato atual do Baloto/Revancha (5 números de 1 a 43 + Superbalota 1–16) começou no
sorteo **1671 (22/04/2017)**. O baloto.com só tem páginas a partir do **2081 (maio/2021)**,
então 1671–2080 vêm de um arquivo externo. O MiLoto está completo desde o sorteo 1.

1. Baixe o CSV (ex.: Kaggle › "Baloto Colombia" de jaforero — precisa de conta grátis).
2. No GitHub: pasta `importar/` › *Add file › Upload files* › envie o(s) .csv › Commit.
3. O workflow roda sozinho. O log mostra quantos entraram, quantos foram conferidos e o que
   ainda falta. Se der certo, o arquivo vai para `importar/feitos/`.

O que o importador confere antes de gravar (qualquer erro = nada é gravado):
- 5 números distintos de 1 a 43 e Superbalota 1–16; linhas do formato antigo (6/45) são ignoradas;
- número do sorteo × data pelo calendário (quarta e sábado até 2021, com a pausa de 10 sorteos
  na pandemia em 2020) e por datas conhecidas;
- resultados publicados de 2017 (1671–1679) e tudo que já está em `data/`.

Sem o número do sorteo no arquivo, ele é calculado pela data. No trecho da pausa (1941–1982)
só entra se o arquivo tiver os 42 sorteos dele.

`data/estado.json` mostra, por jogo, `formatoDesde`, `sorteos`, `lacunas` (faixas que faltam) e
`historicoCompleto`.

Testar no computador antes: `python3 importar.py arquivo.csv` (só mostra o relatório).

## Loterías tradicionais e chances (um arquivo por jogo)
Fonte: resultadodelaloteria.com (o robots.txt só bloqueia `/ws/` e `/api/`, que não usamos).

| Arquivo | Conteúdo |
|---|---|
| `data/loterias/<ID>.json` | `{"BOGOTA":[{drawNumber, drawDate, number, series}]}` — do mais antigo ao mais novo |
| `data/chances/<ID>.json` | `{"DORADO_NOCHE":[{drawDate, number, drawNumber?, quinta?, signo?}]}` |
| `data/recentes.json` | Últimos 45 dias de todos — o app junta só o que falta |
| `data/indice.json` | Por jogo: arquivo, total, primeira/última data, último sorteo, completo |
| `data/estado_loterias.json` | Até onde o histórico desceu (não apagar) |

Os IDs e slugs estão no começo de `coletor_loterias.py` (`LOTERIAS` e `CHANCES`); para incluir
outro jogo do site, acrescente uma linha.

**Segurança dos dados:** cada sorteo novo é lido na página dele e conferido com a lista do site.
Se não bater, aquele jogo não é gravado, a página vai para *Artifacts › debug-loterias* e o job
falha (o GitHub avisa por e-mail). Mande o arquivo para ajustar o parser.

### Histórico antigo (importante)
O resultadodelaloteria.com só mantém os **~20 últimos sorteos** de cada jogo; links mais antigos
devolvem a página do jogo. Por isso o coletor diário só **mantém** o histórico daqui para frente.
O passado vem do `historico_loterias.py`, que usa o nacionalloteria.com (uma página por data,
com o sorteo anterior indicado em cada uma). Ele começa pelo sorteo mais antigo que o coletor
já tem e confere o número nos dois sites antes de descer — se divergir, para aquele jogo.

    python3 coletor_loterias.py              # 1º: pega os últimos ~20 de cada jogo
    python3 historico_loterias.py            # 2º: desce as 14 loterías até 2000
    python3 historico_loterias.py --chances  # (opcional) chances até 2025 (HIST_DESDE_CHANCES)
    git add data && git commit -m "Histórico" && git push

Páginas antigas não trazem o número do sorteo: esses registros ficam só com data, número e série
(o app trata a data como chave).

### Rodar no PC/Termux
Pausa de 1 s e sem limite de páginas: `MAX_REQUESTS=100000 REQUEST_DELAY=1 python3 historico_loterias.py`.
As 14 loterías até 2000 dão ~9 mil páginas (2–3 h). Pode parar com Ctrl+C e continuar depois.
Para mudar o período: `HIST_DESDE_LOTERIAS=2010-01-01` ou `HIST_DESDE_CHANCES=2024-01-01`.

Sem PC: *Actions › Atualizar loterias e chances › Run workflow* com `historico` = `sim` e
`max_requests` = 3000 (repita até o log dizer que chegou ao fim).

### Dados embutidos no app
Antes de gerar uma versão, no projeto do app: `python3 tool/atualizar_snapshot.py`. Ele baixa o
histórico atual para `assets/data/`; o app instalado só baixa o que sair depois.

## Quando o site bloqueia o GitHub

resultadodelaloteria.com e nacionalloteria.com às vezes recusam (HTTP 403) os servidores do GitHub Actions.
O workflow então termina com um aviso (sem falhar). Para coletar, rode em casa — PC ou celular (Termux):

    ./rodar_em_casa.sh            # Linux / macOS / Termux / Git Bash
    rodar_em_casa.bat             # Windows

O script puxa o repositório, coleta o que falta e faz commit + push só se houver algo novo.

## Fonte das loterías e chances (desde 25/12/2026)

`coletor_rl.py` lê resultadosloterias.com.co (histórico por ano desde 2018, com número do sorteo,
serie, quinta cifra, signo e — na Paisita Noche — o animal). O resultadodelaloteria.com passou a
recusar coletores; `coletor_loterias.py` ficou só como referência. Testes: `python3 test_rl.py`.
