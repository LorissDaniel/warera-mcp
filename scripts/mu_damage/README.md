# mu_damage: stima del danno di una MU (fase 0 del bot contratti)

Script autonomo: legge solo dati pubblici da `api2.warera.io` con GET anonimi, senza
chiave API (nessuna delle letture la richiede). Non usa il server MCP.

```bash
cd scripts
../.venv/bin/python -m mu_damage estimate --mu <id MU>
../.venv/bin/python -m mu_damage estimate --mu <id MU> --bonus 105 --battle <id battaglia>
../.venv/bin/python -m mu_damage estimate --mu <id MU> --bonus 105 --food bread
../.venv/bin/python -m mu_damage validate --rounds 3 --interval 90 --save campione.json
../.venv/bin/python -m pytest mu_damage -q
```

## Modello (`model.py`)

| Grandezza | Formula | Fonte |
| --- | --- | --- |
| Attacco | (skill + arma + overflow precisione) × munizioni × pillola × grado | coincide con `attack.total` del profilo |
| Danno atteso per hit | attacco × (1 + bonus battaglia) × [p·(1 + c·cd) + (1 − p)·0,5] | p = precisione, c = prob. critico, cd = danni critici |
| Salute per hit | 10 × (1 − armatura eff.) × (1 − schivata eff.) | eff. = v / (v + 40), dal profilo |
| Burst | (salute attuale + fame intera × cibo % × salute max) / salute per hit | |
| Fino a fine pillola | (salute + ore × rigenerazione + (fame + ore × rigenerazione) intera × cibo % × salute max) / salute per hit | rigenerazione 10%/h di salute e fame |
| Fino a fine round (`--battle`) | come sopra sulle ore che mancano a fine round; per chi è pillato solo fino a fine pillola se arriva prima (segnato con `*`) | tempi di fine round sotto, coincidono con la UI |

Cibo predefinito: cookedFish (20% della salute massima per pezzo), come intel.warera.wiki;
si cambia con `--food`.

Pillola: +60% per 8 h, poi −60% per 15,5 h (configurazione di gioco). La stima è sempre
sulla **situazione attuale**: nessuno prende una nuova pillola. Chi non è pillato viene
stimato sulle stesse 8 h nella colonna "fine pillola", per confronto.

**I danni in debuff non si contano.** Chi è in debuff adesso è escluso da tutte le colonne
e dai totali, ed è elencato a parte con il tempo che gli manca. Chi è pillato conta solo
fino a fine pillola: se la pillola finisce prima del round, la colonna "fine round" si
ferma lì.

### Fine round

Il round finisce quando un lato arriva a 300 punti. Ogni 2 minuti un tick assegna punti a un
lato: 1 finché nel round sono stati assegnati meno di 100 punti in tutto, poi 2, 3 da 200 e
così via (`battle.tickPoints`). La chiave è il totale dei punti già assegnati, non il
numero di tick: verificato su 24 round attivi il 2026-12-08. Per ciascun lato lo script
calcola il tempo minimo per arrivare a 300 se vincesse tutti i tick da ora, come fa la UI,
e usa **il più breve dei due**, per prudenza: la finestra più corta dà la stima più bassa.
Su Sfax il 2026-12-08 i tempi calcolati (attaccante 3h48, difensore 4h22) coincidevano
con quelli della UI.

### Bonus battaglia: si inserisce a mano

`--bonus` è il totale **"Danni bonus"** che il gioco mostra nella pagina della battaglia,
per il lato su cui si combatterà (tooltip con il dettaglio: alleanza, accordo difensivo,
ordine statale, quartier generale, resistenza…). Lo legge chi avvia la ricognizione.

Non lo calcoliamo dai dati pubblici perché non è abbastanza preciso. Tutti gli ingredienti
sono leggibili (ordini con `priority` low/medium/high = ×1/×2/×3 del 10% di configurazione,
HQ, alleanza, patti, regione), ma sugli hit raccolti la loro somma cade entro ±10% solo nel
57% dei casi. Il valore del tooltip invece è esatto: a Sfax il 2026-12-08 era
alleanza 30 + accordo difensivo 10 + ordine statale 30 + quartier generale 20 + resistenza
15 = **+105%**, il tetto (135% in rivolta).

Il bonus dipende da cittadinanza e MU di chi lo legge: lo script segnala i membri con
cittadinanza diversa da quella della MU, per cui potrebbe non valere. Senza `--bonus`
applica solo il quartier generale della MU, l'unico bonus certo, e la stima è un minimo.

## Validazione (2026-12-08, 1286 hit reali da 24 battaglie attive)

| Verifica | Atteso | Osservato |
| --- | --- | --- |
| Critico / normale, stesso player | 1,00 | 1,004 (mediana su 166 player) |
| Mancato / normale (mancato = 50%) | 1,00 | 1,006 (62 player) |
| Mancati totali (da precisione) | 169 | 163 (±26 al 95%) |
| Critici totali (da prob. critico) | 570 | 598 (±48 al 95%) |
| Variabilità del singolo hit | — | ±6% (dev. std 0,059), si annulla sulla media |
| Danno medio osservato / atteso per player | 1,00 | 1,08 (mediana): il modello tende a sottostimare di poco |
| Moltiplicatore di battaglia, senza ordini né HQ | ~1,0 | 1,06 |
| Moltiplicatore di battaglia, MU con HQ liv.4 | ≥1,20 | 1,61 (mediana): ordini e altri bonus sono la norma |

## Confronto con intel.warera.wiki (2026-12-08)

Il simulatore militare di intel.warera.wiki usa le stesse formule: danno per hit,
salute per hit con `v/(v+40)`, cibo a pezzi interi anche sulla fame rigenerata, nessun hit
se la salute non basta e non c'è cibo. Lo abbiamo verificato leggendo il suo codice
pubblico (chunk `0yz5uh4w5g9a8.js`, funzione `D`). Sui 25 membri di Brigata Okami, a parità
di bonus (+105%) e cibo (cookedFish), i totali coincidono e lo scarto massimo per player è
0,29%, dovuto all'arrotondamento di `attack.total`.

Default allineati: cibo cookedFish (20% di salute per pezzo), come intel. Con
`--food bread` (10%) il burst della stessa MU scende da circa 8,1M a 5,7M: dopo il bonus
è la leva più grande. Unica differenza: intel parte da un bonus battaglia di +60% o +80%,
noi lo facciamo inserire a mano.

## Ipotesi non verificabili dai dati pubblici

- Cibo e munizioni a sufficienza: l'inventario richiede il login del player.
- Equip e munizioni attuali usati per tutto il contratto.
- Tutta la rigenerazione viene spesa dentro la finestra.
- Il consumo di durabilità dell'equip non è modellato: un pezzo che si rompe abbassa la stima.
