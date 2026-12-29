# Home-Assistant-KNX-Konfiguration aus FHEM/ETS

Enthaltene Dateien:

- `configuration.yaml` – Deine bestehende Datei, ergänzt um `knx: !include knx.yaml`
- `knx.yaml` – zentrale KNX-Include-Datei
- `knx/lights.yaml`
- `knx/covers.yaml`
- `knx/climate.yaml`
- `knx/binary_sensors.yaml`
- `knx/sensors.yaml`
- `knx/buttons.yaml`
- `knx/review_unmapped.yaml.disabled` – prüfpflichtige, nicht eingebundene Einträge
- `knx/numbers_review.yaml.disabled` – optionale Number-Entität für `EG_Buero_Soll`
- `MIGRATION_REPORT.md`
- `migration_mapping.csv`

Wichtig: Wenn die KNX-Panel-Entitäten aus `.storage/knx/config_store.json` aktiv bleiben, können Duplikate entstehen. Vor der YAML-Umstellung entweder die Panel-Entitäten löschen/deaktivieren oder die entsprechenden YAML-Einträge vorübergehend entfernen.


## Räume und Stockwerke

Dieses Paket enthält zusätzlich `ROOMS_AND_FLOORS.md`, `floors.csv`, `areas.csv`, `area_assignments.csv`, `.storage/core.floor_registry`, `.storage/core.area_registry` und `tools/apply_knx_area_assignments.py`.

Die KNX-YAML-Dateien enthalten keine `sync_state`-Einträge mehr.

Für die automatische Raumzuordnung nach dem ersten erfolgreichen HA-Start mit der KNX-YAML:

```bash
ha core stop
python3 /config/tools/apply_knx_area_assignments.py --config-dir /config
ha core start
```

## Git-Hook nach `git pull`

Auf der Home-Assistant-Instanz kann die Area-Zuordnung automatisch nach einem
erfolgreichen `git pull` vorgemerkt werden:

```bash
cd /config
./devscripts/install-git-hooks.sh
```

Das installiert `.git/hooks/post-merge` als kleinen Wrapper, der das
versionierte Script `/config/devscripts/post-merge` aufruft. Änderungen am
versionierten Script greifen dadurch ohne erneute Hook-Installation. Der Hook
stoppt Home Assistant nicht direkt im Git-Prozess, sondern schreibt
`/config/.pending_knx_area_assignment` und startet den Registry-Patch detached
im Hintergrund. Dadurch kann der Pull, auch wenn er durch Home Assistant selbst
ausgelöst wurde, sauber zurückkehren, bevor Home Assistant Core gestoppt wird.

Das Script führt den Ablauf zweiphasig aus: Home Assistant Core stoppen,
bestehende Entities patchen, Home Assistant Core starten, auf die aktualisierte
Entity-Registry warten, nochmal stoppen, erneut patchen und wieder starten.
Damit werden sowohl bereits vorhandene als auch nach dem YAML-Update neu
geschriebene Entities passenden Räumen zugeordnet.

Der Hintergrundlauf schreibt nach `/config/.knx-area-assignment.log`. Die
Startverzögerung nach dem Pull kann mit `KNX_AREA_ASSIGNMENT_DELAY_SECONDS`
angepasst werden. Zum Stoppen und Starten von Home Assistant Core nutzt das
Script zuerst `ha`; wenn das Kommando in der Hook-Umgebung nicht verfügbar ist,
fällt es auf die Supervisor-API mit `SUPERVISOR_TOKEN` zurück. Für das
Registry-Patch-Script muss in der Hook-Umgebung Python verfügbar sein; falls
Python nicht im `PATH` liegt, kann der Pfad mit `PYTHON_BIN` gesetzt werden,
zum Beispiel in `/config/.knx-area-assignment.env`:

```bash
PYTHON_BIN=/usr/bin/python3
```

Wenn Python fehlt, schreibt der Runner Diagnoseinformationen inklusive eines
kompletten Filetrees ab `/` ins Log.

In Alpine-basierten Hook-Umgebungen installiert der Runner fehlendes Python
automatisch mit `apk add --no-cache python3`. Das kann mit
`KNX_AREA_ASSIGNMENT_AUTO_INSTALL_PYTHON=0` deaktiviert werden.

Der Installer setzt außerdem `git config pull.rebase false`, damit der
`post-merge`-Hook nach einem Pull läuft, und `git config merge.autoEdit false`,
damit Git für automatische Merge-Commits keinen Editor öffnet. Der Hook plant
den CSV-Lauf nur im HA-Checkout unter `/config`. Ein Pull am Arbeitsplatz
startet keinen CSV-Lauf.

