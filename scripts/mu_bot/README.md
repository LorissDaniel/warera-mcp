# mu_bot: ricognizioni per i contratti mercenari

Bot Discord della MU. Prima di chiedere un contratto, un comandante apre una
**ricognizione** su una battaglia; i membri aderiscono con un bottone e il messaggio
mostra la stima di danni di ogni aderente e il totale: burst, fino a fine pillola e fino a
fine round. Il modello di danno è quello di [`mu_damage`](../mu_damage/README.md),
validato sugli hit reali e allineato a intel.warera.wiki.

## Comandi

| Comando | Chi | Cosa fa |
|---|---|---|
| `/ricognizione` | comandanti | Apre una ricognizione nel canale, passo per passo (sotto). |
| `/stima` | comandanti | Stessi passi, ma è una stima privata (solo tu la vedi) di tutta la MU, senza aprire una ricognizione. |
| `/collega account` | tutti | Collega il tuo Discord al tuo account WarEra: username o link del profilo. Solo membri della MU. |
| `/scollega [utente]` | tutti; per gli altri solo i comandanti | Toglie un collegamento. |

**Comandanti**: chi ha uno dei ruoli in `LEADER_ROLE_IDS`, oppure il permesso
"Gestisci server".

**Passo per passo**: il comando non ha parametri; il bot risponde con un messaggio
privato che chiede una cosa alla volta.

1. **Battaglia**: menu a tendina con le battaglie attive in cui la nazione della MU
   (l'Italia) ha dato un **ordine di battaglia**, dalla più recente. Per ognuna: lato
   dell'ordine (attacco o difesa), tipo e punteggio del round. Al massimo 25 voci. Per una
   battaglia senza ordine c'è il bottone **Altra battaglia**: si incolla il link o l'id.
2. **Bonus** (e, per la ricognizione, una **nota** facoltativa): si apre una finestrella; il
   bonus è il totale "Danni bonus" letto in gioco per il nostro lato, da 0 a 135 (accetta
   `42`, `42%`, `42,5`).
3. **Conferma**: riepilogo e **Apri ricognizione** o **Calcola stima**.

Il cibo non si sceglie: la stima usa sempre cookedFish (pesce, 20% di salute).

In ogni passo c'è **Annulla**; dal passo 2 si può cambiare battaglia o bonus. Se non si
completa entro 10 minuti, la procedura scade.

**Una ricognizione alla volta**: finché quella aperta non viene chiusa, non se ne può
aprire un'altra; il bot risponde con il link a quella aperta.

## Bottoni sul messaggio

- **Aderisco**: entri nella ricognizione. La prima volta il bot chiede il tuo username
  WarEra e ti collega; il collegamento resta per le volte successive.
- **Ritiro**: togli la tua adesione.
- **Aggiorna**: ricalcola subito (al massimo una volta ogni 30 s).
- **Chiudi**: chi l'ha aperta o un comandante. Congela la stima finale e toglie i bottoni.

La stima si aggiorna anche da sola: pochi secondi dopo ogni adesione o ritiro (i clic
ravvicinati vengono raggruppati) e ogni 10 minuti, perché salute, pillole e tempo di fine
round cambiano da soli.

Il messaggio resta **in fondo al canale**: quando sotto la ricognizione aperta si
accumulano 15 messaggi di altri (`BUMP_AFTER_MESSAGES` in `bot.py`), il bot la ripubblica
in fondo con gli stessi dati e bottoni e cancella quella vecchia. La copia non pinga di
nuovo il ruolo e le adesioni restano, perché stanno nel database. Per contare, il bot
riceve gli eventi dei messaggi del canale (intent `guild_messages`, non privilegiato), ma
non ne legge il testo. I link al messaggio vecchio, come quello mostrato a chi ha aperto
la ricognizione, dopo la ripubblicazione non portano più al messaggio.

Il collegamento Discord ↔ WarEra è **sulla fiducia**: il bot controlla solo che lo
username sia un membro della MU e che non sia già collegato a un altro Discord. Se
qualcuno sbaglia, un comandante usa `/scollega @utente`.

## Cosa mostra il messaggio

- battaglia ("Tunisia → Sfax (Libya)"), bonus, cibo, tempo a fine round (il più breve dei
  due lati, per prudenza) e punteggio;
- una riga per aderente: ore di pillola rimaste, burst, fino a fine pillola, fino a fine
  round (`*` se la pillola finisce prima del round: si conta solo fino a lì);
- totali degli aderenti;
- **pillati che non hanno aderito**: un solo totale (burst, fino a fine pillola, fino a
  fine round) dei membri della MU con la pillola attiva che non hanno premuto Aderisco,
  senza dettaglio per player;
- esclusi perché in debuff (i danni in debuff non si contano), con il tempo che manca;
- avvisi: inattivo da più di 24 h, cittadinanza diversa dalla MU (il bonus inserito può
  non valere per lui), profili non letti.

## 1. Creare il bot su Discord

1. <https://discord.com/developers/applications> → **New Application** → nome (es.
   "Okami Recon").
