# 0.3.2

- Beze změny chování. Kód čtení, MQTT témata, entity, jejich identifikátory
  a soubor `/data/meter_state.json` jsou stejné jako v 0.3.1.
- Základní obraz je pevně `ghcr.io/home-assistant/base:3.24-2026.11.1`
  místo `latest`. Stejný ZIP se tak sestaví vždy stejně.
- Návod pro opravy z 0.3.1 přesunut z DOCS.md sem. Doplněno, jak aktualizovat
  bez ztráty entit, a doporučení zapnout Watchdog.

# 0.3.1

- Po obnovení MQTT nebo startu Home Assistantu během čekání na USB se první
  nová dávka zpracuje až po vymazání starých hodnot.
- Když MQTT klient odmítne stav, doplněk zneplatní starou hodnotu a zkusí
  odeslat nejnovější vzorek znovu. Platnost se počítá od příjmu přes USB.
  Po obnově spojení se nejdřív nastaví dostupnost všech šesti hodnot.
- Doplněk odmítne poškozenou identitu i čítače bez přiřazeného senzoru.
  Původní stav zachová a do logu uvede konkrétní důvod zastavení.
- Dekodér kontroluje číselný typ i u doprovodných polí měřicí skupiny.
  Selhání posledního zápisu diagnostiky se zobrazí jako chyba.
- Offline testy lze spustit také ve Windows. Na HAOS zůstala zachována
  synchronizace souboru i adresáře a ochrana proti symbolickým odkazům.
- Všech 24 entit, formát uložených dat, MQTT témata a volby doplňku zůstávají.
- Klient MQTT může odmítnout odeslat stav. Pak doplněk požádá o označení
  hodnoty jako nedostupné. Další pokus proběhne nejdříve za dvě sekundy.
  Pro každou hodnotu čeká v paměti nejvýše jeden vzorek, novější ho nahradí.
  Při výpadku USB, obnově MQTT, startu HA nebo po 180 sekundách od příjmu se
  starý vzorek zahodí. Čítače se i při opakovaném odeslání nejprve ukládají na disk.

# 0.3.0

- Nový MQTT senzor „Aktuální tarif“: pole 22 T2 → VT, T3 → NT.
- Samostatná čerstvost tarifu (180 s), bez odhadování z čítačů či hodin.
  Při jiném kódu „neznámý“, při výpadku „nedostupný“, po obnově nový příjem.
- Tarif se předává okamžitě, také při nulovém odběru; změny se vypisují do logu.
- Zachováno všech 22 entit předchozí verze i jejich identifikátory a historie.
- Opraveno opakování MQTT oznámení dostupnosti při odmítnutí frontou.
- Opraveno uzavírání diagnostiky při chybě zahajovacího zápisu a uzavírání všech
  prostředků při souběžné chybě disku/USB. Bez potvrzeného offline stavu se při
  ukončení neposílá čistý MQTT DISCONNECT, aby se zachoval Last Will.
- Přesnější kontrola struktury interní konfigurace MQTT, portu a příznaku TLS.
- Tarif nepřidává zápisy na disk. Podrobný čas příjmu tarifu je standardně zakázaný.

# 0.2.0

- Společný zápis energetických čítačů v okně 15 sekund; čítače se stále ukládají
  atomicky a synchronně před publikací do MQTT. Výkon se předává okamžitě.
- Nezměněné čítače nevyvolávají zápis na disk; přesto se posílá čerstvá hodnota
  pro správnou dostupnost senzorů při nulové spotřebě.
- Zachovány všechny původní identifikátory, názvy, témata, jednotky a mapování.
- Samostatné vyhodnocení dostupnosti každého měření, okamžité zneplatnění při
  ztrátě USB/startu EWG7, nové měření po obnově MQTT/startu HA.
- Souhrnné logy standardně po 15 minutách místo jedné minuty; vypnutí hodnotou 0.
- Čtení bez aktivního čekání, 2sekundový blokující timeout; pevně omezené buffery.
- Diagnostika USB, úplnosti dat a verze doplňku; další čítače a časy příjmu
  jednotlivých měření standardně zakázané v HA.
- Volitelný anonymizovaný záznam na nejvýše 30 minut / 1 MiB, standardně vypnutý.
- Menší finální obraz bez pip/setuptools a bez zapisování Python bytecode.
- Volitelný HA package pro denní a měsíční odběr celkem, VT a NT.

# 0.1.1

- Spouštění Pythonu přes s6 with-contenv zachovává přístup k SUPERVISOR_TOKEN.
- Konkrétní diagnostika chyb interní konfigurace MQTT bez zveřejnění hesel.

# 0.1.0

- První lokální instalační verze pro Raspberry Pi 5 / HAOS.
- Pět měřicích senzorů, diagnostický čas, automatické MQTT přihlášení a discovery.
- Obnova USB/MQTT, čerstvost jednotlivých měření, persistentní ochrana čítačů.
- Mapování založené na dodaných záznamech EWG7 a fotografiích XT211.
