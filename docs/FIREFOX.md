# Estensione Firefox Android

## Stato attuale

Il pacchetto `v1.0.6` supera `web-ext lint` ed è predisposto per la firma e la
revisione su Mozilla Add-ons (AMO). Finché l'artifact firmato su AMO non viene
pubblicato, l'XPI nella release GitHub resta non firmato e non può essere
installato direttamente su Firefox stabile per Android.

**Download diretto dell'estensione (`v1.0.6`):**
https://github.com/tedin7/android-browser-bridge/releases/download/v1.0.6/android-browser-bridge.xpi

**Release `v1.0.6` con pacchetto MCP e sorgenti:**
https://github.com/tedin7/android-browser-bridge/releases/tag/v1.0.6

Versioni minime: Firefox desktop 140, Firefox Android 142. Il manifest dichiara i
tipi di dati trasferiti e la pagina di configurazione spiega il consenso al
controllo. La privacy policy è [PRIVACY.md](../PRIVACY.md).

## Opzioni di installazione immediate

1. **Profilo isolato su Firefox desktop (test locale rapido):** Esegui
   `python3 test_firefox.py` oppure carica `android-browser-bridge.xpi` in un
   profilo Firefox desktop isolato (via `about:debugging` → *Carica componente
   aggiuntivo temporaneo*, oppure con `xpinstall.signatures.required=false` su
   Firefox Developer Edition / Nightly) senza toccare il tuo profilo personale.
2. **Firefox Nightly per Android (o collezione AMO personalizzata):** Segui i
   passaggi nella sezione *Prova con Firefox Nightly* qui sotto per installare
   l'XPI su dispositivo Android reale in attesa della firma AMO.
3. **Installazione dallo store Mozilla Add-ons (quando pubblicata):** Una volta
   completata la firma e la pubblicazione su AMO, l'utente potrà installare
   l'estensione direttamente da Firefox stabile per Android con un clic, senza
   Nightly né modifiche a `about:config`.

## Installazione facile dallo store Mozilla Add-ons

**Scheda di questa estensione nello store: in preparazione / revisione AMO.** Non
c'è ancora un URL AMO pubblico da fornire per Browser Bridge in questa release.
Il download GitHub qui sopra è il pacchetto `v1.0.6` pre-firma, non la scheda
dello store.

Quando sarà pubblicata e dichiarata compatibile con Android, l'utente dovrà
aprire il suo link AMO in Firefox Android, premere Aggiungi a Firefox e accettare
i permessi. Poi aprirà Browser Bridge e incollerà il codice BB1 generato dal suo
MCP. Non dovrà usare Nightly o modificare le verifiche delle firme.

Il maintainer deve pubblicare l'URL effettivo della scheda AMO qui e nel README
solo dopo averlo verificato; non costruire un URL presunto a partire dal nome.

Per utenti finali, la strada semplice sarà installazione da Mozilla Add-ons
o XPI firmato. La firma richiede l'account Mozilla del publisher; non è inclusa
nel processo di build.

## Prova con Firefox Nightly

1. Installa Firefox Nightly per Android da una fonte Mozilla ufficiale.
2. Scarica `android-browser-bridge.xpi` dalla release GitHub `v1.0.6` del progetto.
3. Per testare questo XPI non firmato, apri `about:config` in Nightly e imposta
   `xpinstall.signatures.required` a `false`, se necessario per la tua versione.
4. Apri Impostazioni → Informazioni su Firefox; tocca il logo cinque volte.
5. Torna alle impostazioni → Installa estensione da file e seleziona l'XPI.
6. Conferma i permessi solo se desideri consentire al tuo Linux il controllo
   delle pagine. Le impostazioni dell'estensione si aprono dopo l'installazione.
7. Dal tuo assistente Linux chiama `browser_pair`, ad esempio con
   `{"device":"my-phone"}`. Incolla la stringa `BB1.…` nell'estensione.
8. Premi **Aggiungi un collegamento**, dai un nome al collegamento e autorizza il controllo.
   Il codice vale cinque minuti; attendi lo stato **Collegato**.
