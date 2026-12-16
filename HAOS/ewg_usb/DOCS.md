# EWG7 USB Meter

Lokální doplněk pro ověřenou sestavu Sagemcom XT211 (EG.D) → EOS7-HAN → rádio
→ EWG7 → USB → HAOS/MQTT. Raspberry Pi 5 používá aarch64.
Mapování vychází z vašich odchytů, fotografií elektroměru a porovnání CSV historie.
Změny jednotlivých verzí jsou v záložce Changelog.

## Aktualizace z dřívější verze

Aktualizace navazuje na dosavadní entity, historii a čítače, pokud zůstane
zachovaná složka `/addons/ewg_usb` a data doplňku. Proto:

- doplněk neodinstalovávejte a nemažte zařízení MQTT,
- neinstalujte ho znovu jako nový doplněk ani z jiného repozitáře doplňků.
  Nová instalace má prázdná data, vytvoří novou identitu a všech 24 entit
  by vzniklo znovu bez historie,
- nemažte ani nepřepisujte `/data/meter_state.json`.

1. Zálohujte doplněk včetně jeho dat. Zastavte EWG7 USB Meter.
2. Rozbalte instalační ZIP. Otevřete sdílenou složku `addons` na svém
   serveru HAOS. Ve Windows použijte `\\ADRESA_HA\addons`, na Fedoře
   `smb://ADRESA_HA/addons`. Za `ADRESA_HA` dosaďte název nebo IP svého serveru.
3. Přepište obsah původní složky `ewg_usb` novou složkou z archivu.
   Správná cesta je `/addons/ewg_usb/config.yaml`, nikoli dvakrát vnořená složka.
4. V HA otevřete obchod doplňků/aplikací → ⋮ → Zkontrolovat aktualizace.
   U EWG7 USB Meter zvolte Aktualizovat. Sestavení potřebuje internet.
5. V konfiguraci ponechte svou dosavadní USB cestu. Výchozí nové volby:

   ```yaml
   status_log_minutes: 15
   diagnostic_capture_minutes: 0
   ```

   Pokud uložená konfigurace obsahuje jen `serial_port`, program použije
   stejné výchozí hodnoty i bez ručního doplnění těchto voleb.
6. Spusťte doplněk. Do přibližně 90 sekund mají přijít měření; kvůli spojení
   zápisů mohou energetické čítače následovat o dalších přibližně 15 sekund.
7. U MQTT zařízení zkontrolujte pět původních senzorů a diagnostiku
   USB spojení / Stav měření / Verze doplňku. Stav měření má být „čerstvá“.
   Senzor „Aktuální tarif“ má zobrazovat VT nebo NT. V logu je
   při prvním příjmu například `Aktuální tarif: VT.`.
   Při bezproblémovém provozu se další souhrnný řádek logu objeví až za 15 minut.
8. Na stránce doplňku zapněte Spouštět při startu, pokud chcete automatický
   start po zapnutí Raspberry Pi. Doporučujeme zapnout také Watchdog: když
   doplněk neočekávaně skončí, Home Assistant ho sám znovu spustí.
   Nastavení existující instalace se aktualizací nemění.

Identita zařízení, unique_id senzorů, jejich názvy, MQTT témata a energetické
čítače se zachovávají. Tím aktualizace zachová vazbu na stávající historii,
automatizace i grafy. Není potřeba měnit broker nebo přihlašovací údaje.
Při změně samotného elektroměru/EOS7-HAN je potřeba samostatná migrace;
ochranou uložené identity se jiný senzor záměrně ignoruje.

Pokud doplněk ohlásí neplatný `/data/meter_state.json`, zachovejte soubor
a zkontrolujte zálohu stejného elektroměru. Vymazáním souboru by se vytvořila
nová identita. Při chybě zápisu diagnostiky se stav označí jako „chyba zápisu“,
i když se problém projeví až při zavření souboru.

## Aktuální tarif

Nový senzor „Aktuální tarif“ čte přímo textové pole 22 přijatého paketu:

