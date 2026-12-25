@echo off
rem Coleta loterias e chances no PC (Windows) e publica no GitHub.
rem Uso:  rodar_em_casa.bat            (so o que falta)
rem       rodar_em_casa.bat historico  (tambem desce o historico antigo)
cd /d "%~dp0"
git pull --rebase --autostash -q
python coletor_loterias.py
if "%1"=="historico" python historico_loterias.py --chances
git add data/
git diff --cached --quiet && (echo Nada novo. & goto :eof)
git commit -q -m "Loterias/chances (em casa)"
git push -q && echo Publicado.
