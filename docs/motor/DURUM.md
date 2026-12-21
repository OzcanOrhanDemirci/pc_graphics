# DURUM · Sahne 14 "Motor"

> Plan `docs/motor/PLAN.md`; ortak ölçüler ve kurallar `tools/motor/DESIGN.md` ile `tools/motor/dims.py`; fotoğraf
> kaynakları `docs/motor/REFERANS.md`. Dal: `motor`.

## Özcan'ın bakacağı yer

- Açılış: `build\pc_graphics.exe --scene motor` (ilk açılış ~15 sn). İlk saniyelerde ışıktan çizgilerle bir araba görünür,
  motor onun arka aksında durur ve döner; sonra göz motora iner.
- **Fare tekerleği:** parçalarına ayırır, geri toplar (13 adım; adımın adı ve bir cümlesi altta). ← → adım adım.
- **Fare ve W A S D:** etrafında yürünür, yaklaştıkça yavaşlar. E yükselir, Q alçalır, Shift hızlandırır, sağ tık dürbün.
- **Sol tık:** ortadaki parçaya gidilir. Yakından bakılan parça tekerlekle kayarsa göz onunla gider.
- **1 2 3:** metal, manyetik alan (motor kesilir ve çalışırken alan kesitte döner), gerilme. **4:** hesabın doğrulaması
  ve varsayımları. **X:** kesit, eksene dik ve eksen boyunca; yeri panelden sürülür.
- **Boşluk:** motoru çalıştırır, durdurur. **R:** başa döner. **Tab:** imleç.

## Nasıl çalışıyor

- Parçalar `tools/motor/*.py` ile ölçülerinden kurulur, `assets/motor/gen/`'e yazılır (git'e girmez). Üçgenin yüzü nasıl
  işlendiğini taşır; izler `device/motor.cu`'nun `machine()` işlevinde bakılan noktada hesaplanır.
- Söküm sırası veri: `scenes/motor_sequence.json`. Işık, malzeme, görüntü: `scenes/motor.cfg` (F5 yeniden okur).
- Işık yolları her karede izlenir (3 örnek, 4 sekme), DLSS Ray Reconstruction birleştirir. Bükümü açılan teller iki
  anahtar biçim arasında yeniden oturtulur.

## Ölçüldü (2026-12-22, RTX 4080, 2560×1440)

| | |
|---|---|
| Kare (ışın + DLSS) | uzaktan 5-13 + 6 ms; sargının içine yakından 31 + 6 ms; kesitte 35-40 + 9 ms (kart başka işle paylaşılırken) |
| Gerçek pencerede, gerçek tuş ve tekerlekle | 25-37 fps, aynı anda film çizilirken; boş kartta ölçülmedi |
| Kart belleği | uygulamada 7-10 GB (film çizimiyle birlikte) |
| Kıpırtı (`titreme.py` tanımı: zamanda ikinci fark), göz yavaş kayarken | sargı 0,0007, rotor 0,0009 (Orman'ın DLSS'li hâli 0,0033-0,0047) |
| İnce izler | canlı kare, 258 örnekli referansla aynı yerde aynı izi gösteriyor |

Hesabın sayıları `docs/motor/dogrulama.json`, `assets/motor/gen/field.json` ve `stress.json`'da; hepsi bizim hesabımız:

- 500 A'de 350 Nm (119 Nm mıknatıs, 230 Nm relüktans), dalgalanma %3,7; 6.400 d/dk'da 230 kW, 18.000 d/dk'da 130 kW.
- Rotor sacında 18.000 d/dk'da en çok 332 MPa (köprüde 318); çeliğin en düşük akma sınırı 420. 1,2 kat aşırı hızda 420.
- **Ölçülmüş motorla kıyas (2004 Prius, Oak Ridge):** hiçbir şey ayarlanmadan tepe tork yedi akımda ortalama %8,9
  yüksek (250 A'de %11,2), boşta gerilim %19,8 yüksek. Mıknatıs yalnız ölçülen gerilime göre ayarlanınca ortalama %1,7.
- Bağımsız çözücü (NGSolve) aynı anda 356,61 Nm, bizimki 356,62. Malzeme ve çizim ikisinde de bizim: çözücüyü sınar.

## Yabancı göz (aynı gece, sahneyi yapmayan bir akıl, mühendis gibi)

Bulduğu ağır hatalar düzeltildi: gerilme hızın karesiyle bütün olarak ölçekleniyordu (sıkı geçmenin payı büyümez),
sökümde dört yerde parça parçanın içinden geçiyordu, klemens kutusu usta sırasıyla açılmıyordu, alan ve gerilme rengi
boşluk duvarlarına da sürülüyordu. Kartların metin ve sayı düzeltmeleri ayrı bir turda (`C:/dev/parca-tezgah/metin`).

## Ne doğrulanmadı

- Boş kartta, gerçek monitörde kare hızı (ölçümler film çizilirken alındı: 18-53 fps).
- Elle deneme: tekerlek, tuşlar, yürüme ve tıkla yaklaşma işletim sisteminden gönderilen girdiyle denendi, insan eliyle
  değil.
- Kayıplar ve verim hesaplanmadı; güç hava aralığındaki torktan, kayıplar düşülmeden.
