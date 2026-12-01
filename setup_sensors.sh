#!/bin/bash
# bagueDev Community Launcher - Sensor-Sudoers Setup
# Ermöglicht sudo powermetrics ohne Passwort für CPU/GPU-Power-Daten
echo "%admin ALL=(root) NOPASSWD: /usr/bin/powermetrics" | sudo tee /etc/sudoers.d/powermetrics > /dev/null
sudo chmod 440 /etc/sudoers.d/powermetrics
echo "Fertig. sudo powermetrics funktioniert jetzt ohne Passwort."
