# EVA – EWG7 USB Meter 0.3.1

Pro aktualizaci Home Assistantu použijte [instalační ZIP](HAOS/ewg_usb_haos_0.3.1.zip).
Tato složka obsahuje upravenou aplikaci, pomocný skript a kontroly.
Původní projekt s archivními podklady zůstal v `C:\Projekty\EVA` beze změny.
Nová verze zatím běžela pouze v místních testech.

## Aktualizace

1. Zálohujte doplněk včetně jeho dat. Zastavte ho a ponechte nainstalovaný.
2. Rozbalte ZIP. Obsah složky `ewg_usb` zkopírujte do dosavadní složky
   `ewg_usb` ve sdíleném adresáři `addons` na HAOS. Výsledná cesta má být
   `/addons/ewg_usb/config.yaml`.
3. V obchodě doplňků zkontrolujte aktualizace, vyberte 0.3.1, ponechte cestu
   USB a spusťte doplněk. Na první měření počkejte přibližně 90 sekund,
   na energetické čítače případně ještě 15 až 20 sekund.
4. Zkontrolujte stav USB „připojeno“, stav měření „čerstvá“, návaznost čítačů
   a při dalším přepnutí také tarif. Všech 24 entit zachovává identifikátory.

[Podrobný návod](HAOS/ewg_usb_haos_0.3.1/ewg_usb/DOCS.md) ·
[Seznam změn](HAOS/ewg_usb_haos_0.3.1/ewg_usb/CHANGELOG.md) ·
[Výsledky ověření](HAOS/ewg_usb_haos_0.3.1/ewg_usb/VALIDATION.md)

## Výsledek kontroly z 12. 12. 2026

Při obnově MQTT během čtení USB se už neztratí první dávka. Odmítnutou
hodnotu doplněk zkusí odeslat znovu jen po dobu její původní platnosti.
Při neplatné identitě se zastaví a zachová soubor s čítači. Opravené je také
hlášení chyby při uzavření diagnostiky a kontrola datových typů měření.

| Složka | Zjištění |
|---|---|
| EVA | Hlavní podklady. Čtyři původní ZIP prošly kontrolou. Rozbalené 0.2.0 a 0.3.0 se shodují s archivy. |
| EVA (2) | Všech 108 souborů mimo `tools` se shoduje s hlavní kopií. V `tools` chybí 3 946 souborů. |
| EVA (3) | Všech 4 347 souborů se podle SHA-256 shoduje s hlavní kopií. |

Prázdné soubory `ewg-psram.bin` a `ewg-psram-sample.bin` vysvětluje původní
protokol `info_testy_pokusy_a_vysledky.txt`. Po neúspěšném čtení paměti
zůstaly prázdné ve všech kopiích. Doplněk je nepoužívá. Žádné původní
soubory jsem neslučoval, nemazal ani nepřepisoval.

## Opakování kontroly

Ve složce tohoto návodu spusťte s Pythonem 3.12 příkaz `python -B overit.py`.
Skript spustí 56 testů doplňku a 6 testů nástroje pro odchyt, ověří ZIP
a přehraje šest logů a dva soubory JSONL z `C:\Projekty\EVA`. Pokud původní
složku přemístíte, její novou cestu předejte jako argument. Kontrola používá
dočasné soubory, nepotřebuje připojení k zařízení ani k síti.

Pomocný skript [ewg_probe.py](Odchyt/ewg_probe.py) nyní přehrává původní USB
log nebo export `logger` i ve Windows. Živý odchyt přes USB vyžaduje Linux.
Při přehrávání vznikne nový anonymizovaný JSONL. Existující výstup se nepřepíše.

```powershell
python -B .\Odchyt\ewg_probe.py --replay "C:\Projekty\EVA\log_2.txt"
```

Kontrolní součet SHA-256 instalačního ZIP je
`d0901a83b1e69e4f933f3ba5f512ab28f51030c0953b91d9dafa7c64071890bf`.
