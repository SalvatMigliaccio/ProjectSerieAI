# COMANDI

Riferimento operativo. **Questo file e' l'unica fonte di verita' sui comandi**:
`CLAUDE.md` spiega il *perche'* delle scelte e rimanda qui per il *come*. Se un
comando cambia, si aggiorna qui e basta — elenchi duplicati divergono.

Ambiente: **Windows con PowerShell**, virtualenv in `.venv`.
I comandi sotto presuppongono `.\.venv\Scripts\python.exe` come interprete;
dove si legge `python`, usa quello.

Tempi misurati sulla macchina di sviluppo (i7-13620H, 10 core) con Serie A,
13 stagioni, 4580 partite.

---

## 0. Come si invocano i comandi

Dopo `pip install -e ".[dev]"` il comando `goalmodel` e' sulla PATH e funziona
**da qualsiasi directory**, identico su Linux e su Windows:

```bash
goalmodel --help              # l'elenco dei comandi
goalmodel <comando> --help    # le opzioni di uno
```

Ogni comando resta raggiungibile anche come modulo, che e' la forma da usare
per gli esperimenti (non sono comandi di produzione e non stanno nel CLI):

```bash
python -m goalmodel.prediction.predict_round        # = goalmodel predict-round
python -m goalmodel.experiments.predici_gbm         # solo cosi'
```

Ambiente, una volta sola:

```bash
pip install -r requirements.lock      # l'ambiente esatto, riproducibile
pip install -e ".[dev]" --no-deps     # il pacchetto in modalita' sviluppo

# Senza il lock, gli extra vanno chiesti: dal 25 settembre 2026 le dipendenze
# di base sono solo quelle di `import goalmodel`. `pip install -e ".[all]"` fa
# quello che faceva `pip install -e .`.
```

Per aggiornare il lock dopo una modifica a `pyproject.toml`, con uv 0.13.12
(la versione usata dal controllo CI):

```bash
uv pip compile pyproject.toml --universal --extra all --extra dev -o requirements.lock
```

Il file esistente conserva le versioni gia' bloccate quando sono compatibili;
per aggiornarle intenzionalmente si usa `--upgrade`.

**Installare dal lock e non da `pyproject.toml`**: il progetto verifica alcune
uscite bit a bit, e una versione diversa di LightGBM o scipy fa fallire quei
test senza che il codice sia cambiato.

---


## 1. I due comandi della giornata

L'unita' di lavoro e' la **giornata di campionato**, non la settimana. Ogni
giornata ha uno stato, e i due comandi la fanno avanzare:

```
futura   -> aperta   -> predetta      -> giocata -> chiusa
           (quote)     predict_round             close_round
```

| stato | vuol dire |
|---|---|
| `futura` | nessuna quota disponibile |
| `aperta` | quote presenti, partite non ancora giocate |
| `predetta` | previsioni registrate (`predetta in parte` se non tutte) |
| `giocata` | tutti i risultati disponibili |
| `chiusa` | risultati agganciati, errore calcolato, giornata archiviata |

```bash
goalmodel predict-round     # da aperta a predetta
goalmodel close-round       # da giocata a chiusa
goalmodel rounds --status   # dove sta ogni giornata della stagione
```

Nessuno dei due chiede quale giornata: la deducono da quote, registro e
risultati. **Si lanciano quando si vuole e quante volte si vuole.** Se non c'e'
niente da fare escono con codice **0** e un messaggio che nomina la giornata e
il suo stato. Entrambi finiscono con due righe, `FATTO` e `IN SOSPESO`.

**Opzioni comuni a tutti e due**

```bash
--round N        forza una giornata invece di dedurla
--dry-run        tutto tranne la scrittura (registro o archivio)
--skip-ingest    riusa i dati gia' scaricati, non tocca la rete
--verbose        log completi dei moduli chiamati
```

`goalmodel predict-round` accetta anche `--no-open`, per non aprire il
report nel browser. Entrambi accettano `--senza-m5`, che salta il passo M5.

Dal 27 novembre 2026 `predict-round` scarica anche gli **assenti del turno**
da WhoScored, per la pagina partita della dashboard: DOPO aver scritto il
registro, in un processo a parte, mai fatale (serve Chrome, qualche minuto).
`--senza-assenti` lo salta; `--skip-ingest` e `--dry-run` non lo lanciano.
Le liste di domenica e lunedi' il venerdi' sono spesso ancora vuote: per
aggiornarle basta rilanciare `goalmodel ingest --stage missing_turno`.

Sempre dopo il registro, e sempre non fatale, `predict-round` lancia anche
`goalmodel statistiche`: tiri, tiri in porta e angoli attesi (modello STAT1,
`models/statistiche.py`) per le partite in arrivo con quote, in
`processed/previsioni_statistiche`. La prima previsione di una partita resta,
i rilanci non la sostituiscono. NON e' il track record. La pagina partita la
mostra solo per le statistiche in `statistiche.VALIDATE`, cioe' quelle che
hanno battuto le medie nel walk-forward:

```bash
goalmodel statistiche --dry-run                  # stampa senza scrivere
python -m goalmodel.experiments.statistiche_wf   # la misura, ~40 min
```

