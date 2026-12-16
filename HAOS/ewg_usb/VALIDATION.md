# Ověření EWG7 USB Meter 0.3.1

Verze 0.3.2 nemění kód doplňku, jen připíná základní obraz kontejneru.
Výsledky níže proto platí i pro ni. Testy a sestavení kontejneru teď
po každé změně spouští GitHub Actions.

Kontrola proběhla 12. 12. 2026 ve Windows s Pythonem 3.12.16.
Všech 56 testů doplňku prošlo. Mimo instalační balíček prošlo ještě
šest testů samostatného nástroje `Odchyt/ewg_probe.py`.

## Co lze ověřit bez zařízení

Ve složce `ewg_usb` spusťte `python -B -m unittest discover -s tests`.
Testy používají dočasné adresáře a simulují Supervisor, USB i MQTT.

| Kontrola | Výsledek |
|---|---|
| Obnova MQTT a start HA v průběhu blokujícího čtení USB | Obě očekávané energetické dávky i přechod VT → NT doručeny simulovanému klientovi. |
| Odmítnutí nového tarifu klientem MQTT | Původní stav zneplatněn. Opakování bez posunu hranice 180 sekund. |
| Odmítnutí energie, novější vzorek, odpojení | Odeslání až po zápisu čítačů. Staré pokusy se po obnově neopakují. |
| Odmítnutí dostupnosti jedné veličiny při připojení | Online stav doplňku počká na přijetí všech šesti stavů do fronty. |
| Poškozená či chybějící identita s uloženými čítači | Start se zastaví a původní soubor zůstane beze změny. |
| Nová instalace a restart před první dávkou | Prázdný stav i uložená identita bez první dávky se načtou správně. |
| Vadný datový typ doprovodného pole | Měřicí skupina se odmítne ještě před spárováním. |
| Selhání závěrečného zápisu diagnostiky | Stav „chyba zápisu“. Limit souboru se měří v bajtech. |

Původních 45 testů zahrnuje také převody jednotek, poklesy čítačů,
sloučení zápisů, selhání disku, obnovu USB, časová omezení, zpracování
neúplných rámců, kontrolu konfigurace služby MQTT a ukončení doplňku.

## Přehrání původních podkladů EVA

Každý log se četl zvlášť s novým stavem. Oba dekodéry se shodly v počtu
platných paketů i odmítnutých řádků. Tarify v tabulce počítá pouze doplněk.

| Soubor | Platné pakety | Odmítnuté řádky | Tarify přijaté po spárování |
|---|---:|---:|---|
| ewg-usb-boot.log | 29 | 1 | 3× NT |
| log(1).txt | 97 | 0 | 12× VT |
| log_2.txt | 143 | 0 | 17× VT |
| log_3.txt | 25 | 0 | 3× VT |
| log_4.txt | 51 | 0 | 6× VT |
| log_5.txt | 40 | 0 | 5× NT |
| Celkem | 385 | 1 | 38× VT, 8× NT |

První řádek bootovacího logu obsahuje dvě spojené zprávy s neúplným
začátkem. Vynechává se celý. V log_2 přišel první tarif před první úplnou
skupinou měření, která určuje senzor. Doplněk jej správně nepoužil.

Dva odchyty JSONL ze 7. 9. 2026 obsahují číselná pole. Po přehrání
odpovídají koncové stavy původním výsledkům. Bez hodnoty pole 22 doplněk
nevytvořil tarif.

| Začátek UTC | Pakety | Odběr kWh | Dodávka kWh | VT kWh | NT kWh |
|---|---:|---:|---:|---:|---:|
| 13:47 | 81 | 3454,268 | 6,407 | 1567,416 | 1886,852 |
| 14:17 | 16 | 3454,322 | 6,407 | 1567,469 | 1886,852 |

## Kompatibilita s 0.3.0

Pro tutéž uloženou identitu bylo porovnáno všech 24 konfigurací MQTT
discovery. Jediným rozdílem je `device.sw_version`. Zůstává 10 standardně
povolených a 14 volitelných entit. Obě verze přečetly tentýž platný stav.
V souborech `config.yaml` a `Dockerfile` se změnilo pouze číslo verze.
Soubor `examples/ewg7_energy.yaml` je shodný s předchozím vydáním.

## Co ověřit při nasazení

Sestavení Dockeru, komunikace se skutečným Mosquittem, spuštění na
Raspberry Pi a fyzické USB nebyly součástí tohoto testu. Synchronizace
adresáře pro Linux byla ověřena simulací pořadí operací.

1. Před aktualizací zálohujte doplněk včetně jeho dat.
2. Po sestavení ověřte v HA verzi 0.3.1, stav USB „připojeno“ a po příjmu
   obou skupin stav měření „čerstvá“.
3. Porovnejte odběr a tarify se skutečným elektroměrem. Ověřte návaznost
   grafů a sledujte první přirozený přechod VT ↔ NT.
4. Pokud máte důvod k návratu, ponechte uloženou identitu a čítače.
   Původní ZIP 0.3.0 zůstává k dispozici. Historické čítače nepřepisujte
   starší zálohou bez kontroly novějších hodnot.
