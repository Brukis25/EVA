# EVA – EWG7 USB Meter

Lokální čtení elektroměru Sagemcom XT211 přes EOS7-HAN a USB bránu EWG7 do Home Assistantu. Doplněk předává do MQTT výkon, celkový odběr a dodávku, odběr ve VT a NT i aktuální tarif.

**Verze 0.3.1** · [Instalační ZIP](HAOS/ewg_usb_haos_0.3.1.zip) · [Instalace a nastavení](HAOS/ewg_usb_haos_0.3.1/ewg_usb/DOCS.md) · [Výsledky testů](HAOS/ewg_usb_haos_0.3.1/ewg_usb/VALIDATION.md)

Pro instalaci použijte ZIP v adresáři `HAOS`. Před aktualizací zálohujte doplněk včetně jeho dat. Verze prošla testy s náhradami USB a MQTT a přehráním uložených dat. Nasazení na fyzickém Raspberry Pi zatím nebylo ověřeno.

## Vývoj a kontrola

- [Zdrojové soubory doplňku a testy](HAOS/ewg_usb_haos_0.3.1/ewg_usb)
- [Samostatné čtení USB na Linuxu a přehrávání logů i na Windows](Odchyt/ewg_probe.py)
- [Poznámky k původním kopiím a zálohám](PRECTI_ME.md)

V kořeni repozitáře lze bez připojeného zařízení spustit všech 62 testů. Stačí Python 3.12.

```sh
python -B -m unittest discover -s HAOS/ewg_usb_haos_0.3.1/ewg_usb/tests
python -B -m unittest discover -s Odchyt
```

Skript `overit.py` navíc porovná zdroje s instalačním ZIP a přehraje původní záznamy. Potřebuje jejich místní složku jako argument. Původní záznamy, snímky, výpisy paměti a přihlašovací údaje nejsou součástí repozitáře.