| Pole 22 | Stav v HA |
|---|---|
| T2 | VT |
| T3 | NT |
| Jiný kód | neznámý |
| Bez nového paketu po 180 s | nedostupný |

Mapování bylo podloženo vašimi původními odchyty (T2 se shoduje s růstem VT,
T3 s růstem NT), značením XT211 a vaším potvrzením ukončení NT kolem 15:45.
Je určeno pro tuto sestavu, nejde o univerzální mapování všech elektroměrů.

Tarif se předává hned po příjmu, i při nulovém odběru. Nečeká na 15sekundovou
dávku energie a neurčuje se z rostoucího čítače ani z časového rozvrhu.
Přepnutí se projeví s následující zprávou, obvykle zhruba do minuty.
Při startu, ztrátě USB/startu EWG7 nebo obnově MQTT/HA čeká na novou zprávu;
starý tarif se neobnovuje z disku. Jiný senzor tarif přepsat nemůže.

Log vypisuje tarif při prvním příjmu po startu/obnově a při jeho změně.
Stejný tarif se dál posílá do MQTT přibližně jednou za minutu pro kontrolu
čerstvosti. Nevynucuje se zápis stejného stavu do historie a tarif se na disk
neukládá. Přidaný senzor „Poslední příjem: tarif“ je standardně zakázaný
diagnostický timestamp. Stav měření dále hodnotí pět veličin výkonu/energie,
tarif má vlastní dostupnost a nepotvrzuje čerstvost měření.

Aktuální tarif lze použít v automatizacích podmínkou stavu VT nebo NT.
Nezaměňujte stav „neznámý“ nebo „nedostupný“ za jeden z tarifů. Pomocníci
VT/NT v příkladu zůstávají napojení na vlastní čítače a nový senzor nepotřebují.

## Co se mění a jak to šetří prostředky

- Výkon ve W je předáván hned po přijetí. Frekvence vysílání EWG7 se nemění.
- Energetické zprávy se shromažďují nejvýše 15 sekund od první zprávy dávky.
  Obě obvyklé skupiny tak sdílejí jeden zápis stavu. S 2sekundovým čekáním USB
  se skutečná publikace může posunout přibližně o další 2 sekundy.
- Při běžném rozestupu skupin do 15 sekund se počet uložení čítačů zmenší
  přibližně z 2 na 1 za minutu. Při změně rozestupu může být zápisů více.
- Beze změny čítačů se na disk nezapisuje. Měření se ale dál posílají jako
  potvrzení čerstvosti. Při vypnutých spotřebičích proto senzor nezmizí.
- Před publikací energie zůstává atomický zápis + fsync souboru i adresáře.
  Výpadek napájení v čekacím okně nezpůsobí publikování neuloženého čítače.
  Přírůstek energie se dočte z dalšího kumulativního stavu elektroměru.
- Standardně 96 pravidelných souhrnných logů za den místo 1 440. Starty,
  připojení a chyby se logují samostatně. `status_log_minutes: 0` vypne
  pouze pravidelné souhrny, ne chyby.
- Příchozí řádek má nejvýše 8 KiB, čtecí blok 4 KiB a dávka nejvýše čtyři
  energetické hodnoty. Poškozený přerostlý řádek se zahodí celý až po konec.
- Nevzniká vlastní databáze, webový server ani dlouhodobý archiv USB provozu.
- Jeden společný diagnostický MQTT payload nahrazuje samostatné zprávy
  pro každý diagnostický senzor. Posílá se po 60 sekundách a při změně stavu.
  Změny diagnostiky nejsou atributy pěti měření a nevynucují zápis jejich historie.
- „Poslední měření“ se aktualizuje s diagnostikou. Může se zobrazit s přibližně
  minutovým zpožděním; timestamp je vždy skutečný čas příjmu, nikoli čas publikace.
- Podrobné diagnostické senzory jsou standardně zakázané v registru HA, takže
  jejich každá aktualizace nezvětšuje historii. Není nutné je všechny zapínat.
- Finální kontejner nepotřebuje pip/setuptools. Nemění to paměť knihoven za běhu,
  pouze velikost obrazu. Zakázán je zápis Python bytecode.

