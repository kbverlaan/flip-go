# flipgo (web)

**Wat:** FlipGo's offline spel in de browser: de bergenladder (KataGo humanlike-net + b6-scheidsrechter, GNU Go), passen/opgeven/tellen, CONTINUE en de review met WALK. Eén speler, één pot tegelijk. Desktop: muis of toetsen zoals FlipGo (pijltjes, Enter, Backspace, R, P). Telefoon: tik = voorbeeldsteen, nog een keer tikken of PLAY = zet, slepen schuift de steen.
**Code:** deze map; de rekenlogica is die van FlipGo (`goban`, `gtp`, `judge`, `review`, `analyse` in de repo-root), alleen het tekenen gebeurt in `web/static/`. Zie "Targets" in de README in de root.
**Waar:** de server Basilius, stack `flipgo`, alleen via de tailnet: `http://<tailnet-IP van de server>:8080`. De naam `basilius` werkt alleen op apparaten waar Tailscale DNS aanstaat (`tailscale set --accept-dns=true`, op iOS standaard aan).
**Versie:** de image-tag `<datum>-<sha>`, onderaan het menu en in `/health`.
**Deploy-venster:** altijd (één gebruiker, geen afhankelijken); de bouw liever niet tijdens een zware job van een andere stack.

## Zuinig met de machine

- Container: `cpus: 2`, `cpu_shares: 256` (bij drukte krijgt de rest voorrang), `mem_limit: 2g`.
- KataGo: 1 thread voor de bot, 1 voor de scheidsrechter; de review na de pot loopt via dezelfde scheidsrechter.
- Na `IDLE_MINUTES` (20) zonder verkeer gaan de engines uit; de browser pollt alleen zolang de bot denkt of de review loopt. De volgende zet start ze weer.
- De bouw van KataGo draait met `nice -n 19` en 3 jobs.

## Paden op de server

- Checkout: `/srv/flipgo` (`master` van GitHub); compose: `/srv/flipgo/web/compose.yml`.
- State: `/var/lib/basilius/flipgo/conf` (stand `offline.json`, reviews), eigenaar 1000.
- Netten: `/var/lib/basilius/flipgo/nets` (`b18c384nbt-humanv0.bin.gz`, `b6c96.bin.gz`), read-only gemount.
- Geen secrets.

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