9. Ripeti con un altro codice per aggiungere un server indipendente. Puoi mettere
   in pausa ogni server oppure tutti insieme. L’aggiornamento mantiene il vecchio
   collegamento, senza ripetere il primo abbinamento.

Non servono ADB, root, Termux o un'app VPN sul dispositivo Android.
Non usare le impostazioni per estensioni non firmate come istruzione di
installazione per utenti finali: la release stabile va firmata.

## Disabilitare o revocare

Disabilita il controllo nelle impostazioni dell'estensione, oppure rimuovila.
Dal Linux puoi chiamare `browser_revoke` con il nome del dispositivo:
la credenziale non sarà più accettata. Un'azione già in esecuzione non può
essere annullata dalla revoca.

## Limiti del controllo

Funziona sulle pagine HTTP(S), nei limiti dei permessi Firefox. Non controlla
le altre app Android, l'interfaccia del browser o le pagine interne protette.
Gli iframe HTTP(S) accessibili possono essere indirizzati tramite frameId;
gli shadow root chiusi non sono gestiti direttamente. Alcuni
siti richiedono gesti reali dell'utente e possono rifiutare clic sintetici.

Android può sospendere Firefox in background o a schermo bloccato: riaprilo
per riprendere. Non è garantita l'operatività continua 24/7.

## Firma e pubblicazione per il maintainer

Prima della firma: eseguire test reali su Android, definire la privacy policy
e la dichiarazione dei dati trasferiti, verificare i requisiti AMO correnti.
Creare un pacchetto con `python3 build.py` (verificando `web-ext lint`), poi
sottoporlo a Mozilla AMO come listed o unlisted. Distribuire l'XPI firmato
risultante, non rinominare l'XPI non firmato come se fosse stato approvato. Non
pubblicare token o credenziali.

Per la pubblicazione dallo store: accedi a
https://addons.mozilla.org/developers/addon/submit/distribution,
scegli la distribuzione su addons.mozilla.org, carica il pacchetto e completa
scheda, compatibilità Android, dichiarazioni dei dati e privacy policy. Attendi
firma/review secondo il flusso Mozilla; solo allora aggiungi il link pubblico
della scheda alle istruzioni. Il progetto non ha eseguito questa pubblicazione.

Riferimenti Mozilla:
- https://extensionworkshop.com/documentation/publish/install-self-distributed/
- https://extensionworkshop.com/documentation/develop/choosing-a-firefox-version-for-extension-development/
- https://extensionworkshop.com/documentation/publish/submitting-an-add-on/

## Aggiornamento mantenendo il collegamento

Installa il nuovo XPI dallo stesso percorso usato per il primo pacchetto, senza
rimuovere prima l’estensione. L’ID resta uguale e le impostazioni di abbinamento
sono conservate da Firefox. Accetta le nuove autorizzazioni soltanto se vuoi
abilitare iframe e screenshot; apri Browser Bridge e verifica il controllo attivo.
Se una scheda aperta prima dell’aggiornamento non risponde, ricaricala.

L’estensione 0.2.1 con MCP 0.2.2 ha superato sul tablet Android tutte le 30
operazioni, incluse pagine in parallelo, ricerca dei controlli e screenshot.
L’aggiornamento MCP avviene sul Linux e non richiede reinstallare l’estensione
quando cambiano solo i componenti server. Vedi [VALIDATION.md](VALIDATION.md) per
risultati e limiti verificati.


## Pagina di prova persistente

Con il broker 1.0 in esecuzione, apri `/fixture` sul suo indirizzo raggiungibile
**dal tablet**, per esempio `http://127.0.0.1:8766/fixture` solo quando il broker
è sul tablet stesso. La fixture è inclusa nel broker: non richiede un secondo
server temporaneo. Se il browser mostra “Unable to connect”, verifica prima che
il broker risponda su `/health`. Una pagina di errore interna Firefox può
impedire la lettura MCP con “Missing host permission”; dopo aver ripristinato
il server, ricarica una sola volta e verifica il documento caricato.