Přesné CPU/RAM závisí na HAOS a ostatních doplňcích. Tato verze neudává
neověřené procento CPU ani garantovaný počet MB. Skutečnou spotřebu sledujte
na stránce doplňku po několika minutách a znovu po několika hodinách provozu.

## Senzory a diagnostika

Původních pět měření zůstává beze změny:

| Název | Jednotka | Zdroj |
|---|---|---|
| Okamžitý odběr | W | Pole 1, odběr ze sítě |
| Celkový odběr | kWh | Pole 3, kumulativní energie |
| Celková dodávka | kWh | Pole 4, kumulativní energie do sítě |
| Odběr VT | kWh | Pole 12, na vašem XT211 registr 1.8.2 |
| Odběr NT | kWh | Pole 13, na vašem XT211 registr 1.8.3 |

USB spojení označuje otevřený port, nikoli důkaz přijímaných měření.
Stav měření: „čekám“ před prvním měřením, „čerstvá“ při čerstvých všech pěti
hodnotách, „částečná“ při přítomnosti jen části hodnot a „zastaralá“ při jejich
úplném zastarání nebo zneplatnění. Limit stáří je 180 sekund pro každou hodnotu.
USB je při nedostupném MQTT samo nedostupné; přes přerušené MQTT nelze jeho
aktuální stav doručit. Při odpojení brokeru funguje MQTT Last Will.

Po ztrátě USB/startu EWG7 se okamžitě zneplatní všechny hodnoty. Po obnově MQTT
nebo oznámení startu HA se čeká na nový příjem. Nedochází k přehrání uloženého
okamžitého výkonu jako nového měření. Energetické MQTT stavy nejsou retained;
retained jsou jen konfigurace a dostupnost.

Další senzory lze jednotlivě povolit na stránce zařízení: platné pakety, měřicí
zprávy, chybné rámce, odmítnuté poklesy čítačů, opětovná spojení USB/MQTT,
zachycené starty EWG7, stav diagnostického záznamu a časy příjmu pěti měření a tarifu.
Provozní čítače jsou pouze v RAM a resetují se při restartu doplňku. Počítadlo
startů EWG7 zahrnuje i první zachycený start; zprávy stejného startu slučuje 30 s.

„Verze doplňku“ je verze tohoto programu. Hodnota v poli firmware zařízení
je označena textem „Doplněk“ a číslem verze. Skutečnou verzi EWG7 z ní nelze vyvozovat.

## Volitelný krátký záznam pro další rozbor

Standardně je `diagnostic_capture_minutes: 0` a žádný soubor se nevytváří.
Pro například desetiminutový odchyt nastavte 10 a restartujte doplněk.

- Záznam začne po získání konfigurace interní služby MQTT.
- Soubor: `/share/ewg7_diagnostics.jsonl`; přes Sambu otevřete
  `smb://ADRESA_HA/share` a vyberte `ewg7_diagnostics.jsonl`.
- Maximálně 30 minut nebo 1 MiB; soubor se uzavře automaticky, měření pokračuje.
- Obsahuje UTC čas příjmu a známá i dosud nepojmenovaná číselná pole 1–23.
  Pole 22 se zaznamená jen při přesné hodnotě T1 až T9. Identifikátor senzoru,
  identifikační pole 24/25, hesla a celé USB logy se do něj neukládají.
- Každý nový start s nenulovou volbou tento konkrétní soubor přepíše.
  Po skončení proto vraťte volbu na 0 a soubor si stáhněte.
- Selhání volitelného diagnostického zápisu nezastaví samotné měření.

Napětí, proudy, účiník, baterie a výkony po fázích se nyní jako ověřená
měření nepřidávají. Aktuální tarif je od verze 0.3.0 rozpoznáván podle pole 22.

## Volitelné denní a měsíční přehledy v HA

Přiložený `examples/ewg7_energy.yaml` přidá šest pomocníků Utility Meter:
odběr dnes / tento měsíc celkem, VT a NT. Nepotřebuje další doplněk ani databázi.
Je volitelný; samotná aktualizace doplňku nemění konfiguraci Home Assistantu.

