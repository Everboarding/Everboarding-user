@echo off
setlocal

:: Port personnalisé (modifie-le si besoin)
set PORT=8606

:: Fichier à exécuter
set FILE=user.py

:: Lancement Streamlit
echo 🚀 Lancement de %FILE% sur le port %PORT%...
streamlit run %FILE% --server.port %PORT%

pause
