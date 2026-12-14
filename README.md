# bagueDev Community Launcher for macOS ARM

<div align="center">

<img src="screenshots/icon.png" alt="App-Icon: Lama auf einem Apple-Silicon-Chip, by bagueDev" width="160">

![macOS ARM](https://img.shields.io/badge/macOS-Apple_Silicon_M1–M6-silver?style=flat-square&logo=apple&logoColor=white)
![LLAMA.cpp](https://img.shields.io/badge/LLAMA.cpp-Metal-orange?style=flat-square)
![Python](https://img.shields.io/badge/Python-3.10+-blue?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-green?style=flat-square)
![v2.4.0-arm](https://img.shields.io/badge/Version-2.4.0--arm-green?style=flat-square)

**Web-Launcher für llama.cpp auf Apple Silicon – nie wieder 30 Flags von Hand tippen**

</div>

<p align="center"><img src="screenshots/launcher.png" alt="bagueDev Community Launcher: aufklappbare Abschnitte mit Zusammenfassung und Speicher-Prognose" width="720"></p>

---

## Worum geht's?

Eine einzige Python-Datei, nur Standardbibliothek, keine Installation. Sie startet `llama-server` mit Metal-Beschleunigung über eine Weboberfläche im Browser und bringt einen eigenen Chat mit Token-Monitor und Sensoren mit.

Dieser Launcher ist der Apple-Silicon-Port des [Vega56/64 LLAMA.CPP Launchers](https://github.com/bagueDev/Vega56-64-MacOs-LLAMA.CPP-Launcher) (macOS Intel + AMD-eGPU). Alle Funktionen von dort sind übernommen, der Hardware-Teil ist für Metal und Unified Memory neu geschrieben.

## Features

- **Modelle per Klick starten:** alle `.gguf` aus beliebig vielen Ordnern, Ordner-Browser inklusive
- **Metal automatisch:** erkennt die GPU über `llama-server --list-devices` und zeigt, wie viel Unified Memory sie nutzen darf
- **Speicher-Prognose vor dem Laden:** ein Trockenlauf mit `llama-fit-params` aus dem gewählten Build rechnet Modell, Kontext, KV-Cache und Rechenpuffer aus, ohne die Gewichte zu laden. Ergebnis als Ampel: passt / knapp / passt nicht
- **Mehrere llama.cpp-Builds:** Release-Ordner (`llama-b12032`, `llama-b11476`, …) nebeneinander werden automatisch gefunden und sind im Launcher wählbar
- **Chat-Vorlage aus dem GGUF:** die passende Fix-Vorlage (Qwen, Gemma, GPT-OSS) wird über `general.architecture` vorausgewählt, auch bei Finetunes mit anderem Namen. Die Sampling-Empfehlung des Herstellers wird angezeigt
- **Speculative Decoding:** MTP, Draft-Modell, N-Gram; MTP-Köpfe (`mtp-*.gguf`) werden zum Modell passend gefunden
- **Router-Modus:** mehrere Modelle über einen Server, `modelfile.ini` wird automatisch erzeugt
- **Eigener Chat:** Streaming, Stopp-Knopf, Token-Monitor, Markdown-Export, Sprachausgabe mit macOS-Stimmen (`say`, offline)
- **Sensoren im Chat:** CPU- und GPU-Last, CPU-/GPU-/Gesamtleistung in Watt, Thermal-Status, GPU-Takt, GPU-Speicher, RAM und Speicher des Modells
- **Übersichtlich:** alle Einstellungen in aufklappbaren Abschnitten mit Zusammenfassung im Kopf; Start, Stopp, Chat und die Prognose-Ampel bleiben in einer Leiste unten immer sichtbar
- **Tools per MCP:** Haken „MCP Proxy“ startet `llama-server` mit `--webui-mcp-proxy`; passt zum [V.I.N.C.E.N.T. MCP Server](#tools-per-mcp-vincent) mit 50+ Tools
- **RPC-Helfer:** dieser Mac stellt GPU und Speicher einem Hauptrechner im Netz bereit (`ggml-rpc-server`), mit Start/Stopp, Verbindungsanzeige und Sensoren im Launcher
- **LAN-Zugriff:** `llama-server` lauscht standardmäßig auf `0.0.0.0`, die llama.cpp-WebUI ist so z. B. vom iPad erreichbar

## Quick Start

### 1. Voraussetzungen

- Mac mit Apple Silicon (M1 bis M6)
- Python 3.10 oder neuer (`python3 --version`)
- llama.cpp für macOS arm64

### 2. llama.cpp holen

Am einfachsten das fertige Release-Archiv `llama-bXXXXX-bin-macos-arm64` von [github.com/ggml-org/llama.cpp/releases](https://github.com/ggml-org/llama.cpp/releases) laden und entpacken, z. B. nach `~/Downloads/llama_global/llama-b12032/`.

Aus dem Browser geladene Programme blockiert macOS beim ersten Start. Einmal freigeben:

```bash
xattr -dr com.apple.quarantine ~/Downloads/llama_global/llama-b12032
```

`llama-fit-params` liegt im Archiv neben `llama-server` und wird für die Speicher-Prognose gebraucht.

### 3. Launcher holen und einrichten

```bash
git clone https://github.com/bagueDev/AppleSilicon-MacOs-LLAMA.CPP-Launcher.git
cd AppleSilicon-MacOs-LLAMA.CPP-Launcher
cp config.example.json config.json    # Pfade anpassen, siehe unten
./setup_sensors.sh                    # optional: Leistungswerte ohne Passwort
```

### 4. Starten

```bash
python3 bagueDEV_Launcher.py
```

Der Browser öffnet sich auf **http://localhost:9999**. Modell wählen, „▶ Starten“, dann „Chat →“.

Läuft der Server, zeigt die Leiste unten grün „Laeuft“ mit Port und Modell, daneben die Speicher-Prognose. „Chat →“ öffnet den eigenen Chat des Launchers, „🦙 Llama“ die WebUI von llama.cpp. Unter „Log“ steht die letzte Zeile von `llama-server`.

<p align="center"><img src="screenshots/running.png" alt="Aktionsleiste nach dem Start: Status Laeuft, Speicher-Prognose, Knöpfe Starten, Stoppen, Chat und Llama" width="720"></p>

„Chat →“ öffnet den Chat: Antworten kommen gestreamt, rechts sitzen Token-Monitor, Sensoren, System-Prompt und die Verbindungsdaten für Continue.dev. Unten gibt es Export als Markdown und Sprachausgabe mit macOS-Stimmen.

<p align="center"><img src="screenshots/chat.png" alt="bagueDev Chat mit gestreamter Antwort, Token-Monitor und Sensoren in der Seitenleiste" width="900"></p>

## Als Mac-App

Statt im Terminal und Browser läuft der Launcher auch als **bagueDev Launcher.app** mit eigenem Fenster. Python und llama.cpp stecken in der App, installiert werden muss nichts.

**Selbst bauen** (auf einem Apple-Silicon-Mac mit Command Line Tools, `xcode-select --install`):

```bash
./app/build_app.sh
```

Das Skript lädt ein eigenständiges Python ([python-build-standalone](https://github.com/astral-sh/python-build-standalone)) und llama.cpp, prüft beide per SHA-256 und legt App und `.dmg` in `dist/` ab.

**Erster Start:** Die App ist nur ad hoc signiert (kein Apple-Entwicklerkonto). Eine heruntergeladene Fassung blockiert macOS deshalb beim ersten Öffnen. Freigeben unter **Systemeinstellungen → Datenschutz & Sicherheit → „Dennoch öffnen“**.

**Was die App anders macht:**

- **Fenster schließen oder Cmd+Q beendet alles**, auch `llama-server` und den RPC-Helfer. Läuft noch etwas, fragt sie vorher nach.
- **Kein Ruhezustand**, solange Modell oder Helfer laufen (ein zugeklapptes MacBook schläft trotzdem).
- **„Durchsuchen“** öffnet den Ordner-Dialog von macOS, hinzugefügte Modellordner bleiben gespeichert.
- Einstellungen und Log liegen in `~/Library/Application Support/bagueDev Launcher/`.
- **Andere llama.cpp-Versionen testen:** Release-Ordner nach `builds/` in diesem Verzeichnis legen (Menü „llama.cpp-Builds-Ordner öffnen“), dann den Launcher neu laden (Cmd+R). Blockiert macOS einen selbst geladenen Build: `xattr -dr com.apple.quarantine <Ordner>` (nur bei Dateien aus vertrauenswürdiger Quelle).

## Konfiguration (`config.json`)

| Schlüssel | Bedeutung | Standard |
|---|---|---|
| `llama_server` | Pfad zu `llama-server` | `~/llama.cpp/build/bin/llama-server` |
| `llama_builds` | optional: mehrere Builds `{"Name": "/pfad/llama-server"}` – ersetzt die automatische Suche | – |
| `models_dir` | Modellordner, Text oder Liste | `~/AI_Models` |
| `server_host` | Adresse von `llama-server` | `0.0.0.0` |
| `launcher_port` | Port der Weboberfläche | `9999` |
| `server_port` | Port von `llama-server` | `8080` |

Ohne `config.json` legt der Launcher beim ersten Start eine an. Ordner, die du in der Oberfläche hinzufügst, gelten nur bis zum Neustart.

> ⚠️ **`0.0.0.0` heißt: jedes Gerät im Netzwerk erreicht `llama-server` – ohne Passwort.** Nur in vertrauenswürdigen Netzen nutzen, sonst `"server_host": "127.0.0.1"` setzen. Der Launcher selbst (Port 9999) ist immer nur lokal erreichbar.

## Apple Silicon: was anders ist

### Unified Memory und Metal-Limit

CPU und GPU teilen sich denselben Arbeitsspeicher. macOS erlaubt der GPU davon nur einen Teil (`recommendedMaxWorkingSetSize`, auf einem M4 mit 16 GB rund 11,8 GB). Die Speicher-Prognose prüft deshalb zwei Grenzen:

- **GPU-Anteil** gegen das Metal-Limit
- **Gesamtbedarf** (GPU + CPU) gegen den Arbeitsspeicher

Wie viel das bei dir ist, zeigt der Launcher gleich oben im Abschnitt „GPU“, zusammen mit den Performance- und Effizienzkernen der CPU:

<p align="center"><img src="screenshots/gpu.png" alt="GPU-Abschnitt: Apple M4, Metal, GPU darf 11,8 GB von 16 GB Unified Memory nutzen, 4 P- und 6 E-Kerne, Sensoren aktiv" width="720"></p>

„✕ Passt nicht“ kommt nur, wenn das Metal-Limit oder der physische RAM (abzüglich 3 GB für macOS) überschritten wird. Reicht nur der *gerade freie* RAM nicht, steht dort „⚠ Knapp“: macOS komprimiert dann andere Apps oder lagert sie aus. Das funktioniert, kann aber bremsen. Ein laufendes Modell wird eingerechnet, weil es beim Start eines neuen beendet wird.

Das Metal-Limit lässt sich bis zum nächsten Neustart anheben (auf eigenes Risiko, macOS braucht selbst Speicher):

```bash
sudo sysctl iogpu.wired_limit_mb=13312   # Beispiel für 16 GB
```

### CPU-MoE

Bei MoE-Modellen kann der Launcher Experten-Gewichte auf der CPU rechnen lassen (`--n-cpu-moe`). Auf Apple Silicon spart das keinen Speicher, weil alles im selben RAM liegt. Es hilft nur, wenn das Metal-Limit überschritten wird, und ist deshalb standardmäßig aus.

### Threads

Standard sind die Performance-Kerne (M4: 4 P + 6 E), wie llama.cpp es selbst macht. Effizienz-Kerne bremsen die gemeinsam rechnenden Threads aus. Bei vollem Metal-Offload spielt die Thread-Zahl kaum eine Rolle.

### Flash Attention

Standard `auto`. Auf Metal ist Flash Attention schnell und spart Speicher. Wird es abgeschaltet, setzt der Launcher einen quantisierten Cache V auf `f16`, weil llama.cpp das sonst ablehnt.

## Sensoren

<table align="center"><tr>
<td align="center"><img src="screenshots/chat-tokens.png" alt="Token-Monitor im Chat: Tokens pro Sekunde, Prompt, Antwort, Zeit und Kontext-Auslastung" width="340"><br><sub>Token-Monitor</sub></td>
<td align="center"><img src="screenshots/chat-sensoren.png" alt="Sensoren im Chat: CPU- und GPU-Last, Leistung in Watt, Thermal, GPU-Speicher, GPU-Takt und RAM" width="340"><br><sub>Sensoren</sub></td>
</tr></table>

Beides steht in der Seitenleiste des Chats und lässt sich aufklappen. Zugeklappt zeigt der Kopf die wichtigsten Werte.

| Wert | Quelle | sudo nötig? |
|---|---|---|
| CPU-Last, RAM, RAM des Modells | `vm_stat`, `ps`, Load Average | nein |
| Netzwerk ↓ / ↑ (MB/s) | `netstat -ib` der Standard-Schnittstelle | nein |
| GPU-Last, GPU-Speicher | `ioreg` (AGX-Beschleuniger) | nein |
| CPU-/GPU-/Gesamtleistung, Thermal, GPU-Takt | `powermetrics` | ja |

`./setup_sensors.sh` legt einmalig `/etc/sudoers.d/powermetrics` an. Damit darf `powermetrics` ohne Passwort laufen, und nur dieses Programm. Ohne die Freigabe zeigt der Chat bei diesen Werten `--` und der Launcher einen Hinweis.

## RPC-Helfer

Mit llama.cpp-RPC kann ein Modell auf mehrere Rechner im Netz verteilt werden. Dieser Mac kann dabei **Helfer** sein: Er stellt seine Metal-GPU und seinen Speicher bereit, das Modell selbst liegt nur auf dem **Hauptrechner**.

Im Launcher gibt es dafür den aufklappbaren Abschnitt **„RPC-Helfer“**:

<p align="center"><img src="screenshots/rpc-helfer.png" alt="Abschnitt RPC-Helfer: Port, Erreichbarkeit, Start und Stopp, Befehl für den Hauptrechner, Sensoren und Netzwerkgeschwindigkeit" width="720"></p>

1. Build wählen (unter „Basis“). `ggml-rpc-server` liegt im Release-Archiv neben `llama-server`.
2. Port (Standard `50052`) und „im LAN“ einstellen, **„▶ Helfer starten“**.
3. Der Launcher zeigt die Adresse, ob sich ein Hauptrechner verbunden hat, und den fertigen Teil für dessen Befehl. Dazu GPU-Last, Leistung, Thermal, GPU-Takt und RAM des Helfers sowie die **Netzwerkgeschwindigkeit** (Netz ↓ / ↑ in MB/s): Man sieht, wie schnell Modellteile ankommen. Gemessen wird die ganze Schnittstelle, nicht nur der RPC-Verkehr.
4. Auf dem Hauptrechner:

```bash
llama-server -m MODELL.gguf -ngl 99 --rpc 192.168.x.y:50052
```

Gut zu wissen:

- **Entweder oder:** Solange der Helfer läuft, lässt sich hier kein eigener Server starten, und umgekehrt. Beide teilen sich GPU und Speicher.
- **Gleicher Build überall:** Hauptrechner und Helfer brauchen denselben llama.cpp-Build (RPC-Protokoll-Version).
- **Cache (`-c`):** Der Helfer merkt sich seine Modellteile. Beim nächsten Start müssen sie nicht erneut übers Netz.
- **Keine Sicherheit:** Der RPC-Server hat weder Passwort noch Verschlüsselung. Nur im vertrauenswürdigen Heimnetz verwenden.
- Der Token-Monitor bleibt auf dem Helfer leer, die Token-Zahlen entstehen auf dem Hauptrechner.
- Den Standard-Port ändert `"rpc_port"` in der `config.json`.

## Chat-Vorlagen

| Vorlage | Für | Datei |
|---|---|---|
| Default | Vorlage aus dem GGUF (`--jinja`) | – |
| Qwen CLI FIX | Qwen 3.x | `qwen_fixed.jinja` |
| Gemma CLI FIX | Gemma 4 und Finetunes | `gemma_fixed.jinja` |
| GPT-OSS FIX | gpt-oss | `gptoss_fixed.jinja` |

Bei Gemma (erkannt über die Architektur im GGUF) setzt der Launcher den KV-Cache auf `f16`, weil `q4_0`/`q8_0` dort unbrauchbare Antworten liefern.

## Tools per MCP: V.I.N.C.E.N.T.

Der Launcher selbst bringt keine Tools mit. Wer dem Modell Werkzeuge geben will (Dateien, Web-Suche, Shell, Browser, …), nimmt dazu den **V.I.N.C.E.N.T. MCP Server**, ein eigenes Projekt mit 50+ Tools:

👉 [github.com/bagueDev/V.I.N.CENT](https://github.com/bagueDev/V.I.N.CENT)

So hängt beides zusammen:

1. V.I.N.C.E.N.T. nach der Anleitung dort installieren und starten. Er läuft auf `http://127.0.0.1:8000/mcp`.
2. Im Launcher den Haken **MCP Proxy** setzen. `llama-server` startet dann mit `--webui-mcp-proxy`.
3. In der llama.cpp-WebUI (`http://localhost:8080`) den MCP-Server mit dieser Adresse eintragen und dabei **„Use llama-server proxy“** einschalten.

Solange MCP Proxy aktiv ist, ist `llama-server` **nur auf diesem Rechner** erreichbar, nicht im Netzwerk (iPad, anderer PC). Ohne diese Einschränkung startet llama.cpp mit dem Proxy nicht.

V.I.N.C.E.N.T. ist optional. Der Launcher läuft auch ohne ihn und bleibt bei „nur Standardbibliothek“. Die Abhängigkeiten (`pip install -r requirements.txt`) braucht nur der MCP-Server.

## Troubleshooting

**„llama-server nicht gefunden“** – Pfad in `config.json` prüfen. Startet er nicht: `xattr -dr com.apple.quarantine <ordner>` (siehe oben).

**Prognose: „llama-fit-params fehlt in diesem Build“** – `llama-fit-params` muss im selben Ordner wie `llama-server` liegen. Im Release-Archiv ist es enthalten.

**Keine Watt- und Thermal-Werte** – `./setup_sensors.sh` ausführen.

**„⚠ Knapp“ obwohl das Modell läuft** – Das ist kein Fehler: Es reicht, aber andere Apps müssen dafür Platz machen. Browser-Tabs oder andere Programme schließen hilft.

**Chat meldet „Kein Server auf Port 8080“** – Status im Launcher prüfen und im Abschnitt „Log“ nachsehen. Er klappt bei Fehlern automatisch auf.

## Unterschiede zur Vega-Edition

- Metal statt Vulkan/MoltenVK; kein eGPU-Teil, kein VegaPPT
- Sensoren aus `ioreg` und `powermetrics` statt AMD-Treiberwerten
- Speicher-Prognose rechnet mit Unified Memory
- Flash Attention `auto` statt `aus`, CPU-MoE standardmäßig aus, Threads auf P-Kernen
- `llama-server` auf `0.0.0.0` statt `127.0.0.1`
- Kein Kokoro-TTS, nur macOS-Stimmen
- Aufklappbare Abschnitte und feste Aktionsleiste in der Oberfläche

## Lizenz

MIT – siehe [LICENSE](LICENSE).

---

Entwickelt von **bagueDev** · [GitHub](https://github.com/bagueDev) · [YouTube](https://youtube.com/@bagueDev)
