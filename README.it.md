# Android Browser Bridge

[English](README.md) · [Guida rapida](docs/QUICKSTART.en.md) · [Guida Firefox](docs/FIREFOX.md) · [Privacy](PRIVACY.md) · [Note di rilascio](RELEASE_NOTES.md)

**Controlla il tuo Firefox per Android dagli agenti MCP su Linux (Claude Code, Codex, OpenCode) tramite HTTPS diretto in uscita — senza ADB, senza root, senza VPN obbligatoria e senza relay cloud.**

Ogni utente esegue il proprio broker Python leggero sul proprio server o PC Linux e abbina il browser con un codice monouso di consenso esplicito (`BB1.…`). Il traffico viaggia direttamente tra Firefox su Android e gli endpoint Linux autorizzati. Fino a 16 server indipendenti possono collegarsi contemporaneamente allo stesso Firefox, ciascuno con la propria scheda di stato, pausa individuale e revoca.

![Interfaccia di connessione Browser Bridge](docs/images/connections-desktop-it.png)

*Interfaccia reale dell'estensione renderizzata con voci dimostrative, non dati utente. [Anteprima mobile](docs/images/connections-mobile-it.png).*

---

## Installazione e stato Mozilla AMO (`v1.0.6`)

* **Stato release e AMO:** Il pacchetto XPI `v1.0.6` supera `web-ext lint` ed è predisposto per la firma e la revisione su Mozilla Add-ons (vedi [AMO_SUBMISSION.md](docs/AMO_SUBMISSION.md)). Finché l'artifact firmato da Mozilla non è pubblicato, Firefox stabile per Android non installa XPI non firmati.
* **Come provarlo subito:**
  1. **Profilo isolato su Firefox desktop:** Esegui `python3 test_firefox.py` oppure carica l'XPI in un profilo Firefox desktop dedicato per provare lo stack MCP + WebExtension senza toccare il tuo profilo personale.
  2. **Firefox Nightly per Android / collezione personalizzata:** Installa [Firefox Nightly per Android](docs/FIREFOX.md), attiva il menu sviluppatore (tocca 5 volte il logo in *Impostazioni → Informazioni su Firefox*), imposta `xpinstall.signatures.required` a `false` in `about:config` e installa `android-browser-bridge.xpi` dalla [release v1.0.6](https://github.com/tedin7/android-browser-bridge/releases/tag/v1.0.6).
  3. **Companion Android opzionale (`0.2.6-experimental`):** Per interazioni native fuori dalle schede del browser (avvio app, dialoghi di sistema, condivisione esplicita di URL/testo/file), vedi [companion/README.md](companion/README.md).

---

## Architettura

```mermaid
flowchart LR
    MCP["Client MCP (stdio)<br/>Claude Code · Codex · OpenCode"] <--> BRK["Broker Linux (bridge.py)<br/>Code · Lease · Redaction"]
    BRK <-- "HTTPS in uscita (Pairing BB1)" --> EXT["WebExtension Firefox Android<br/>DOM · Frame · WebMCP"]
    BRK <-. "HTTPS in uscita opzionale" .-> CMP["Companion Android (Kotlin)<br/>AccessibilityService · Intent"]
```

* **Solo connessioni in uscita da Android:** Firefox interroga il broker via HTTPS (o HTTP su LAN fidata). Nessuna porta in entrata su Android, nessun cavo USB e nessun demone ADB.
* **Multi-server:** Un solo Firefox gestisce fino a 16 server indipendenti tramite codici `BB1.…` distinti ([MULTICLIENT.md](docs/MULTICLIENT.md)).
* **Zero dipendenze Python esterne:** Il broker usa solo la libreria standard di Python 3.10+ ed è distribuibile come singolo file `android-browser-mcp.pyz`.

---

## Avvio rapido

### 1. Installa il broker MCP su Linux

Richiede Python 3.10+ (nessuna libreria esterna, nessun permesso root).

```sh
git clone https://github.com/tedin7/android-browser-bridge.git
cd android-browser-bridge

# Configura automaticamente Codex CLI e/o Claude Code:
python3 install.py --codex --claude
```

Oppure installa e stampa il blocco MCP per un endpoint LAN o HTTPS:

```sh
python3 install.py --listen 0.0.0.0 --url http://192.168.1.10:8766
```

Guide dettagliate: [Claude Code](docs/CLAUDE_CODE.md) · [Codex CLI](docs/CODEX.md) · [Installazione tramite LLM](docs/INSTALL_WITH_LLM.md) · [Reti e HTTPS](docs/NETWORKING.md) · [Sempre attivo (systemd/tunnel)](docs/ALWAYS_ON.md).

### 2. Abbina Firefox

1. Chiedi al tuo assistente MCP di eseguire `browser_pair` (es. `{"device": "telefono"}`) per generare un codice monouso `BB1.…` valido 5 minuti.
2. In Firefox apri **Estensioni → Browser Bridge → Aggiungi un collegamento**.
3. Incolla il codice `BB1.…`, assegna un nome al server, seleziona **Autorizzo questo collegamento** e tocca **Collega questo browser**.
4. Attendi lo stato **Collegato** e chiedi all'assistente di leggere schede, navigare o eseguire flussi.

---

## Sicurezza e limiti principali

* **Consenso esplicito e revoca:** Nessun server può collegarsi senza l'inserimento manuale del codice `BB1.…` e la conferma nell'interfaccia dell'estensione. Puoi mettere in pausa ogni server singolarmente, usare **Pausa tutti** come kill switch globale, oppure revocare il token da Linux con `browser_revoke`.
* **Isolamento credenziali (`secret_fill`):** I segreti locali vengono risolti sul broker Linux da file/variabili con permessi `0600` e compilati nei campi senza esporre i valori in chiaro al modello o nei log.
* **Avvertenze importanti:** Tutti i server abbinati condividono le stesse schede e sessioni autenticate di Firefox (non è una sandbox per singolo server). Il contenuto delle pagine web è input non attendibile (rischio prompt injection) e Android può sospendere Firefox in background.

---

## Documentazione e link

* [Release v1.0.6](https://github.com/tedin7/android-browser-bridge/releases/tag/v1.0.6) · [Download XPI](https://github.com/tedin7/android-browser-bridge/releases/download/v1.0.6/android-browser-bridge.xpi)
* [Efficienza token e delta](docs/TOKEN_EFFICIENCY.md) · [Audit layout desktop](docs/DESKTOP_AUDIT.md) · [Input canvas e giochi](docs/GAME_INPUT.md)
* [Risultati verificati](docs/VALIDATION.md) · [Preparazione firma Mozilla AMO](docs/AMO_SUBMISSION.md) · [Roadmap 1.0](docs/RUNTIME_1_0_ROADMAP.md)
* Licenza MIT.
