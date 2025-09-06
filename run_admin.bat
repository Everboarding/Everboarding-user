@echo off
setlocal

:: Port personnalisé (changeable si besoin)
set PORT=8605

:: Fichier à lancer
set FILE=admin.py

:: Lancement Streamlit
echo 🚀 Lancement de %FILE% sur le port %PORT%...
streamlit run %FILE% --server.port %PORT%

pause