1. Ověřte ID zdrojových senzorů v souboru; odpovídají původním názvům.
   Pokud jste je ručně přejmenovali, upravte `source` podle skutečných ID.
2. Soubor zkopírujte do `/config/packages/ewg7_energy.yaml`.
3. Pokud ještě nemáte zapnuté balíčky HA, doplňte do existující sekce
   `homeassistant:` v `/config/configuration.yaml` řádek:

   ```yaml
   homeassistant:
     packages: !include_dir_named packages
   ```

   Nevytvářejte druhou sekci `homeassistant:` nebo druhý klíč `packages`.
   Při jiném již používaném způsobu načítání balíčků postupujte podle něj.
4. Zkontrolujte konfiguraci HA a restartujte Home Assistant.
5. Nové senzory vyhledejte mezi entitami podle názvů „EWG7 odběr dnes“ apod.
   Přidejte vybrané senzory do svého ovládacího panelu.

Čítače běží od přidání, nedopočítají automaticky první den nebo měsíc zpětně.
Den se řídí časovým pásmem nastaveným v HA. NT i VT mají vlastní zdroj a žádný
rozvrh tarifů není potřebný. V energetickém přehledu nekombinujte celkový odběr
s VT/NT jako dalšími odběry: stejnou energii byste započetli dvakrát.

## První instalace / řešení problémů

Při první instalaci vložte složku do `/addons/ewg_usb`, obnovte obchod doplňků,
nainstalujte, vyplňte `serial_port: /dev/serial/by-id/…` a spusťte. Mosquitto a
integrace MQTT mají být v HA aktivní. Přihlašování k brokeru obstará Supervisor.
Port nesmí zároveň číst jiný doplněk nebo sériový terminál. Kontroluje se
Espressif VID/PID 303a:1001; ochranný režim ponechte zapnutý.

- Při chybě interní konfigurace MQTT ověřte Mosquitto a verzi doplňku. Při chybějícím
  SUPERVISOR_TOKEN musí Dockerfile obsahovat `/command/with-contenv`.
- USB nelze otevřít: ověřte dostupnost a obsazenost původního portu.
- Stav „částečná“: některé skupiny nepřicházejí nebo jsou odmítané. Aktivujte
  pouze potřebnou diagnostiku a případně krátký záznam; chybějící data nenulujte.
- Pokles čítače se ignoruje, aby nevyrobil falešný přírůstek historie energie.
  Při výměně elektroměru ponechte stav a řešte migraci samostatně.
- Po změně konfigurace MQTT služby restartujte doplněk pro načtení nových údajů.

Doplněk nezapisuje firmware a nevysílá sériové příkazy. Otevření pySerial mění
parametry/řídicí linky USB; ve vašem odchytu po otevření došlo ke startu EWG7.
Nejde o pasivní elektrickou sondu. Firmware EWG7 může dál zkoušet svůj cloud.

## Ověření

Podrobnosti jsou v `VALIDATION.md`. Offline testy zahrnují rozpoznávání tarifu,
samostatnou dostupnost, celý hlavní běh s náhradami USB/MQTT, migraci identity,
sloučení zápisů, selhání disku, obnovu USB/MQTT, čerstvost jednotlivých hodnot,
trvale stejné čítače, rozdělené/poškozené rámce a omezení diagnostického souboru.
Základ 0.1.1 byl podle záznamů ověřen na vašem HAOS. Testy a sestavení
kontejneru pro aarch64 i amd64 se spouštějí automaticky na GitHubu.
Fyzický provoz na Raspberry Pi je třeba ověřit po každé aktualizaci.

## Podklady

- MQTT senzory a dostupnost: https://www.home-assistant.io/integrations/sensor.mqtt/
- Utility Meter: https://www.home-assistant.io/integrations/utility_meter/
- HA packages: https://www.home-assistant.io/docs/configuration/packages/
- Konfigurace doplňku: https://developers.home-assistant.io/docs/apps/configuration/
- Paho: https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html
