#!/usr/bin/env bash
# Coleta loterias e chances no seu PC / celular (Termux) e publica no GitHub.
# Uso:  ./rodar_em_casa.sh            (só o que falta)
#       ./rodar_em_casa.sh historico  (também desce o histórico antigo)
set -e
cd "$(dirname "$0")"
git pull --rebase --autostash -q
python3 coletor_loterias.py || [ $? -eq 1 ]
if [ "$1" = "historico" ]; then python3 historico_loterias.py --chances || true; fi
git add data/
if git diff --cached --quiet; then echo "Nada novo."; exit 0; fi
git commit -q -m "Loterias/chances $(date -u '+%Y-%m-%d %H:%M') UTC (em casa)"
git push -q && echo "Publicado."