## Änderungen vom HA-Server zurück nach Git

Zur vollen und halben Stunde startet die Automation
`git_snapshot_after_ui_changes` über `shell_command.git_snapshot` das Skript
`git-snapshot.sh`. Es veröffentlicht neue, geänderte und entfernte
Konfigurationsdateien auf `origin/main` im privaten Repository
`Yazracor/Home-Assistant-Config`. Dazu gehören UI-Änderungen an Automationen,
Skripten und Szenen, YAML-Dashboards sowie Marketplace-Updates und
Deinstallationen unter `custom_components/`. Vor der nächsten lokalen
Bearbeitung daher den Stand von `origin/main` prüfen.

`tools/git_snapshot.py` legt die Konfigurationspfade fest. Ausschlüsse stehen
in `.gitignore` und werden auch für früher aufgenommene Dateien berücksichtigt.
Datenbank, Zugangsdaten, `.storage` und andere Laufzeitdaten bleiben beim
Server. In `.storage` gespeicherte UI-Einstellungen gelangen damit nicht nach
Git. Für die lokale Analyse dient `./hostpull`.

Während der CSV-Verarbeitung wartet der Snapshot bis zum nächsten Termin.
Bei vorgemerkten Änderungen, Konflikten oder auseinanderlaufenden Commits
stoppt er und die bestehende HA-Automation meldet den Fehler. Der Snapshot
führt weder Pull noch Merge oder Force-Push aus. Scheitert ein Push, merkt
sich Git den ausstehenden Snapshot in `.git/ha-snapshot.pending`. Der nächste
Lauf wiederholt nur diesen Push, wenn Server und Gegenstelle noch passen.
Der Snapshot verwendet im HA-Core-Container die bisherige Deploy-Identität
des HA-Git-Dienstes. Sie benötigt Schreibrechte auf dieses Repository.
Die SSH-Optionen gelten nur für diesen Aufruf. Das Skript verändert weder
Schlüssel noch die Liste bekannter Hosts.

Der Offline-Test `python3 -B tools/tests/test_git_snapshot.py` verwendet
ausschließlich temporäre lokale Repositories.

## Lokaler Pull von Laufzeitdaten und Datenbank-Snapshot

Das lokale Script `./hostpull` zieht die `.storage`-Dateien sowie ausgewählte
host-lokale Laufzeitpfade vom Home-Assistant-Host und erstellt zusätzlich einen
konsistenten SQLite-Snapshot der Datenbank auf dem Host:

```bash
./hostpull
```

Standardmäßig werden `.cloud/`, `.cache/`, `tts/`, `.ha_run.lock` und
`zigbee.db` zusätzlich zu `.storage/` per SSH gespiegelt. Danach wird per SSH
`sqlite3 /config/home-assistant_v2.db ".backup ..."` auf dem Host ausgeführt.
Die konsistente Backup-Datei wird anschließend lokal als
`./home-assistant_v2.db` ins Config-Verzeichnis geschrieben. Diese Dateien sind
per `.gitignore` ausgeschlossen und können von lokalen Prüf- und
Analyse-Skripten direkt verwendet werden.

Relevante Umgebungsvariablen:

```bash
HA_HOST=192.168.1.10
HA_USER=
HA_CONFIG_DIR=/config
HA_DB_PATH=/config/home-assistant_v2.db
HA_LOCAL_DB_PATH=./home-assistant_v2.db
HA_PULL_RUNTIME_PATHS=1
HA_RUNTIME_PATHS=".cloud .cache tts .ha_run.lock zigbee.db"
HA_PULL_DB_SNAPSHOT=1
HA_REMOTE_RSYNC="sudo -n rsync"
HA_REMOTE_TEST="sudo -n test"
HA_REMOTE_MKDIR="sudo -n mkdir"
HA_REMOTE_SQLITE="sudo -n sqlite3"
HA_REMOTE_RM="sudo -n rm"
```

Mit `HA_PULL_RUNTIME_PATHS=0 ./hostpull` kann der Pull der host-lokalen
Laufzeitpfade bei Bedarf übersprungen werden.

Die `HA_REMOTE_*`-Defaults nutzen `sudo -n`, weil `/config` auf dem
Home-Assistant-Host root-owned ist, während der SSH-Login als normaler Benutzer
laufen kann. Wenn der SSH-Benutzer direkt lesen darf, können die Variablen auf
die unprivilegierten Kommandos gesetzt werden, zum Beispiel
`HA_REMOTE_RSYNC=rsync`.

Mit `HA_PULL_DB_SNAPSHOT=0 ./hostpull` kann der Datenbank-Snapshot bei Bedarf
übersprungen werden.