Il modello AI ha un track record ufficiale accanto a M1 (dal 27/11/2026; e' M4 libero dal mercato): `predict-round`
lancia `goalmodel ai` subito dopo il registro di M1. Il test pre-registrato
del blocco giocatori gira invece a ridosso del fischio, con un'attivita' sua:

```bash
goalmodel ai --matchday 14            # modello AI (M4 libero, senza quote) nel registro; lo fa predict-round
goalmodel giorno-partita              # assenti freschi + M5 con le assenze, in parallelo
goalmodel giorno-partita --dry-run    # stampa senza scrivere
```

`giorno-partita` lo lancia l'attivita' "AI_Naples giorno_partita"
(`backend\scripts\giorno_partita.cmd`), ogni giorno dalle 9 ogni 2 ore per 13
ore, con un limite di un'ora per passata. Senza partite nelle 12 ore
successive esce subito. Serve Chrome. Chiede a WhoScored SOLO le partite delle
prossime 12 ore e interrompe lo scaricamento dopo 20 minuti: richieste piu'
larghe ogni due ore fanno scattare un captcha che tiene appeso tutto per ore
(successo dal 28 al 30 novembre 2026).

```bash
goalmodel ingest --stage missing_turno --finestra-ore 12   # quello che lancia giorno-partita
```

**Un comando per fase aggiorna tutto quello che la dashboard mostra** (dal 27
ottobre 2026): registro, report, marcatori e M5. Resta fuori solo il deploy
(`vercel deploy --prod`, vedi `DEPLOY.md`): senza, il sito pubblico continua a
mostrare la fotografia precedente.

### `predict_round` — da aperta a predetta

```bash
goalmodel predict-round
```

1. `ingest`: `matches`, `understat`, `shots`, `schedule`, `fixtures` (non
   fatali). `shots` solo per la Serie A e la stagione in corso: sono i
   marcatori della dashboard
2. `normalize --build`, `features.form`, `features.market` (fatali)
3. trova la prima giornata con partite **predicibili adesso**: con le quote,
   non gia' in registro, e con il calcio d'inizio ancora davanti
4. riaddestra il modello su tutto lo storico e predice tutte le sue partite
5. scrive nel registro saltando le gia' presenti e genera il report
6. **M5** sulla stessa giornata (`predici_gbm --matchday N`), in un processo
   separato e mai fatale: se il GBM non si addestra il registro e' gia'
   scritto, e il riepilogo lo dice. E' il passo lento (cinque semi). Non gira
   in `--dry-run`, perche' scrive `experiments/output/previsioni_m5_*.csv`
7. apre il report

**Giornata coperta a meta'.** Lo snapshot quote e' una finestra sul turno
imminente: puo' contenerne sei su dieci. Si registrano le sei e si dice quali
restano scoperte; al lancio dopo si completano le mancanti senza duplicare
niente. La giornata resta `predetta in parte` finche' non sono coperte tutte.

**Nota informativa, non un vincolo del codice** (nessun giorno della settimana
compare da nessuna parte): football-data pubblica le quote il **venerdi' entro
le 17:00 UK** per il weekend e il **martedi' entro le 13:00** per gli
infrasettimanali. Prima di quei momenti la giornata risultera' ancora `futura`,
e il comando lo dira'.

### `close_round` — da giocata a chiusa

```bash
goalmodel close-round
```

1. `ingest`: `matches`, `understat`, `shots` (non fatali). Girano prima di
   tutto il resto, quindi i marcatori si aggiornano anche quando non c'e'
   nessuna giornata da chiudere
2. `normalize --build` e feature (fatali — senza, i risultati appena scaricati
   non arrivano a `matches_master` e l'aggancio non trova niente)
3. trova la prima giornata predetta e **interamente** giocata
4. aggancia i risultati e archivia in
   `track_record/rounds/round_<stagione>_<NN>.csv`, con previsione, risultato
   ed errore per singola partita
5. rifa' `track_record/rounds/riepilogo.csv` e rigenera il report
6. stampa M5 contro M1 sulla giornata chiusa (`predici_gbm --verifica`), solo
   lettura, non fatale. La dashboard ricalcola comunque da sola le statistiche
   di M5: questo serve a chi legge il log

**I tiri della stagione in corso si riscaricano sempre.** Fino al 27 ottobre
2026 lo stage `shots` saltava ogni coppia (lega, stagione) gia' nel file, anche
quella in corso: i marcatori restavano fermi al primo download, e rilanciarlo
non cambiava niente senza dirlo. Le stagioni concluse restano saltate.

**Una giornata incompleta non si chiude**, nemmeno con `--round` esplicito: se
manca un solo risultato resta aperta e si riprova al lancio dopo. Archiviare un
RPS calcolato su nove partite su dieci lo renderebbe non piu' correggibile,
perche' la giornata risulterebbe gia' chiusa.

**Una giornata gia' chiusa non si riscrive.** Lo stato "chiusa" *e'*
l'esistenza del file: per rifarla, cancella il CSV e rilancia.

### `rounds --status` — dove sta ogni giornata

```bash
goalmodel rounds --status
goalmodel rounds --status --season 2526
```

Una riga per giornata: date, partite, quote, previsioni, risultati, stato e RPS
se chiusa. `>` marca la giornata che `predict_round` predirebbe adesso, `*`
quella che `close_round` chiuderebbe.

### `weekly` non esiste piu'

`python -m goalmodel.prediction.weekly` stampa i due comandi nuovi ed esce con codice 2. Faceva
due cose con precondizioni opposte — predire vuole le quote e nessun risultato,
chiudere vuole tutti i risultati — quindi una delle due era sempre fuori tempo.

### Il report su file

Entrambi i comandi scrivono un report HTML, e lo si puo' rigenerare da solo:

```bash
goalmodel report               # rigenera track_record/report.html
goalmodel report --open        # lo rigenera e lo apre nel browser
goalmodel report --no-diverge  # salta la sezione 3, che addestra M4
```

```
track_record/report.html                        percorso fisso, da tenere aperto
data/processed/reports/giornata_2627_03.html    archivio, una per giornata
```

Aprilo con un doppio clic. Cinque sezioni, in quest'ordine:

1. **la giornata in arrivo** — 1/X/2, gol attesi, over 2.5, gol-gol, le
   selezioni piu' probabili con la **quota equa** accanto, e la squadra seguita
   in evidenza con i primi cinque punteggi esatti;
2. **cosa e' cambiato** — i gol attesi di ogni squadra contro quelli
   dell'ultima previsione che la riguardava. Un lambda isolato non e'
   leggibile, un lambda che si e' mosso si';
3. **dove il modello diverge dal mercato** — M4 senza quote contro M1. E'
   **diagnostica, non un segnale di scommessa**: il test set ha stabilito che
   nessun modello statistico batte le quote, quindi uno scarto grande e'
   un'anomalia da capire, non un'occasione;
4. **track record** — RPS cumulativo delle previsioni vere nel tempo con la
   linea del backtest a 0.1881, curva di calibrazione, e quante previsioni
   servono ancora perche' il confronto significhi qualcosa;
5. **stato del sistema** — data dello snapshot quote, partite scoperte,
   avvisi. Se qualcosa non ha funzionato si vede qui, non solo nel log.

Si adatta al tema chiaro/scuro del browser e non dipende da niente di esterno:
CSS dentro il file, grafici in SVG generato, nessun CDN.

`goalmodel report` **non tocca mai il registro**: le previsioni si scrivono
una volta sola, da `goalmodel predict-round`, prima del calcio d'inizio. Il
report lo dichiara in fondo, cosi' un file rigenerato non si confonde con quello
del comando vero.

Il report e' una **vista**: il dato e' `predictions_log.csv`. Rigenerarlo non
cambia nulla, cancellarlo nemmeno. Per questo `report.html` sta in
`track_record/` ma **non** e' versionato.

### Se serve fare i passi a mano

```bash
goalmodel ingest --stage matches      # risultati appena giocati
goalmodel ingest --stage understat
goalmodel ingest --stage schedule
goalmodel ingest --stage fixtures     # quote del turno imminente
goalmodel ingest --stage cups         # calendario Champions/Europa/Conference
goalmodel ingest --stage missing      # infortunati WhoScored: LENTO, ~11s/partita, browser
goalmodel ingest --stage missing_turno # assenti delle partite dei prossimi 8 giorni: snapshot per la pagina partita, riscritto a ogni lancio
goalmodel ingest --stage player_stats # minuti e gol per giocatore: LENTO, ~13s/partita
goalmodel normalize --build
goalmodel features-form
goalmodel features-market
goalmodel predict --next          # SCRIVE nel registro
goalmodel backtest
```

**`predict` e' l'unico passaggio non recuperabile.** Verifica con un assert che
il timestamp UTC preceda il calcio d'inizio: se il registro non viene scritto
in tempo, quella giornata e' persa per sempre ai fini del track record.
Ricostruirla dopo con `--as-of` finisce in un file separato che **non** e' un
track record.

---

## 2. Primo avvio, da zero

```bash
# Lo stesso ambiente descritto sopra: il lock decide le versioni, il pacchetto
# entra senza risolverle di nuovo. `[all]` perche' l'ingestion vive nell'extra
# `ingest` e i modelli in `ml`, e il primo avvio ha bisogno di entrambi.
python -m pip install -r requirements.lock
python -m pip install -e ".[all]" --no-deps

goalmodel ingest --stage matches
goalmodel ingest --stage understat
goalmodel ingest --stage schedule
goalmodel ingest --stage fixtures

goalmodel normalize --report --apply   # costruisce team_name_map.json
goalmodel normalize --build

goalmodel features-form
goalmodel features-market

goalmodel evaluate                     # ~10 minuti, riproduce la tabella
```

Gli stage lenti (`lineups`, `player_stats`, `missing`) non servono a niente di
quanto e' stato costruito finora: saltali.

---

## 3. Ingestion

| comando | tempo | scrive |
|---|---|---|
| `goalmodel ingest --stage matches` | ~10s | `data/raw/matches.parquet` |
| `goalmodel ingest --stage understat` | ~2 min | `understat_schedule`, `understat_team_match` |
| `goalmodel ingest --stage fixtures` | ~5s | `data/raw/fixtures_odds.parquet` |
| `goalmodel ingest --stage schedule` | ~5 min | `data/raw/fbref_schedule.parquet` |
| `goalmodel ingest --stage elo` | ~1 min | `clubelo_history` — opzionale, servizio spesso giu' |

Quando football-data e' irraggiungibile (risponde 503 su tutto il dominio piu'
spesso di quanto dovrebbe), scarica `fixtures.csv` dal browser e poi:

```bash
goalmodel ingest --stage fixtures --fixtures-file C:\percorso\fixtures.csv
```

**Stage lenti**, ore, rate-limited, interrompibili grazie alla cache:

```bash
goalmodel ingest --stage lineups
goalmodel ingest --stage player_stats
goalmodel ingest --stage missing        # richiede Chrome/Chromium
```

---

## 4. Normalizzazione

```bash
goalmodel normalize --report           # diagnosi dei nomi squadra
goalmodel normalize --report --apply   # scrive la mappa automatica
goalmodel normalize --build            # costruisce matches_master.parquet
```

`--build` fallisce se il join scende sotto la soglia: e' voluto, significa che
mancano voci in `backend/manual/team_name_map.json`.

---

## 5. Feature

```bash
goalmodel features-form                # medie mobili leakage-safe
goalmodel features-market              # de-vigging Shin + proporzionale
goalmodel features-market --coverage   # copertura quote, book per stagione
goalmodel features-context             # blocco A: riposo, congestione, derby
goalmodel features-players             # blocco B: peso delle assenze
```

`--coverage` va rilanciato dopo ogni ingestion: i bookmaker spariscono senza
preavviso (Pinnacle si e' spento nel 2025/26 a meta' stagione).

`context` legge `backend/manual/derbies.csv` (colonne `home_team, away_team,
intensity` con intensity in city/regional/rivalry, coppia NON ordinata). Se il
file manca, le due colonne del derby non vengono prodotte e lo dice: non finge
che nessuna partita sia un derby, che sarebbe un dato falso invece che assente.

**Le coppe europee infrasettimanali NON ci sono**, e non e' una dimenticanza:
`fbref_schedule` contiene la sola Serie A, quindi una partita di Champions del
martedi' non compare da nessuna parte. Servirebbe una ingestion nuova col
calendario UEFA. Dedurre chi gioca in Europa dalla classifica dell'anno prima
sarebbe una funzione dei risultati passati, cioe' proprio cio' che il piano
esclude.

---

## 6. Valutazione

```bash
goalmodel evaluate                # ~10 min — tabella + confronto appaiato
goalmodel evaluate --calibration  # curve di calibrazione ed ECE
goalmodel evaluate --bias         # favourite-longshot, stagione per stagione
goalmodel evaluate --no-save      # non riscrive walk_forward_predictions
```

Il default riaddestra 10 modelli su 114 giornate: e' il grosso dei 10 minuti.

---

## 7. Modelli: controlli e taratura

**La taratura gira SEMPRE sulla validazione (2122, 2223), mai sul test.**
Se ritari qualcosa, aggiorna il valore in `backend/src/goalmodel/config.py` e rifai il punto 6.

```bash
# Controlli di correttezza (secondi)
goalmodel baseline --demo        # matrice risultati, segno di rho, gol-gol
goalmodel dixon-coles --check    # gradiente analitico vs differenza centrata

# Taratura
goalmodel dixon-coles --tune               # 28s  -> config.DC_HALFLIFE
goalmodel gbm --tune --workers 8           # ~11 min, tutte le varianti
goalmodel gbm --tune --variants ancorato   # ~2 min, solo M5
goalmodel gbm --blend                      # 61s  -> config.BLEND_WEIGHT

# Diagnostica
goalmodel gbm --importance       # 4s — cosa usa M4 senza mercato

# Misura di un blocco di feature, col protocollo fissato (~40 min)
goalmodel evaluate --blocco contesto
goalmodel evaluate --blocco giocatori

# Il blocco spiega il contenuto o solo la disponibilita' del dato? (~10 min)
goalmodel evaluate --blocco-nan giocatori

# Potenza: quale effetto questo test set puo' vedere? (~40s)
goalmodel power
goalmodel power --quota-partite 0.15 --shift-lambda 0.20
```

**Da lanciare PRIMA di costruire un blocco di feature**, non dopo. Misura la
correlazione dentro la giornata (`rho`, oggi 0.004) e ne ricava l'effetto
minimo rilevabile nei tre scenari — Serie A, Big 5 per giornata, Big 5 per
settimana.

`--quota-partite` e' la **frazione di partite** che il sottoinsieme seleziona,
**non** la soglia che lo definisce: "oltre il 15% dei minuti indisponibili" e'
la soglia, e quante partite la superino si sa solo dopo aver costruito il
blocco. Confonderle non da' errore, da' numeri sbagliati e plausibili.

La tabella da leggere e' **la soglia di rottura**: per ogni dimensione del
sottoinsieme, quale shift di lambda servirebbe. Restringere il sottoinsieme
alza il minimo rilevabile, non lo abbassa.

Opzioni utili di `--tune`: `--configs N` (quante configurazioni provare, default
24), `--stride N` (giornate per blocco durante la ricerca, default 3 — solo per
abbassare il costo, il risultato riportato usa sempre stride 1).

---

## 7bis. Esperimenti — fuori dal percorso di produzione

Tutto quello che sta in `backend/src/goalmodel/experiments/` legge i dati veri e scrive **solo**
in `experiments/output/` (gitignorato tranne i `riassunto_*`). Una guardia a
runtime rifiuta qualsiasi scrittura in `data/processed/` o `track_record/`,
quindi un esperimento non puo' sporcare la produzione nemmeno per errore.

**Prima di ogni commit**, e dopo ogni tocco a `market.py`, `baseline.py` o
`gbm.py`:

```bash
python -m tests.test_production_unchanged                # M1 identico bit a bit
python -m tests.test_production_unchanged --sensibilita  # prova che il test scatta
python -m tests.test_production_unchanged --rigenera     # SOLO dopo un cambio voluto
```

Se fallisce, la prima riga del suo output dice se sono cambiate le **quote di
ingresso** (dati) o i numeri a valle (codice): sono due diagnosi diverse.

```bash
goalmodel features-sets                 # stato dei set di feature sul dataset
python -m tests.test_sets                   # BASE congelato, set disgiunti
python -m tests.test_experiments_modelli    # M5Set, M5Colonne, media dei semi
python -m tests.test_forma_venue            # forma per sede: niente leakage
```

**Blocco B, verifiche di robustezza** (~9 min con 8 processi; i risultati non
promuovono il blocco, possono solo declassarlo):

```bash
python -m goalmodel.experiments.blocco_b_robustezza --lancia --paralleli 8
python -m goalmodel.experiments.blocco_b_robustezza --analizza
python -m goalmodel.experiments.blocco_b_robustezza --importanza   # asimmetria su 5 semi
```

**Sulla sola validazione** (2122, 2223) — non consumano confronti sul test:

```bash
python -m goalmodel.experiments.collinearita --descrivi
python -m goalmodel.experiments.collinearita --misura         # selezione e PCA contro BASE
python -m goalmodel.experiments.baseline_mercato              # de-vigging e consenso di book
python -m goalmodel.experiments.forma_venue --descrivi
python -m goalmodel.experiments.forma_venue --lancia          # 5 semi in parallelo
python -m goalmodel.experiments.forma_venue --analizza
```

Un walk-forward gia' fatto non si rifa': `--lancia` salta i semi il cui file
c'e' gia'. Per rifarlo, cancella il parquet in `experiments/output/`.

### Prevedere una giornata con LightGBM (M5), senza toccare il registro

```bash
python -m goalmodel.experiments.predici_gbm                      # prima giornata utile
python -m goalmodel.experiments.predici_gbm --matchday 5
python -m goalmodel.experiments.predici_gbm --semi 0             # un seme solo, piu' veloce
python -m goalmodel.experiments.predici_gbm --team Napoli
python -m goalmodel.experiments.predici_gbm --as-of 2026-09-11 --matchday 4
python -m goalmodel.experiments.predici_gbm --verifica           # a risultati usciti
python -m goalmodel.experiments.predici_gbm --verifica --matchday 4
```

Addestra M5 (GBM Poisson ancorato al mercato, media di 5 semi, le 52 colonne di
BASE) su tutto lo storico giocato, poi riusa `predict.py` invariato con
`dry_run=True`. Stampa M5 accanto a M1 ordinato per scarto sull'1X2 e scrive
`experiments/output/previsioni_m5_<stagione>_<NN>.csv`. **Non scrive nel
registro**: il track record resta di M1, che e' il modello di produzione.

`--as-of` rifa' una giornata gia' giocata con le quote di allora **e taglia il
training a quella data**, altrimenti il modello si addestrerebbe anche sulla
giornata che dice di prevedere.

**`--verifica` e' il lunedi'.** Rilegge i file salvati, li aggancia ai risultati
sulla quadrupla e stampa, sulle STESSE partite, RPS ed esiti dei due modelli con
la differenza appaiata. Per questo il file salvato porta `season`, `matchday`,
le due squadre, il calcio d'inizio e `timestamp_prediction`: senza la chiave non
si aggancia, e senza l'istante una previsione a risultati usciti non si
distingue da un commento.

I file scritti prima che il formato avesse la chiave vengono **saltati con un
avviso**, non fusi: fonderli darebbe righe che il merge non aggancia e che
resterebbero per sempre "non ancora giocate". Si riscrivono con `--as-of`.

Niente intervalli di confidenza su dieci partite: sul test set la differenza fra
i due e' +0.00011 con IC [-0.00056, +0.00077], e un bootstrap su una giornata
sarebbe un ornamento. Questo conto dice cosa e' successo, non promuove niente.

Serve che le quote del turno ci siano: `goalmodel ingest --stage fixtures`.
Se football-data non ha ancora pubblicato la Serie A, il file ha zero righe, il
comando lo dice e non predice niente — non e' un errore, e' il turno non ancora
uscito.

---

## 7ter. API in sola lettura sul track record

**Dove sta.** Monorepo: `backend/api/` contiene l'API, `backend/src/goalmodel/` la
pipeline. La dipendenza e' a senso unico — `backend` importa `goalmodel.config`,
`goalmodel.schema`, `goalmodel.prediction.rounds`,
`goalmodel.prediction.backtest_log`, `goalmodel.evaluation.evaluate`,
`goalmodel.models.baseline` e `goalmodel.reporting.sezioni`, in sola lettura;
`goalmodel` non sa che il backend esiste. **I due pacchetti si installano
insieme** (`pip install -e ".[dev,api]"`): `goalmodel` sta in src-layout e senza
installazione non e' importabile nemmeno dalla radice del repository.

```bash
python -m backend.api --port 8000                          # http://127.0.0.1:8000/docs
python -m backend.api --export-openapi frontend/openapi.json    # il file per il frontend
python -m tests.test_api                                   # tutti gli endpoint
```

Funziona anche con uvicorn chiamato direttamente — `backend.api:app` e' un'app
costruita all'import, senza fabbrica da invocare:

```bash
uvicorn backend.api:app --port 8000
uvicorn backend.api:app --port 8000 --reload          # ricarica a ogni salvataggio
uvicorn backend.api:app --host 0.0.0.0 --port 8000    # SOLO se sai perche'
```

Le due strade sono la stessa cosa: `python -m backend.api` passa proprio
`"backend.api:app"` a uvicorn. La differenza e' che il modulo stampa anche le
origini CORS attive e l'indirizzo di `/docs`, e accetta `--export-openapi`.
Il default resta `127.0.0.1`: in sviluppo l'unica via d'ingresso e' il tunnel.

**Sola lettura per costruzione**: solo GET, e l'app rifiuta di avviarsi se una
rotta dichiara POST/PUT/DELETE. Le scritture sotto `track_record/` e `data/`
sono bloccate a runtime. Il track record lo scrivono `predict_round` e
`close_round`, mai una richiesta HTTP.

| endpoint | cosa restituisce |
|---|---|
| `GET /api/season/{season}` | RPS di produzione, riferimento 0.1881, hits e denominatore, `sample_significant` |
| `GET /api/rounds/{season}` | una voce per giornata: stato, conteggi, RPS archiviato |
| `GET /api/rounds/{season}/{n}` | le partite di una giornata |
| `GET /api/matches/{season}` | tutte le partite. Filtri: `team`, `status`, `from`, `to` |
| `GET /api/track-record/{season}` | serie per giornata e per partita, calibrazione |
| `GET /api/standings/{season}` | la classifica calcolata dai risultati. Spareggio: punti, **scontri diretti**, differenza reti |
| `GET /api/players/{season}?limit=10` | capocannonieri e assistman da `understat_shots` (autogol esclusi, rigori = `situation` nullo). Si aggiorna con `ingest --stage shots` |
| `GET /api/market-hits/{season}` | quante volte il lato piu' probabile di 1X2, over/under 2.5, goal/no goal e "segna casa/ospite" e' uscito, sulle giornate chiuse, con la frequenza di base accanto |
| `GET /api/expected-points/{season}` | punti attesi a partita dal modello di produzione, **solo partite giocate**, e proiezione a 38 giornate (estrapolazione, avversari ignorati) |
| `GET /api/picks/{season}` | **le selezioni principali**: una per partita, con la soglia dichiarata in `config.QUOTA_MINIMA_SELEZIONE`. Nessun parametro di quota |
| `GET /api/selections/{season}` | esploratore: i mercati dentro una banda. Filtri: `min_odds`/`max_odds` (default 1.30-1.40), `matchday` |
| `GET /api/picks-ml/{season}` | le stesse selezioni di `/api/picks` (stessa soglia, stesso criterio, stesso codice), dai gol attesi del modello AI (M5). E' il pulsante "Modello AI" della dashboard |
| `GET /api/ml/{season}/{n}` | il modello ML (M5) sulla giornata: ogni mercato accanto al mercato, ricalcolato dai gol attesi salvati in `experiments/output/`. Diagnostica, mai nel track record. 404 se M5 non e' stato lanciato su quella giornata |
| `GET /api/status` | ultime esecuzioni, giornata corrente, eta' dello snapshot, prossima azione |
| `GET /api/health` | vivo/degradato e data dell'ultimo aggiornamento |

La stagione si scrive `2026-27` o `2627`, la risposta usa sempre la prima.
`status` di una partita vale `predicted`, `played`, `resolved` o `invalid`.
`played` e' giocata ma non ancora archiviata: il risultato e' **provvisorio**
(dalla catena football-data, Understat, FBref, con la fonte in `result_source`)
e le metriche sono vuote finche' `close_round` non chiude la giornata. `invalid`
sono le righe scritte dopo il fischio: **hanno il risultato ma non le
metriche**, e `invalid_reason` dice perche'.

**Niente valore atteso, stake o consigli di scommessa.** Quota equa e overround
si', sono descrittivi: l'EV calcolato sulle probabilita' di M1 contro le quote
da cui derivano e' circolare, e misurato vale -5.2% su ogni riga.

### Le selezioni sotto soglia

`GET /api/selections/2627?max_odds=1.20` ricostruisce **tutti i mercati** che
il modello prezza — 1X2, doppia chance, over/under su cinque linee, gol-gol,
no gol, casa segna, fuori segna — e tiene quelli la cui **quota equa** sta
sotto la soglia. Non serve nessun dato nuovo: ogni mercato e' una somma diversa
sulla stessa matrice dei risultati, e i due lambda sono nel registro.

Riusa `report.selezioni()`, la stessa funzione della tabella di
`predict_round` e del report HTML: due implementazioni divergerebbero, e il
primo sintomo sarebbe una dashboard che contraddice il terminale del venerdi'.

Due cose da sapere leggendo la risposta:

- **`book_odds` e' null su tutto tranne l'1X2.** Il registro conserva solo
  quella. Per doppia chance e mercati gol il prezzo vero ce l'ha il tuo book:
  stimarlo con un margine medio sarebbe un numero inventato con l'aria di
  essere misurato.
- **I mercati triviali non escono mai** (`over 0.5`, `under 4.5`, ...): nessun
  book li paga abbastanza da essere una giocata, e sotto 1.20 sarebbero tre
  quarti dell'elenco. Sono elencati in `excluded_markets`, cosi' l'esclusione
  si vede invece di essere silenziosa.

**La banda, non il tetto.** Sotto 1.20 restano quasi solo quasi-certezze che
pagano troppo poco; il default e' **1.30-1.40**, dove probabilita' e prezzo
stanno insieme. `min_odds` e `max_odds` cambiano la banda.

**`best_per_match`**: una selezione per partita, la piu' probabile dentro la
banda (a parita', la quota piu' alta). Non e' salvata nel registro, si
**ricalcola** dai due lambda: congelarla significherebbe non poter piu'
cambiare il criterio sulle giornate gia' chiuse.

**`matches_covered` contro `matches_total`**: una banda stretta lascia partite
senza nessun mercato dentro, e il buco va letto — 1.40-1.50 copre 12 partite su
18, 1.30-1.40 ne copre 17.

Misurato sulle giornate 3 e 4:

| banda | selezioni | vinte | una per partita |
|---|---|---|---|
| 1.20 - 1.30 | 22 su 16 partite | 15/18 | — |
| **1.30 - 1.40** | **36 su 17 partite** | **26/32** | **13/15** |
| 1.40 - 1.50 | 20 su 12 partite | 15/19 | — |

Sotto quota equa 1.20 ci sarebbero 12 selezioni (10 vinte su 11), ma con i
mercati triviali dentro sarebbero 41, di cui 30 fra `over 0.5` e `under 4.5`.

CORS: `AI_NAPLES_CORS_ORIGINS="http://localhost:5173,https://tuo-frontend"`.
Senza variabile valgono i soli localhost di sviluppo, mai `*`.

Le risposte portano `Cache-Control: public, max-age=300` e un ETag derivato
dagli mtime dei file: fra un venerdi' e il martedi' successivo il frontend
riceve 304 e il server non lavora.

### Far vedere il sito a qualcuno — UN SOLO TUNNEL, sulla 5173

```bash
python -m backend.api --port 8000      # terminale 1, resta su 127.0.0.1
cd frontend && npm run dev             # terminale 2
ngrok http 5173                        # terminale 3 — e' questo l'URL da dare
```

Il tunnel va sul **frontend**, non sull'API. Chi apre il link chiede
`/api/...` alla stessa origine della pagina, il server di sviluppo gira quelle
richieste all'API locale (`server.proxy` in `vite.config.ts`), e l'API resta
raggiungibile solo da questo computer.

**Perche' non due tunnel.** Sarebbe la strada ovvia — uno sulla 5173 e uno
sulla 8000, con `?api=` a dire al frontend dove chiamare — e costa due URL da
tenere allineati a ogni riavvio, il dominio del frontend da aggiungere in
`AI_NAPLES_CORS_ORIGINS`, e nel piano gratuito di ngrok un secondo agente che
non c'e'. Con il proxy non esiste una seconda origine, quindi il CORS non entra
nemmeno in gioco.

Tre cose che facevano fallire questo giro, tutte verificate:

- **Vite ascoltava solo su `[::1]`.** `netstat` mostrava `[::1]:5173` in
  ascolto e niente su `127.0.0.1:5173`: dal browser di casa il sito si apriva,
  ma un tunnel che si collega all'IPv4 di loopback prendeva "connection
  refused". Ora `server.host: true`, quindi il server di sviluppo e'
  raggiungibile anche dalla rete locale finche' resta acceso.
- **Vite rifiuta gli Host che non conosce** ("Blocked request. This host is not
  allowed"), e un tunnel ne porta sempre uno nuovo: in `allowedHosts` ci sono i
  domini dei servizi di tunneling, non `true` — che accetterebbe qualunque
  Host, DNS rebinding compreso.
- **`127.0.0.1:8000` fuori da localhost e' il computer di chi guarda.** Se la
  pagina non arriva da localhost, `client.ts` chiama la propria origine invece
  dell'indirizzo locale: li' quell'indirizzo non e' "quasi giusto", e' l'API di
  qualcun altro.

Per esporre invece la sola API (un altro frontend, una prova con `curl`):
`ngrok http 8000`, e il dominio del frontend va in `AI_NAPLES_CORS_ORIGINS`.
L'URL pubblico cambia a ogni riavvio nel piano gratuito, quindi il frontend lo
legge da `?api=` o da una variabile d'ambiente, mai dal codice.

Per un deploy stabile, in ordine di parti mobili:

1. **Export statico** — se il frontend non ha bisogno dei filtri, i JSON su
   GitHub Pages: zero server, zero uptime da garantire.
2. **Container** con `track_record/` montato in sola lettura.
3. **VPS** con uvicorn dietro nginx e HTTPS.

---

## 7quater. Scheduler di Windows

```bash
backend\scripts\predict_round.cmd     # venerdi' — M1 nel registro, M5 e marcatori
backend\scripts\close_round.cmd       # martedi'
backend\scripts\predict_m5.cmd        # solo M5, se serve lanciarlo a parte
backend\scripts\aggiorna_risultati.cmd  # ogni giorno 17:45 e 23:30 — risultati provvisori
```

**`aggiorna_risultati` porta in dashboard i risultati la sera stessa** (dal 12
ottobre 2026). Prima, fra il venerdi' e il martedi' nessun comando scaricava
niente: una partita del sabato restava "da giocare" per tre giorni, anche se
Understat il punteggio lo aveva subito. Scarica Understat e football-data
(non FBref, che e' il passo lento), ricostruisce dataset e feature, e stampa i
risultati degli ultimi cinque giorni. Circa 30 secondi.

```bash
goalmodel aggiorna-risultati                 # a mano, quando serve
goalmodel aggiorna-risultati --skip-ingest   # solo ricostruzione e riepilogo
```

**Non scrive nel registro e non chiude giornate.** L'API mostra quei risultati
con `status: played`, cioe' provvisori, con la stessa catena di fonti di
`close_round` (football-data, Understat, FBref): RPS, azzeccate e calibrazione
restano calcolati solo dall'archivio. Per questo il task non compare in
`last_run.json`, come M5.

**M5 lo lancia `predict_round` stesso, non piu' lo script** (dal 27 ottobre
2026). Prima era `predict_round.cmd` a concatenarli, e quindi un
`goalmodel predict-round` lanciato a mano, o su Linux, non aggiornava M5. Le
ragioni per tenerli insieme restano: M5 non fa ingestion propria e deve leggere
il dataset appena ricostruito, e ogni trigger che fa partire l'uno — compresi i
recuperi che Windows esegue in ritardo al risveglio — copre anche l'altro.
Gira in un processo separato perche' `predici_gbm` installa
`proteggi_produzione()`, che dentro `predict_round` resterebbe accesa sul
registro.

**L'uscita di M5 non cambia quella del comando, di proposito.** E' diagnostica: se il GBM non
si addestra, il registro e' stato scritto lo stesso, e il task non deve
riportare una giornata fallita per qualcosa che il registro non lo tocca
nemmeno. Per lo stesso motivo M5 non compare in `last_run.json`: `/api/status`
parla del track record, e un'entrata li' farebbe pensare che sia stato toccato.

Registrano tutto in `logs\scheduler_YYYYMMDD.log` e scrivono `logs\last_run.json`,
che e' quello che legge `GET /api/status` — il log resta per gli umani, l'API
non ne parsa la prosa.

**I task sono registrati su questa macchina dal 18 settembre 2026.** Questi sono
i comandi con cui ricrearli altrove, o qui dopo una reinstallazione:

```powershell
$repo = "D:\Progetti\AI_Naples"
schtasks /create /tn "AI_Naples predict_round 1815"   /tr "$repo\backend\scripts\predict_round.cmd" /sc weekly /d FRI /st 18:15 /f
schtasks /create /tn "AI_Naples predict_round 1915"   /tr "$repo\backend\scripts\predict_round.cmd" /sc weekly /d FRI /st 19:15 /f
schtasks /create /tn "AI_Naples predict_round 2000"   /tr "$repo\backend\scripts\predict_round.cmd" /sc weekly /d FRI /st 20:00 /f
schtasks /create /tn "AI_Naples predict_round sabato" /tr "$repo\backend\scripts\predict_round.cmd" /sc weekly /d SAT /st 09:00 /f
schtasks /create /tn "AI_Naples close_round"          /tr "$repo\backend\scripts\close_round.cmd"   /sc weekly /d TUE /st 09:00 /f
```

`aggiorna_risultati` e' UN task con DUE orari, non due task: il 16 ottobre
2026 i due task separati sono partiti insieme al risveglio del PC (il recupero
degli orari mancati) e si sono interrotti a vicenda. `IgnoreNew` vale dentro un
task, non fra task diversi.

```powershell
$t = @((New-ScheduledTaskTrigger -Daily -At 17:45), (New-ScheduledTaskTrigger -Daily -At 23:30))
Register-ScheduledTask -TaskName "AI_Naples aggiorna_risultati" -Trigger $t `
  -Action (New-ScheduledTaskAction -Execute "$repo\backend\scripts\aggiorna_risultati.cmd")
```

Gli orari di `aggiorna_risultati` stanno lontani da quelli di `predict_round`
di proposito: i due ricostruiscono gli stessi parquet, e non c'e' un lucchetto
che impedisca a due processi di scriverli insieme.

**Le impostazioni predefinite di `schtasks` fanno fallire i task in silenzio, e
vanno cambiate subito dopo averli creati.** Di default Windows non avvia un task
se il portatile e' a batteria, e lo ferma se ci passa mentre gira: su un
portatile staccato dalla presa non parte niente e non resta traccia.

```powershell
foreach ($n in (Get-ScheduledTask -TaskName "AI_Naples*").TaskName) {
  Set-ScheduledTask -TaskName $n -Settings (New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
    -WakeToRun -ExecutionTimeLimit (New-TimeSpan -Hours 1) -MultipleInstances IgnoreNew)
}
```

- `-StartWhenAvailable` recupera un orario mancato (PC spento alle 18:15, acceso
  alle 21): il run parte appena puo'. Le partite gia' cominciate restano fuori
  da sole, se ne occupa l'assert sul calcio d'inizio.
- `-WakeToRun` sveglia il PC sospeso. Funziona solo se i timer di riattivazione
  non sono disabilitati nelle opzioni di risparmio energia.
- `-MultipleInstances IgnoreNew`: se il run delle 18:15 sta ancora girando alle
  19:15, il secondo non parte invece di sovrapporsi.
- Serve comunque che il PC sia **acceso**: un task che non parte non lascia log,
  e te ne accorgi solo dal buco nel track record.

I rilanci sono ridondanti di proposito: i comandi sono idempotenti, una partita
gia' in registro viene saltata.

**Perche' quegli orari.** football-data pubblica le quote **entro le 17:00 UK,
cioe' le 18:00 italiane**, e il margine fino al primo fischio e' stretto: la
giornata 5 ha Monza-Sassuolo alle **20:45**.

| orario | cosa trova |
|---|---|
| ven 18:15 | le quote appena pubblicate, nel caso normale |
| ven 19:15 | rete di sicurezza se alle 18 non erano ancora uscite |
| ven 20:00 | ultima occasione prima del fischio delle 20:45 |
| sab 09:00 | le partite che lo snapshot del venerdi' non copriva |

Una previsione scritta dopo il fischio non e' una previsione: se tutti i run del
venerdi' saltano, la partita del venerdi' sera e' persa per sempre dal track
record, mentre le altre nove restano recuperabili il sabato.

Verifica manuale, senza aspettare venerdi':

```powershell
schtasks /run /tn "AI_Naples predict_round 1815"
Get-ScheduledTask -TaskName "AI_Naples*" | Get-ScheduledTaskInfo |
  Select-Object TaskName, NextRunTime, LastRunTime, LastTaskResult
Get-Content logs\scheduler_*.log -Tail 30
Get-Content logs\last_run.json
```

`LastTaskResult` e' un codice Windows, non l'uscita del comando: `267011`
(0x41303) vuol dire "mai eseguito", `267009` (0x41301) "in esecuzione adesso",
`0` finito bene. L'esito vero del comando sta in `last_run.json`.

### Il worker: predict e close dalla dashboard (ADR 0007, fase 3)

Dalla dashboard, **Amministrazione → Pipeline**, il superadmin lancia
`predict_round` e `close_round`. Il pulsante non esegue niente: mette una
richiesta in coda in Postgres (`pipeline_jobs`). La esegue il **worker**, un
processo su questa macchina che controlla la coda ogni 30 secondi, lancia lo
stesso modulo dello scheduler, manda l'output in diretta al pannello e scrive
`logs\worker_YYYYMMDD.log` e `logs\last_run.json`.

```powershell
python -m backend.worker                     # gira finche' non lo fermi
python -m backend.worker --once              # prende al massimo un job ed esce
python -m backend.worker --accoda predict_round   # mette in coda, come lo scheduler
```

Il database della coda e' quello di `AI_NAPLES_DATABASE_URL`: **lo stesso del
sito**, cioe' Neon in produzione, o i pulsanti del sito deployato metterebbero
in coda richieste che nessun worker legge. Prima migrazione:
`alembic -c alembic.ini upgrade head` (tabelle `pipeline_jobs`,
`pipeline_workers`). Il worker legge anche le `GOALMODEL_*` dal `.env`, cosi'
lanciato a mano non ricade su `parquet` per sbaglio.

**Avvio automatico all'accesso**, una volta sola:

```powershell
$repo = "D:\Progetti\AI_Naples"
schtasks /create /tn "AI_Naples worker" /tr "$repo\backend\scripts\worker.cmd" /sc onlogon /f
Set-ScheduledTask -TaskName "AI_Naples worker" -Settings (New-ScheduledTaskSettingsSet `
  -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
  -ExecutionTimeLimit (New-TimeSpan -Seconds 0) -MultipleInstances IgnoreNew `
  -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1))
schtasks /run /tn "AI_Naples worker"
```

`-ExecutionTimeLimit 0` perche' il worker non finisce mai: con il limite di
un'ora degli altri task Windows lo ucciderebbe. `-RestartCount` lo riavvia se
cade; al riavvio segna come falliti i job che aveva lasciato a meta'.

**Poi i task del venerdi' e del martedi' passano dalla coda.** Due processi
che scrivono gli stessi file insieme (uno pianificato e uno lanciato dal
pannello) e' il caso che la coda esiste per impedire: in coda girano uno alla
volta, e il pannello mostra anche quelli pianificati.

```powershell
foreach ($n in "predict_round 1815", "predict_round 1915", "predict_round 2000", "predict_round sabato") {
  schtasks /change /tn "AI_Naples $n" /tr "$repo\backend\scripts\accoda.cmd predict_round"
}
schtasks /change /tn "AI_Naples close_round" /tr "$repo\backend\scripts\accoda.cmd close_round"
```

**Fatto il 20 novembre 2026 su questa macchina**: i sei task di predict e
close (compreso "predict_round domenica") chiamano `accoda.cmd`.

**Docker e il worker si accendono solo quando si usa il sito**, non
all'accesso a Windows:

```powershell
backend\scripts\avvia_app.cmd     # Docker, i container del sito, il worker, il browser
backend\scriptserma_app.cmd     # worker, container, Docker (-LasciaDocker per tenerlo)
```

"AI_Naples worker" e' un'attivita' senza trigger: la avvia `avvia_app`. La
voce di Docker in "Esecuzione automatica" e' stata tolta. Con tutto spento le
previsioni pianificate girano lo stesso: `accoda.cmd` non trova il database
(10 secondi di timeout) e lancia il comando direttamente. `ferma_app` chiede
conferma se il worker sta eseguendo un comando, e non tocca un predict_round
partito direttamente dallo scheduler.

**Se nessuno lo eseguirebbe, lo esegue lo scheduler.** `--accoda` esce con
**10** quando il database non risponde (Docker spento) o nessun worker ha
battuto negli ultimi due minuti; `accoda.cmd` allora lancia `run_task.cmd`
direttamente, cioe' il comportamento di prima. Una previsione del venerdi' non
deve dipendere da Docker acceso. Verificato tutti e due i rami: con il worker
vivo il job passa dalla coda, con il worker fermo parte il run diretto. Le
decisioni di `--accoda` stanno in `logs\accoda.log`.

Un job dura al massimo **un'ora**, come i vecchi task: un predict_round
bloccato deve morire prima dell'orario successivo, che altrimenti troverebbe
"gia' attivo" e salterebbe.

Il database e' quello di `AI_NAPLES_DATABASE_URL` nel `.env`. Se un giorno il
sito userà un database remoto, l'URL va in `.env.produzione` (ignorato da
git): il worker lo legge al posto del `.env`.

Se c'e' gia' un job attivo, `--accoda` non ne aggiunge un secondo ed esce
con 0: per un task pianificato e' il comportamento giusto. Resta fuori dalla
coda `aggiorna_risultati`, che non tocca il registro: i suoi orari stanno gia'
lontani da quelli di predict e close.

Cosa il pannello **non** puo' fare, di proposito:
- eseguire un comando fuori lista: `command` e' un nome che il worker traduce
  in un argv fisso (`pipeline.argv_for`), e le opzioni sono solo `dry_run` e
  `skip_ingest`;
- fermare un job che sta girando: lo si ferma sulla macchina. Si puo' solo
  togliere dalla coda un job in attesa, o segnare fallito un job il cui worker
  tace da oltre 10 minuti;
- scrivere una previsione: la scrive il comando, e il registro accetta solo
  quelle con il calcio d'inizio davanti.

---

## 7quinquies. Frontend — React + TypeScript

```bash
cd frontend
npm install            # solo la prima volta
npm run dev            # http://localhost:5173
npm run build          # typecheck + bundle in frontend/dist
npm run preview        # serve il dist gia' costruito
npm run typecheck      # solo tsc, senza bundle
```

Serve l'API accesa: `python -m backend.api --port 8000` dalla radice del
repository, in un altro terminale.

**L'URL dell'API e' una variabile d'ambiente.** Copia `.env.example` in
`.env.local` e metti `VITE_API_BASE_URL`. Per provare un tunnel senza
ricostruire, si puo' passare `?api=https://...` nella query: viene ricordato in
`localStorage`, perche' l'URL di ngrok cambia a ogni riavvio.

**La porta 5173 non e' casuale**: e' fra le origini CORS che l'API accetta per
default. Se la cambi, aggiorna `AI_NAPLES_CORS_ORIGINS` lato backend, o il
browser blocchera' le chiamate senza che il server se ne accorga.

Due schermate, in `src/pages/`:

| schermata | cosa mostra |
|---|---|
| `/` | cosa fa il modello, l'avvertenza sul non essere uno strumento di scommessa, e tre numeri da `/api/season` |
| `/#/dashboard` | barra di stato, selettore delle 38 giornate, tabella partite con riga espandibile, pannello track record con RPS cumulativo |

Il router e' `HashRouter`: il sito e' statico e puo' finire su qualsiasi host
senza regole di rewrite, e con i path veri ricaricare `/dashboard` darebbe 404.

**Cosa il frontend non fa, e non deve fare.** Nessuna chiamata che non sia una
GET, nessun consiglio di scommessa, nessun valore atteso. Quota equa e
overround si', sono descrittivi. I campi null si mostrano vuoti — mai zero, che
su un RPS significherebbe previsione perfetta — e le percentuali portano sempre
il denominatore: `44% (7 su 16)`, mai `44%`.

---

## 8. Produzione

```bash
goalmodel predict --next                  # prossima giornata con partite future
goalmodel predict --matchday 3            # una giornata precisa
goalmodel predict --team Napoli           # prossima partita del Napoli
goalmodel predict --matchday 3 --dry-run  # mostra senza registrare

# Ricostruzione di una previsione passata: finisce in predictions_backfill.csv
goalmodel predict --as-of 2026-08-27 --next
```

```bash
goalmodel backtest             # metriche sulle previsioni risolte
goalmodel backtest --pending   # previsioni in attesa di risultato
goalmodel backtest --by-season # stagione per stagione
goalmodel backtest --backfill  # rilegge le ricostruzioni (NON e' un track record)
```

### I dati in Postgres (ADR 0006)

```bash
goalmodel db --stato        # il catalogo: ogni dato, righe, versione, quando
goalmodel db --carica       # ogni parquet di data/ -> Postgres (~5 s in tutto)
goalmodel db --carica --solo matches_master
goalmodel db --verifica     # ogni parquet contro la sua tabella, bit a bit
```

Dove la pipeline legge e scrive lo decide `GOALMODEL_STORAGE`, con lo stesso
`AI_NAPLES_DATABASE_URL` dell'autenticazione:

| valore | scrive | legge |
|---|---|---|
| `parquet` (predefinito) | file | file |
| `doppio` | file e Postgres | file |
| `postgres` | Postgres | Postgres |

**Si imposta nel `.env` della radice** (`GOALMODEL_STORAGE=doppio`), come
l'URL del database: dal 27 novembre 2026 `storage.modalita()` lo legge da li'
quando l'ambiente non lo ha (`config.da_env`). Cosi' scheduler, worker e un
comando lanciato a mano usano la stessa modalita'. Prima un run a mano
ripiegava su `parquet` e scriveva solo il CSV, e quelle righe non entrano piu'
in Postgres dopo la prima previsione `live` (vedi sotto). L'ambiente vince
sempre, per forzare una run diversa:

```powershell
$env:GOALMODEL_STORAGE = "parquet"; goalmodel predict-round    # PowerShell
```
```bash
GOALMODEL_STORAGE=parquet goalmodel predict-round               # Linux
```

In `doppio` un Postgres irraggiungibile non ferma niente: il file e' gia'
scritto, e il log dice `scritto su file ma NON in Postgres`. **Dopo ogni
giornata in `doppio` lanciare `goalmodel db --verifica`**: e' l'unica cosa che
dice se le due copie divergono. Non passare a `postgres` con una verifica che
non esce a 0.

Le tabelle dei dati NON sono in Alembic e non vanno create a mano: le crea la
prima scrittura, insieme agli schemi `raw`, `interim`, `processed` e al
catalogo `goalmodel.catalogo`.

### Il track record in Postgres (ADR 0007, fase 2)

La stessa `GOALMODEL_STORAGE` decide anche dove stanno il registro delle
previsioni e l'archivio delle giornate chiuse (`goalmodel/registro.py`): in
`parquet` i CSV di `track_record/`, in `doppio` CSV e database, in `postgres`
solo il database, schema `track_record`, tabelle `previsioni` e `giornate`.

```bash
goalmodel registro --importa    # i CSV di track_record/ -> Postgres, idempotente
goalmodel registro --verifica   # catena delle impronte, e CSV contro Postgres
goalmodel registro --stato      # quante previsioni e giornate ci sono
```

Cosa impone il database, anche al proprietario delle tabelle e anche contro
un bug dell'applicazione: niente `UPDATE`, `DELETE`, `TRUNCATE`; l'ora della
previsione e' quella del server; una previsione con il calcio d'inizio
passato o sconosciuto e' rifiutata; ogni riga porta l'impronta della
precedente, e `--verifica` trova una riga cambiata o tolta da chi ha spento i
trigger.

**L'import si fa una volta e poi si chiude da solo**: le righe storiche
entrano con `origine = 'import'` solo finche' non esiste una previsione
`live`. Ordine del passaggio:

1. `goalmodel registro --importa` contro il database di produzione
   (`AI_NAPLES_DATABASE_URL` di Neon), finche' esce con `verifica: ... coincidono`
   (FATTO il 27 novembre 2026, fino alla giornata 13 della 2026/27 compresa);
2. una o due giornate in `doppio`, con `goalmodel registro --verifica` dopo
   ognuna;
3. `GOALMODEL_STORAGE=postgres` sulla macchina della pipeline **e** su Vercel.

I CSV restano in git come archivio congelato dello storico. In `postgres` non
si scrivono piu', e non vanno piu' committati dopo le giornate.

---

## 9. Test senza rete

```bash
python -m tests.test_form              # medie mobili leakage-safe
python -m tests.test_market            # de-vigging di Shin, lambda impliciti
python -m tests.test_kickoff           # fusi orari e ordine previsione/fischio
python -m tests.test_leakage           # il walk-forward non vede il futuro
python -m tests.test_predictions_log   # append-only e idempotenza del registro
python -m tests.test_api               # i sette endpoint, i null, sola lettura
```

I quattro test centrali coprono i punti in cui un errore **non darebbe
eccezioni**: un fuso sbagliato produce una data valida, un de-vigging rotto
produce tre numeri che sommano a uno, un leakage produce metriche migliori, e
un registro riscritto produce un track record piu' bello. Sono esattamente i
difetti che si auto-premiano.

`tests/make_fixtures.py` genera dati sintetici **sovrascrivendo `data/raw/`**.
Ora rifiuta di partire senza consenso esplicito:

```bash
python -m tests.make_fixtures --overwrite-raw    # DISTRUGGE i dati veri
```

Serviva: prima non aveva argparse, quindi un `--help` non stampava l'aiuto ma
**eseguiva la sovrascrittura**, e da li' `normalize --build` propagava i dati
finti fino a `matches_master`. Dopo averlo usato, rilancia l'ingestion vera.

---

## 10. File prodotti

| file | da | contiene |
|---|---|---|
| `data/raw/matches.parquet` | `--stage matches` | risultati e quote, solo partite giocate |
| `data/raw/fixtures_odds.parquet` | `--stage fixtures` | quote del turno imminente + `downloaded_at` |
| `data/raw/fbref_schedule.parquet` | `--stage schedule` | calendario completo, con la giornata |
| `data/interim/matches_master.parquet` | `normalize --build` | 4580 righe, 222 colonne |
| `data/processed/features_form.parquet` | `features.form` | medie mobili |
| `data/processed/features_market.parquet` | `features.market` | de-vigging + lambda impliciti |
| `data/processed/walk_forward_predictions.parquet` | `evaluate` | previsioni di tutti i modelli sul test |
| `data/processed/gbm_tuning.parquet` | `gbm --tune` | esito della ricerca iperparametri |
| **`track_record/predictions_log.csv`** | `predict` | **il track record. Versionato in git, append-only** |
| `track_record/predictions_log.csv.bak` | `predict` | copia di sicurezza, rifatta prima di ogni scrittura |
| `track_record/predictions_backfill.csv` | `predict --as-of` | ricostruzioni, NON versionate |
| **`track_record/rounds/round_*.csv`** | `close_round` | **giornate chiuse: previsione, risultato ed errore per partita. Versionate: il file E' lo stato** |
| `track_record/rounds/riepilogo.csv` | `close_round` | cumulativo per giornata, rifatto da zero a ogni chiusura |
| `track_record/report.html` | `*_round`, `report` | il report a percorso fisso. NON versionato: si rigenera |
| `data/processed/reports/giornata_*.html` | `*_round`, `report` | archivio del report, uno per giornata |
| **`frontend/openapi.json`** | `backend.api --export-openapi` | **il contratto per il frontend. Versionato: un test fallisce se diverge dall'app** |
| `logs/scheduler_*.log` | `backend\scripts\*.cmd` | un file al giorno, output completo dei comandi. NON versionato |
| `logs/last_run.json` | `backend\scripts\*.cmd` | esito dell'ultima esecuzione di ciascun comando, letto da `/api/status`. NON versionato |

Tutto `data/` e' in `.gitignore`.

---

## 11. Se il dataset si accorcia

`normalize --build` **rifiuta** di sostituire `matches_master.parquet` con uno
piu' corto del 20%. Il dataset cresce di dieci partite a settimana e non si
accorcia mai: un calo significa che un file in `data/raw/` e' stato
sovrascritto, non che i dati veri sono cambiati.

```
ValueError: il nuovo matches_master.parquet avrebbe 200 righe contro le 4580
attuali: un calo del 96%.
```

Rimedio: rilancia l'ingestion vera (`--stage matches`, `--stage understat`).
I CSV grezzi restano nella cache di soccerdata (`~/soccerdata/data/`), quindi
il ripristino non dipende dalla rete tranne che per la stagione in corso.

Se la riduzione e' voluta (per esempio hai ridotto `config.SEASONS`):

```bash
$env:AI_NAPLES_FORCE_BUILD = "1"; goalmodel normalize --build
```

---

## 12. Cose da non fare

- **Non lanciare `predict` dopo il calcio d'inizio.** L'assert lo blocca, ma il
  punto e' che quella riga di track record e' persa.
- **Non mescolare `predictions_backfill.csv` con `predictions_log.csv`.** Il
  primo e' costruito conoscendo il risultato, il secondo no.
- **Non tarare niente sul test set** (2324, 2425, 2526). La validazione e'
  2122-2223 e sta in `config.VALIDATION_SEASONS`.
- **Non usare le quote di chiusura** (`*C`) come feature: si formano dopo le
  formazioni ufficiali, fuori dall'orizzonte T-24h.
- **Non leggere le differenze di RPS senza il loro intervallo appaiato.** La
  varianza fra stagioni non e' una soglia di rumore.
- **Non lanciare `tests.make_fixtures` senza sapere cosa fa.** Sovrascrive
  `data/raw/` con dati sintetici; ora chiede conferma esplicita.

---

## 13. Note sull'ambiente

- Per cancellare file: `Remove-Item ... -ErrorAction SilentlyContinue`, non `rm -f`.
- Evitare `python -c "..."` con apici annidati: mettere il codice in un file.
- Understat scarica una libreria TLS da GitHub al primo avvio. Dietro proxy
  fallisce: scaricarla dalle release di `bogdanfinn/tls-client`.
- soccerdata usa una cache persistente in `~/soccerdata/data/`: rilanciare uno
  stage gia' completato non riscarica nulla, tranne la stagione in corso che
  viene sempre aggiornata.

---

## 14. Authentication and the database (phase 2)

> Written in English on purpose: from 25 September 2026 all new code, comments
> and documentation in this project are English. The sections above predate
> that and have not been rewritten.

### Bringing the services up

```bash
cp .env.example .env          # then change the values; .env is git-ignored
docker compose up -d --build  # Postgres + Mailpit + API + dashboard, hot reload
alembic -c alembic.ini upgrade head
```

The dashboard is at **http://localhost:5173**, the API at
**http://localhost:8000**. Both reload on save: the sources are bind-mounted,
and polling is on because Docker Desktop on Windows does not forward file
events. `data/` and `track_record/` are mounted read-only; the pipeline
(`predict_round`, `close_round`) still runs on the host.

To run the API and the dashboard by hand instead, start only the services:

```bash
docker compose up -d db mail
python -m backend.api --port 8000     # and, in frontend/: npm run dev
```

The two setups use the same ports (8000, 5173) and cannot run together.
`API_PORT` and `FRONTEND_PORT` in `.env` move the containers' host ports.

After changing `frontend/package.json`, rebuild the dashboard image:
`docker compose up -d --build --renew-anon-volumes frontend`. node_modules
lives in an anonymous volume, and without the flag the old one is kept.

Mailpit captures every outgoing message and delivers none of it. Read them at
**http://127.0.0.1:8025**. That is the point: sending a real email to a test
address by accident is a mistake you cannot take back.

If port 5432 is already taken, set `POSTGRES_PORT` in your `.env` and update
`AI_NAPLES_DATABASE_URL` to match. Do not edit `compose.yaml` for this.

### The first administrator

Public signup only ever grants `customer`. `superadmin` comes from two places
and never from a click: the variable `AI_NAPLES_SUPERADMIN_EMAILS` (the listed
addresses get the role at sign-in or verification, **only once verified**), or
the commands below. The admin panel (`/#/dashboard/admin`, in the dashboard sidebar) can grant and revoke `admin`
and nothing else; `tests/test_admin.py` checks that `superadmin` is refused.
Removing an address from the variable does not revoke the role: use `revoke`.

```bash
python -m backend.auth.cli create-superadmin --email you@example.com
python -m backend.auth.cli list-users
python -m backend.auth.cli grant  --email x@example.com --role admin
python -m backend.auth.cli revoke --email x@example.com --role admin
python -m backend.auth.cli suspend --email x@example.com   # also kills sessions
```

The password is typed at the prompt, never passed as an argument: `--password`
lands in shell history and in the process list.

### Before deploying

```bash
python -m backend.auth.cli check-config
```

Exits non-zero when the configuration is unfit for production, so it works as a
deployment gate. It currently refuses on the development defaults, which is
correct — `COOKIE_SECURE=0` would send the session cookie over plain http.

### Retention purge — schedule it

```bash
python -m backend.auth.cli purge --dry-run   # count, delete nothing
python -m backend.auth.cli purge             # delete what is past its period
```

Applies the periods the privacy policy publishes: sign-in history (`auth_events`)
and dead sessions after 365 days, expired email tokens and never-confirmed
accounts after 30. Live sessions and active accounts are never touched. Exits 0
even when there is nothing to delete, so it can run daily from the same
scheduler as the pipeline, against the production `AI_NAPLES_DATABASE_URL`.
Nothing runs it automatically: if nobody schedules it, the policy is false.

The periods are `AI_NAPLES_*_RETENTION_DAYS` / `AI_NAPLES_PENDING_ACCOUNT_DAYS`
in `backend/auth/settings.py`, and `tests/test_privacy.py` fails if their
DEFAULTS stop matching `frontend/src/legal/dati.ts`, which is what the privacy
page shows. **Do not override them in the environment**: the test cannot see a
production variable, and the page would keep promising the default.
Spec: `docs/SPEC_PRIVACY_COOKIE.md`.

### Environment variables

Every one is listed with a comment in `.env.example`. The ones that must change
for a real deployment:

| variable | why it matters |
|---|---|
| `AI_NAPLES_SECRET_KEY` | signs emailed tokens and (derived) the access JWT; the example value is public. Rotating it kills every JWT at once |
| `AI_NAPLES_COOKIE_SECURE` | `1` behind HTTPS, or the session cookie travels in the clear |
| `AI_NAPLES_DATABASE_URL` | never a versioned file; comes from the service environment. Also where the model data lives once `GOALMODEL_STORAGE` is not `parquet` (ADR 0006) |
| `GOALMODEL_STORAGE` | `parquet` (default), `doppio`, `postgres`: where the pipeline and the API read and write the match data. See section 8 |
| `AI_NAPLES_SMTP_*` | point at a real provider instead of Mailpit |
| `AI_NAPLES_PUBLIC_URL` | builds the links inside emails — wrong value, dead links |
| `AI_NAPLES_ACCESS_TOKEN_MINUTES` | life of the access JWT, default 15, max 60: how long a revoked session still reaches the data routes (ADR 0003) |
| `AI_NAPLES_SESSION_MAX_HOURS` | absolute life of a session (the refresh token), default 24 |
| `AI_NAPLES_SUPERADMIN_EMAILS` | comma-separated addresses that become superadmin once verified. Empty: nobody does |
| `AI_NAPLES_MFA_KEY` | encrypts authenticator-app (TOTP) secrets and recovery-code hashes. **Separate from `AI_NAPLES_SECRET_KEY`** so the JWT emergency rotation does not lock app users out. Required in production; back it up with the database: losing it means every app user re-enrols. ADR 0008 |
| `AI_NAPLES_MFA_CODE_MINUTES`, `AI_NAPLES_MFA_MAX_ATTEMPTS` | the emailed 2FA code: validity (default 10) and attempts per code (default 5). ADR 0008 |
| `AI_NAPLES_GOOGLE_CLIENT_ID`, `AI_NAPLES_GOOGLE_CLIENT_SECRET` | sign in with Google (ADR 0008). Both empty: no button, routes 404. In the Google Cloud Console the authorised redirect URI is `AI_NAPLES_PUBLIC_URL` + `/api/auth/oauth/google/callback`, character for character |

### Migrations

```bash
alembic -c alembic.ini upgrade head            # apply
alembic -c alembic.ini revision --autogenerate -m "what changed"
alembic -c alembic.ini check                   # do models and schema still agree?
alembic -c alembic.ini downgrade -1            # step back one
```

`env.py` filters out tables this project does not own, so `--autogenerate`
never proposes dropping something that merely lives in the same database.

### What is gated

Every data route needs a session. `/api/health` does not, deliberately: a
monitor that must authenticate reports the wrong thing exactly when
authentication is what broke.

`/api/picks` and `/api/selections` additionally require `picks:read`, so phase 4
can sell them without touching anything else.

### Running the tests

Database tests skip with a usable message when the containers are down, rather
than failing as if the code were broken:

```bash
pytest                                  # everything
pytest -m requires_db                   # only the ones that need Postgres
pytest -m "not requires_db"             # nothing that needs containers
```
