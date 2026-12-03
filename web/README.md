# flipgo (web)

**Wat:** FlipGo in de browser, met dezelfde schermen als op de Flip: titel, YOUR GAMES (OGS-potten en uitdagingen), NEW GAME (daily/live zoeken, de bloemen-bots, offline), de bergenladder offline (KataGo humanlike-net + b6-scheidsrechter, GNU Go), HISTORY met ANALYSE ALL, STATS en de review (samenvatting + WALK, opgezet zoals de review van chess.com). Eén speler, één OGS-account (dat van de server). Desktop: muis of toetsen (pijltjes, Enter/spatie = A, Esc/Backspace = B, R = X, Y, S = START); de hints onderaan tonen die toetsen. Telefoon: tikken; de hints zijn woordknoppen zonder toetsnaam, op het bord tik = voorbeeldsteen, nog een keer tikken of PLAY = zet.
**Code:** deze map; de rekenlogica is die van FlipGo (`goban`, `gtp`, `judge`, `review`, `analyse` in de repo-root), alleen het tekenen gebeurt in `web/static/`. Zie "Targets" in de README in de root.
**Waar:** de server Basilius, stack `flipgo`, alleen via de tailnet: `http://<tailnet-IP van de server>:8080`. De naam `basilius` werkt alleen op apparaten waar Tailscale DNS aanstaat (`tailscale set --accept-dns=true`, op iOS standaard aan).
**Versie:** de image-tag `<datum>-<sha>`, op het titelscherm en in `/health`.
**Deploy-venster:** altijd (één gebruiker, geen afhankelijken); de bouw liever niet tijdens een zware job van een andere stack.

## Zuinig met de machine

- Container: `cpus: 2`, `cpu_shares: 256` (bij drukte krijgt de rest voorrang), `mem_limit: 2g`.
- KataGo: 1 thread voor de bot, 1 voor de scheidsrechter; de review na de pot loopt via dezelfde scheidsrechter.
- Na `IDLE_MINUTES` (20) zonder verkeer gaan de engines uit. De browser pollt `/api/state`, maar dat telt niet als activiteit: alleen acties en het bekijken van een review houden de engines warm. De volgende zet start ze weer.
- OGS: een pot wordt alleen ververst zolang de browser hem de laatste 2 minuten opvroeg (live 3 s, daily 30 s); na een eigen zet wacht één socket op de zet van de ander. Analyses van OGS-potten (ANALYSE ALL) draaien met 1 thread en stoppen zodra er offline gespeeld wordt.
- De bouw van KataGo draait met `nice -n 19` en 3 jobs.

## Paden op de server

- Checkout: `/srv/flipgo` (`master` van GitHub); compose: `/srv/flipgo/web/compose.yml`.
- State: `/var/lib/basilius/flipgo/conf` (stand `offline.json`, reviews, `ogs/`), eigenaar 1000.
- Netten: `/var/lib/basilius/flipgo/nets` (`b18c384nbt-humanv0.bin.gz`, `b6c96.bin.gz`), read-only gemount.
- Secret: het OGS-token `/var/lib/basilius/flipgo/conf/ogs/token.json` (600, eigenaar 1000). Het staat in de state-map en niet in `/etc/basilius` omdat OGS het token bij elke vernieuwing vervangt (de app moet het kunnen schrijven). Eigen login van de server; nooit het token van de Mac kopiëren, anders maakt de eerste vernieuwing het andere ongeldig. Opnieuw inloggen: lokaal `python -c "import ogs; ogs.login()"` met `HOME` naar een lege map, en het bestand daarna hierheen zetten.

## Bijwerken

Een push naar `master` verandert hier niets: Basilius draait pas een nieuwe versie na deze stappen.

```bash
cd /srv/flipgo && git pull --ff-only
TAG=$(date -u +%Y%m%d)-$(git rev-parse --short HEAD)
docker build -q -f web/Dockerfile --build-arg VERSION=$TAG -t basilius/flipgo:$TAG .
/srv/basilius/ops/deploy.sh flipgo $TAG
```

`ops/build.sh` werkt hier niet (die bouwt uit `<stack>/src`; dit image heeft de modules uit de repo-root nodig). Rollback = de vorige tag aan `deploy.sh` geven; welke tag draait staat in `docker inspect` en `/var/lib/basilius/ops/deploy.log`.

## Lokaal

```bash
python web/server.py        # http://localhost:8080, met engines/ naast de code zoals FlipGo op de Mac
```

Let op: lokaal schrijft hij in `conf/` naast de code (`offline.json`, reviews): dezelfde stand als `python main.py` in deze checkout.
