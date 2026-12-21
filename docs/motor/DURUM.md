# DURUM · Sahne 14 "Motor"

> Plan `docs/motor/PLAN.md`; ortak ölçüler ve kurallar `tools/motor/DESIGN.md` ile `tools/motor/dims.py`; fotoğraf
> kaynakları `docs/motor/REFERANS.md`. Dal: `motor`.

## Özcan'ın bakacağı yer

- Açılış: `build\pc_graphics.exe --scene motor` (ilk açılış ~15 sn). İlk saniyelerde ışıktan çizgilerle bir araba görünür,
  motor onun arka aksında durur ve döner; sonra göz motora iner.
- **Fare tekerleği:** parçalarına ayırır, geri toplar (13 adım; adımın adı ve bir cümlesi altta). ← → adım adım.
- **Fare ve W A S D:** etrafında yürünür, yaklaştıkça yavaşlar. E yükselir, Q alçalır, Shift hızlandırır, sağ tık dürbün.
- **Sol tık:** ortadaki parçaya gidilir. Yakından bakılan parça tekerlekle kayarsa göz onunla gider.
- **1 2 3:** metal, manyetik alan, gerilme. **Boşluk:** motoru çalıştırır, durdurur. **R:** başa döner. **Tab:** imleç.

## Nasıl çalışıyor

- Parçalar `tools/motor/*.py` ile ölçülerinden kurulur, `assets/motor/gen/`'e yazılır (git'e girmez). Üçgenin yüzü nasıl
  işlendiğini taşır; izler `device/motor.cu`'nun `machine()` işlevinde bakılan noktada hesaplanır.
- Söküm sırası veri: `scenes/motor_sequence.json`. Işık, malzeme, görüntü: `scenes/motor.cfg` (F5 yeniden okur).
- Işık yolları her karede izlenir (3 örnek, 4 sekme), DLSS Ray Reconstruction birleştirir. Bükümü açılan teller iki
  anahtar biçim arasında yeniden oturtulur.

## Ölçüldü (2026-12-22, RTX 4080, 2560×1440)

| | |
|---|---|
| Kare (ışın + DLSS) | uzaktan 5-13 + 6 ms; sargının içine yakından 31 + 6 ms |
| Gerçek pencerede, gerçek tekerlekle | 41-60 fps (gövde henüz yokken); gövdeyle ölçülmedi |
| Kıpırtı (`titreme.py` tanımı: zamanda ikinci fark), göz yavaş kayarken | sargı 0,0007, rotor 0,0009 (Orman'ın DLSS'li hâli 0,0033-0,0047) |
| İnce izler | canlı kare, 258 örnekli referansla aynı yerde aynı izi gösteriyor |

## Ne doğrulanmadı

- Gerçek elle deneme: yalnız işletim sisteminden gönderilen tekerlek denendi; fareyle bakma, WASD, tık denenmedi.
- Gövde yerindeyken pencerede kare hızı.
- Manyetik alan ve gerilme görünümü gerçek veriyle görülmedi (hesap sürüyor).
