# EVA – EWG7 USB Meter

Lokální čtení elektroměru Sagemcom XT211 přes EOS7-HAN a USB bránu EWG7 do Home Assistantu. Doplněk předává do MQTT výkon, celkový odběr a dodávku, odběr ve VT a NT i aktuální tarif.

[Instalační ZIP (Releases)](../../releases/latest) · [Instalace a nastavení](HAOS/ewg_usb/DOCS.md) · [Seznam změn](HAOS/ewg_usb/CHANGELOG.md) · [Výsledky ověření](HAOS/ewg_usb/VALIDATION.md)

Aktuální verze je uvedená v [config.yaml](HAOS/ewg_usb/config.yaml).

## Aktualizace v Home Assistantu

1. Zálohujte doplněk včetně jeho dat. Zastavte ho a ponechte nainstalovaný.
2. Stáhněte instalační ZIP z [Releases](../../releases/latest) a rozbalte ho.
   Obsah složky `ewg_usb` zkopírujte do dosavadní složky `ewg_usb` ve sdíleném
   adresáři `addons` na HAOS. Výsledná cesta má být `/addons/ewg_usb/config.yaml`.
3. V obchodě doplňků zkontrolujte aktualizace, aktualizujte, ponechte cestu
   USB a spusťte doplněk. Na první měření počkejte přibližně 90 sekund,
   na energetické čítače případně ještě 15 až 20 sekund.
4. Zkontrolujte stav USB „připojeno“, stav měření „čerstvá“, návaznost čítačů
   a při dalším přepnutí také tarif.

Entity, jejich historie a čítače navazují jen tehdy, když doplněk neodinstalujete
a nenainstalujete ho znovu jinou cestou. Podrobnosti jsou v [návodu](HAOS/ewg_usb/DOCS.md).

## Vývoj a kontrola

- [Zdrojové soubory doplňku a testy](HAOS/ewg_usb)
- [Samostatné čtení USB na Linuxu a přehrávání logů i na Windows](Odchyt/ewg_probe.py)

Testy nepotřebují připojené zařízení ani síť. Stačí Python 3.12.

```sh
python -B -m unittest discover -s HAOS/ewg_usb/tests
python -B -m unittest discover -s Odchyt
```

Na GitHubu je po každé změně automaticky spustí GitHub Actions a zkusí sestavit
kontejner pro aarch64 i amd64.

Skript `overit.py` navíc ověří shodu čísla verze ve všech souborech a přehraje
původní záznamy (šest logů a dva soubory JSONL). Ty nejsou součástí repozitáře,
skript je standardně hledá v `C:\Projekty\EVA`, jinou cestu předejte argumentem.

```powershell
python -B overit.py "C:\Projekty\EVA"
```

Nástroj [ewg_probe.py](Odchyt/ewg_probe.py) přehrává původní USB log nebo export
`logger` i ve Windows, živé čtení USB vyžaduje Linux. Při přehrávání vznikne nový
anonymizovaný JSONL, existující výstup se nepřepíše.

```powershell
python -B .\Odchyt\ewg_probe.py --replay "C:\Projekty\EVA\log_2.txt"
```

Původní záznamy, snímky, výpisy paměti a přihlašovací údaje nejsou součástí
repozitáře.

## Vydání nové verze

1. Změňte číslo verze v `HAOS/ewg_usb/config.yaml`, `Dockerfile` a `src/meter.py`
   a přidejte záznam na začátek `CHANGELOG.md`. Shodu ohlídá test i `overit.py`.
2. Po sloučení do `main` vytvořte značku, například `v0.3.2`. GitHub Actions
   z ní sestaví `ewg_usb_haos_0.3.2.zip` a přiloží ho k vydání v Releases.
3. Neměňte `slug` v `config.yaml`, `unique_id` ani MQTT témata. Na nich
   závisí návaznost entit a historie v Home Assistantu.