2. **Bot** → **Reset Token** → copia il token: va solo nel file `.env`, mai in chat o nel
   repository. Lascia **spenti** tutti i "Privileged Gateway Intents": non servono.
3. **OAuth2 → URL Generator**: scope `bot` e `applications.commands`; permessi
   **View Channels**, **Send Messages**, **Embed Links**. Se il ruolo da menzionare
   all'apertura non è "menzionabile da tutti", aggiungi anche **Mention Everyone**
   (serve solo per menzionare quel ruolo; il bot non menziona mai @everyone).
4. Apri l'URL generato e invita il bot nel server.
5. Su Discord attiva **Impostazioni → Avanzate → Modalità sviluppatore**, poi tasto destro
   → "Copia ID" su server e ruoli per riempire il `.env`.

## 2. Configurazione

Copia `.env.example` in `.env` nella cartella da cui avvii il bot e compila:

| Variabile | |
|---|---|
| `DISCORD_TOKEN` | token del bot (obbligatorio) |
| `MU_ID` | id della MU (obbligatorio) |
| `GUILD_ID` | id del server: i comandi compaiono subito invece che fino a un'ora dopo |
| `LEADER_ROLE_IDS` | id dei ruoli comandanti, separati da virgola |
| `PING_ROLE_ID` | ruolo menzionato quando si apre una ricognizione (facoltativo) |
| `DB_PATH` | file SQLite, predefinito `mu_bot.db` |

```bash
chmod 600 .env
```

Il bot non usa API key WarEra: tutte le letture sono pubbliche e anonime. Fa solo
connessioni in uscita (Discord e api2.warera.io), quindi non serve aprire porte.

## 3. Avvio in locale

Dalla cartella `scripts`, con Python 3.11 o più recente:

```bash
uv venv --python 3.11 .venv-bot && uv pip install --python .venv-bot/bin/python -r mu_bot/requirements.txt
```

```bash
.venv-bot/bin/python -m mu_bot
```

Test:

```bash
.venv-bot/bin/python -m pytest mu_bot mu_damage -q
```

## 4. Raspberry Pi

**Non ancora provato su un Raspberry.** Indicazioni:

- **Pi Zero 2 W** consigliato. Il Pi Zero W (primo modello) è ARMv6 a 512 MB: il bot sta in
  memoria (qualche decina di MB), ma ogni dipendenza compilata deve esistere come wheel
  ARMv6. Con Raspberry Pi OS 32 bit, pip usa piwheels.org, che di solito le fornisce;
  se una manca, la compilazione sul Zero W è molto lenta.
- Raspberry Pi OS Lite (Bookworm) ha già Python 3.11.

```bash
sudo apt install -y python3-venv
```

```bash
mkdir -p ~/mu-bot && cd ~/mu-bot
```

Copia nella cartella `~/mu-bot` le cartelle `mu_damage` e `mu_bot` (per esempio con
`scp -r`) e il tuo `.env`, poi:

```bash
python3 -m venv .venv && .venv/bin/pip install -r mu_bot/requirements.txt
```

```bash
.venv/bin/python -m mu_bot
```

Per lasciarlo sempre acceso, usa il servizio systemd in [`mu-bot.service`](mu-bot.service)
(adatta utente e percorsi):

```bash
sudo cp mu_bot/mu-bot.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now mu-bot
```

```bash
journalctl -u mu-bot -f
```

Lo stato (collegamenti e ricognizioni) è tutto in `mu_bot.db`: copialo per un backup.

## Limiti noti

- Il bonus battaglia si inserisce a mano: dai dati pubblici non si ricostruisce con
  precisione (vedi il README di `mu_damage`).
- Si assume che ognuno abbia cibo e munizioni a sufficienza: l'inventario non è leggibile
  senza il login del giocatore.
- Il bot serve una sola MU e un solo server.
- Il menu mostra solo le battaglie con un ordine dell'Italia; le altre (anche quelle in
  cui l'Italia combatte senza ordine) si scelgono con **Altra battaglia** incollando il link.
- Il totale dei pillati che non hanno aderito legge a ogni aggiornamento i profili di tutta
  la MU, non solo degli aderenti.
