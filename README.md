# lotolab_col — resultados para o LotoLab Colombia

Scraper em Python (só biblioteca padrão) + GitHub Actions que publica os resultados de
**Baloto, Revancha e MiLoto** em JSON para o app.

| Arquivo | O que é |
|---|---|
| `scraper.py` | Busca em baloto.com, valida e grava `data/` |
| `test_scraper.py` | Testes do parser (rodam antes de publicar) |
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
